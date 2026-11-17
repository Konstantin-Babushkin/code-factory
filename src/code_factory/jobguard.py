# Started by run_attached as `python -m code_factory.jobguard -- <argv>` (L45). As a child
# subreaper this process adopts every descendant of the job, including helpers that left
# its process group or session, so it can kill them all when the job is stopped or fails. A job
# that exits on its own keeps its descendants: command stages detach on purpose to outlive a tick.

import ctypes
import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

logger = logging.getLogger(__name__)

PR_SET_CHILD_SUBREAPER = 36
SWEEP_DEADLINE_SECONDS = 5.0
SWEEP_POLL_SECONDS = 0.01
EXIT_TERMINATED = 128 + signal.SIGTERM
EXIT_GUARD_FAILED = 125
# field 4 of /proc/<pid>/stat, counted after "pid (comm)"
PPID_FIELD = 1


class _Stop(BaseException):
    pass


def _raise_stop(signum: int, frame: object) -> None:
    del signum, frame
    raise _Stop


def _become_child_subreaper() -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno))


def _parent_pids() -> dict[int, int]:
    parents: dict[int, int] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
        except OSError:
            continue
        parents[int(entry.name)] = int(stat.rsplit(")", 1)[1].split()[PPID_FIELD])
    return parents


def _descendants(root: int) -> list[int]:
    parents = _parent_pids()
    found: list[int] = []
    frontier = [root]
    while frontier:
        parent = frontier.pop()
        children = [pid for pid, ppid in parents.items() if ppid == parent]
        found.extend(children)
        frontier.extend(children)
    return found


def _reap_children() -> None:
    while True:
        try:
            reaped, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if reaped == 0:
            return


def _kill_every_descendant() -> None:
    deadline = time.monotonic() + SWEEP_DEADLINE_SECONDS
    while time.monotonic() < deadline:
        descendants = _descendants(os.getpid())
        if not descendants:
            return
        for pid in descendants:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                continue
        _reap_children()
        time.sleep(SWEEP_POLL_SECONDS)
    logger.error("job descendants survived the sweep", extra={"pid": os.getpid()})
    raise SystemExit(EXIT_GUARD_FAILED)


def _exit_code_of(returncode: int) -> int:
    return 128 - returncode if returncode < 0 else returncode


def run_guarded(argv: Sequence[str]) -> int:
    _become_child_subreaper()
    signal.signal(signal.SIGTERM, _raise_stop)
    exit_code = EXIT_TERMINATED
    is_job_finished = False
    try:
        job = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL)
        exit_code = _exit_code_of(job.wait())
        is_job_finished = True
    except _Stop:
        pass
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if not is_job_finished:
            _kill_every_descendant()
    return exit_code


def main(argv: Sequence[str]) -> int:
    if not argv or argv[0] != "--" or len(argv) < 2:
        return EXIT_GUARD_FAILED
    return run_guarded(argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
