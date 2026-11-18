import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Self

from code_factory.models import Clean, Conflict, DiffStat, LandedCommit
from code_factory.ports import (
    RUNNER_PATHS,
    PushRejected,
    SourceControlError,
    StaleLockError,
    UnknownCommit,
)
from code_factory.process import (
    ProcessError,
    ProcessResult,
    failure_detail,
    redact,
    run,
    secret_values,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 300.0
PROGRAM = ("git",)
CHILD_ENV_KEYS = ("PATH", "HOME")
NON_INTERACTIVE_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true"}
REMOTE = "origin"
RUNNER_STALE_REF = "refs/code-factory/runner-stale"
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
BRANCH_PATTERN = re.compile(r"cf(/[A-Za-z0-9_][A-Za-z0-9._-]*)+")
MARKER_CHARS = ("<", ">")
DEFAULT_MARKER_SIZE = 7
PICK_SIDES = ("HEAD", "REBASE_HEAD")
STALE_LOCK_PATTERN = re.compile(r"Unable to create '(.+?\.lock)': File exists")
CONTINUE_OPERATION = "rebase --continue"
ABORT_OPERATION = "rebase --abort"
NO_REBASE_DETAIL = "no rebase in progress"
CLEAN_UP_OPERATION = "clean up"
LIST_OPERATION = "worktree list"
PUSH_REJECTED_MARKERS = ("[rejected]", "stale info")
WORKTREE_GONE_MARKERS = ("is not a working tree",)
BRANCH_GONE_MARKERS = ("not found",)
REMOTE_BRANCH_GONE_MARKERS = ("remote ref does not exist",)
REBASE_STATE_DIRS = ("rebase-merge", "rebase-apply")
UNSUPPORTED_PATH = "unsupported path"
REPLACEMENT_CHAR = "\ufffd"
SCRATCH_EXCLUDE = "/.code-factory/"
RENAME_STATUSES = ("R", "C")
STAGE_FROM_STDIN = (
    "--literal-pathspecs",
    "add",
    "-A",
    "--pathspec-from-file=-",
    "--pathspec-file-nul",
)


@dataclass(frozen=True)
class _Worktree:
    path: Path
    ref: str | None


def _error(operation: str, detail: str) -> SourceControlError:
    return SourceControlError(f"git {operation}", detail)


def _branch(value: str, operation: str) -> None:
    is_plain = (
        BRANCH_PATTERN.fullmatch(value) is not None
        and ".." not in value
        and not value.endswith((".", ".lock"))
    )
    if not is_plain:
        raise _error(operation, f"invalid branch: {value!r}")


def _parse_worktrees(porcelain_z: str) -> list[_Worktree]:
    worktrees: list[_Worktree] = []
    path: Path | None = None
    ref: str | None = None
    for field in porcelain_z.split("\0"):
        if field.startswith("worktree "):
            path, ref = Path(field.removeprefix("worktree ")), None
        elif field.startswith("branch "):
            ref = field.removeprefix("branch ")
        elif not field and path is not None:
            worktrees.append(_Worktree(path, ref))
            path = None
    return worktrees


def _parse_paths(nul_separated: str) -> tuple[str, ...]:
    names = tuple(name for name in nul_separated.split("\0") if name)
    undecodable = [name for name in names if REPLACEMENT_CHAR in name]
    if undecodable:
        logger.warning("git path not utf-8", extra={"count": len(undecodable)})
        raise _error("diff", f"{UNSUPPORTED_PATH}: {undecodable[0]!r}")
    return names


def _parse_status(porcelain_z: str) -> tuple[str, ...]:
    fields = iter(porcelain_z.split("\0"))
    paths: set[str] = set()
    for entry in fields:
        if not entry:
            continue
        paths.add(entry[3:])
        if entry[0] in RENAME_STATUSES:
            next(fields, None)  # -z puts the rename source after the new path
    return _parse_paths("\0".join(sorted(paths)))


def _marker_lines(text: str, size: int) -> Counter[str]:
    found: Counter[str] = Counter()
    for line in text.splitlines():
        for char in MARKER_CHARS:
            marker = char * size
            if line == marker or line.startswith(marker + " "):
                found[line] += 1
    return found


def _marker_size(value: str) -> int:
    if value.isdigit() and int(value) > 0:
        return int(value)
    return DEFAULT_MARKER_SIZE


def _has_unexplained_markers(current: Counter[str], baselines: Sequence[Counter[str]]) -> bool:
    return any(
        count > max((baseline[line] for baseline in baselines), default=0)
        for line, count in current.items()
    )


def _landed_commit(line: str) -> LandedCommit:
    sha, _, landed_at = line.partition(" ")
    try:
        return LandedCommit(sha=sha, landed_at=datetime.fromisoformat(landed_at))
    except ValueError as error:
        raise _error("log", f"unparsable line {line!r}") from error


def _parse_numstat(numstat: str) -> DiffStat:
    files = added = removed = 0
    for line in numstat.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            raise _error("diff", f"unreadable numstat line: {line!r}")
        files += 1
        if parts[0].isdigit() and parts[1].isdigit():
            added += int(parts[0])
            removed += int(parts[1])
    return DiffStat(files=files, added=added, removed=removed)


class GitClient:
    def __init__(
        self,
        argv_prefix: Sequence[str],
        *,
        env: Mapping[str, str],
        timeout_seconds: float,
        secrets: Sequence[str] = (),
    ) -> None:
        self._argv_prefix = tuple(argv_prefix)
        self._env = {**env, **NON_INTERACTIVE_ENV}
        self._timeout_seconds = timeout_seconds
        self._secrets = tuple(secrets)

    @classmethod
    def from_environ(
        cls, environ: Mapping[str, str], *, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> Self:
        env = {key: environ[key] for key in CHILD_ENV_KEYS if key in environ}
        return cls(
            PROGRAM, env=env, timeout_seconds=timeout_seconds, secrets=secret_values(environ)
        )

    def rebase_in_progress(self, worktree: Path) -> bool:
        for state_dir in REBASE_STATE_DIRS:
            result = self._run("rev-parse", worktree, ["rev-parse", "--git-path", state_dir])
            if result.returncode != 0:
                raise self._failure("rev-parse", result)
            if (worktree / result.stdout.strip()).is_dir():
                return True
        return False

    def fetch_base(self, worktree: Path, base_ref: str) -> str:
        self._ref(base_ref, "fetch")
        fetched = self._run("fetch", worktree, ["fetch", REMOTE, base_ref])
        if fetched.returncode != 0:
            raise self._failure("fetch", fetched)
        parsed = self._run("rev-parse", worktree, ["rev-parse", "FETCH_HEAD"])
        if parsed.returncode != 0:
            raise self._failure("rev-parse", parsed)
        sha = parsed.stdout.strip()
        logger.info("base fetched", extra={"base_ref": base_ref, "base_sha": sha})
        return sha

    # a private ref keeps this fetch off the refs tick's fetch_base locks
    def commits_missing_from(self, checkout: Path, sha: str, base_ref: str) -> list[LandedCommit]:
        self._ref(base_ref, "fetch")
        if not SHA_PATTERN.fullmatch(sha):
            raise _error("cat-file", "invalid sha")
        refspec = f"+refs/heads/{base_ref}:{RUNNER_STALE_REF}"
        fetched = self._run("fetch", checkout, ["fetch", "--no-write-fetch-head", REMOTE, refspec])
        if fetched.returncode != 0:
            raise self._failure("fetch", fetched)
        known = self._run("cat-file", checkout, ["cat-file", "-e", f"{sha}^{{commit}}"])
        if known.returncode != 0:
            raise UnknownCommit("cat-file", f"{sha} is not a commit in {checkout}")
        listed = self._run(
            "log",
            checkout,
            [
                "log",
                "--first-parent",
                "--reverse",
                "--format=%H %cI",
                f"{sha}..{RUNNER_STALE_REF}",
                "--",
                *RUNNER_PATHS,
            ],
        )
        if listed.returncode != 0:
            raise self._failure("log", listed)
        commits = [_landed_commit(line) for line in listed.stdout.splitlines() if line.strip()]
        logger.info("runner history read", extra={"count": len(commits)})
        return commits

    def list_files_at_ref(self, checkout: Path, ref: str, glob: str) -> list[str]:
        self._ref(ref, "ls-tree")
        result = self._run("ls-tree", checkout, ["ls-tree", "-r", "-z", "--name-only", ref])
        if result.returncode != 0:
            raise self._failure("ls-tree", result)
        names = (name for name in result.stdout.split("\0") if name)
        matched = sorted(name for name in names if PurePosixPath(name).full_match(glob))
        logger.info("files listed at ref", extra={"count": len(matched)})
        return matched

    def read_file_at_ref(self, checkout: Path, ref: str, path: str) -> str:
        self._ref(ref, "show")
        if not path or path.startswith("/"):
            raise _error("show", "invalid path")
        result = self._run("show", checkout, ["show", f"{ref}:{path}"])
        if result.returncode != 0:
            raise self._failure("show", result)
        return result.stdout

    def rebase(self, worktree: Path, base_ref: str) -> Clean | Conflict:
        self._ref(base_ref, "rebase")
        if self.rebase_in_progress(worktree):
            logger.info("git rebase already in progress")
            return Conflict(self._unmerged(worktree))
        result = self._run("rebase", worktree, ["rebase", base_ref])
        return self._rebase_outcome("rebase", worktree, result)

    def continue_rebase(self, worktree: Path) -> Clean | Conflict:
        if not self.rebase_in_progress(worktree):
            raise _error(CONTINUE_OPERATION, NO_REBASE_DETAIL)
        candidates = tuple(sorted({*self._unmerged(worktree), *self._staged(worktree)}))
        with_markers = tuple(name for name in candidates if self._has_new_markers(worktree, name))
        if with_markers:
            logger.info(
                "git rebase has unresolved markers",
                extra={"result": "conflict", "count": len(with_markers)},
            )
            return Conflict(with_markers)
        if candidates:
            staged = self._run("add", worktree, STAGE_FROM_STDIN, stdin_text="\0".join(candidates))
            if staged.returncode != 0:
                raise self._failure("add", staged)
        result = self._run(CONTINUE_OPERATION, worktree, ["rebase", "--continue"])
        return self._rebase_outcome(CONTINUE_OPERATION, worktree, result)

    def abort_rebase(self, worktree: Path) -> None:
        if not self.rebase_in_progress(worktree):
            logger.info("no rebase to abort")
            return
        result = self._run(ABORT_OPERATION, worktree, ["rebase", "--abort"])
        if result.returncode != 0:
            raise self._failure(ABORT_OPERATION, result)
        logger.info("git rebase aborted")

    def commit_leftovers(self, worktree: Path, message: str) -> bool:
        staged = self._run("add", worktree, ["add", "-A"])
        if staged.returncode != 0:
            raise self._failure("add", staged)
        status = self._run("status", worktree, ["status", "--porcelain"])
        if status.returncode != 0:
            raise self._failure("status", status)
        if not status.stdout.strip():
            logger.info("no leftovers to commit")
            return False
        committed = self._run("commit", worktree, ["commit", f"--message={message}"])
        if committed.returncode != 0:
            raise self._failure("commit", committed)
        logger.info("leftovers committed")
        return True

    # info/exclude lives in the common git dir, so one line covers every task worktree
    def exclude_scratch(self, worktree: Path) -> bool:
        result = self._run(
            "rev-parse",
            worktree,
            ["rev-parse", "--path-format=absolute", "--git-path", "info/exclude"],
        )
        if result.returncode != 0:
            raise self._failure("rev-parse", result)
        exclude = Path(result.stdout.strip())
        text = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
        if SCRATCH_EXCLUDE in text.splitlines():
            logger.info("scratch dir already excluded")
            return False
        exclude.parent.mkdir(parents=True, exist_ok=True)
        prefix = "" if not text or text.endswith("\n") else "\n"
        with exclude.open("a", encoding="utf-8") as handle:
            handle.write(f"{prefix}{SCRATCH_EXCLUDE}\n")
        logger.info("scratch dir excluded")
        return True

    def leftover_paths(self, worktree: Path) -> tuple[str, ...]:
        result = self._run(
            "status", worktree, ["status", "--porcelain=v1", "-z", "--untracked-files=all"]
        )
        if result.returncode != 0:
            raise self._failure("status", result)
        return _parse_status(result.stdout)

    def restore_paths(self, worktree: Path, ref: str, paths: list[str], message: str) -> bool:
        self._ref(ref, "restore")
        if not paths:
            return False
        for path in paths:
            self._restore_one(worktree, ref, path)
        changed = self._run(
            "diff", worktree, ["--literal-pathspecs", "diff", "--cached", "--quiet", "--", *paths]
        )
        if changed.returncode == 0:
            logger.info("paths already match base", extra={"count": len(paths)})
            return False
        if changed.returncode != 1:
            raise self._failure("diff", changed)
        committed = self._run(
            "commit",
            worktree,
            ["--literal-pathspecs", "commit", f"--message={message}", "--", *paths],
        )
        if committed.returncode != 0:
            raise self._failure("commit", committed)
        logger.info("paths restored from base", extra={"count": len(paths)})
        return True

    def push(self, worktree: Path, branch: str) -> None:
        _branch(branch, "push")
        self._require_head_on(worktree, branch)
        refspec = f"refs/heads/{branch}:refs/heads/{branch}"
        result = self._run("push", worktree, ["push", "--force-with-lease", REMOTE, refspec])
        if result.returncode != 0:
            detail = failure_detail(result, self._secrets)
            if any(marker in result.stderr for marker in PUSH_REJECTED_MARKERS):
                logger.warning("push rejected", extra={"branch": branch})
                raise PushRejected(branch, f"git push: {detail}")
            stale_lock = self._stale_lock("push", result)
            if stale_lock is not None:
                raise stale_lock
            raise _error("push", detail)
        logger.info("branch pushed", extra={"branch": branch})

    def clean_up(self, checkout: Path, worktree: Path, branch: str) -> None:
        _branch(branch, "clean up")
        if self._bound_worktree(checkout, worktree, branch) is None:
            if worktree.exists():
                logger.warning(
                    "worktree path is not a registered worktree",
                    extra={"branch": branch, "path": str(worktree)},
                )
                raise _error(CLEAN_UP_OPERATION, f"{worktree} is not a registered worktree")
            logger.info("worktree already gone", extra={"branch": branch, "path": str(worktree)})
        else:
            self._remove_step(
                "worktree remove",
                checkout,
                ["worktree", "remove", "--force", str(worktree)],
                WORKTREE_GONE_MARKERS,
                branch,
            )
        self._remove_step("worktree prune", checkout, ["worktree", "prune"], (), branch)
        self._require_worktree_gone(checkout, worktree, branch)
        self._remove_step(
            "branch delete", checkout, ["branch", "-D", branch], BRANCH_GONE_MARKERS, branch
        )
        self._remove_step(
            "push delete",
            checkout,
            ["push", REMOTE, "--delete", branch],
            REMOTE_BRANCH_GONE_MARKERS,
            branch,
        )
        logger.info("task git state removed", extra={"branch": branch})

    def diff_stat(self, worktree: Path, base_sha: str) -> DiffStat:
        self._ref(base_sha, "diff")
        result = self._run("diff", worktree, ["diff", "--numstat", f"{base_sha}...HEAD"])
        if result.returncode != 0:
            raise self._failure("diff", result)
        return _parse_numstat(result.stdout)

    def changed_files(self, worktree: Path, base_sha: str) -> list[str]:
        self._ref(base_sha, "diff")
        # d drops deletions: a removed file is not a test the task added or changed
        args = ["diff", "--name-only", "-z", "--find-renames", "--diff-filter=d"]
        result = self._run("diff", worktree, [*args, f"{base_sha}...HEAD"])
        if result.returncode != 0:
            raise self._failure("diff", result)
        return list(_parse_paths(result.stdout))

    def _restore_one(self, worktree: Path, ref: str, path: str) -> None:
        if self._exists_at_ref(worktree, ref, path):
            args = ["restore", f"--source={ref}", "--staged", "--worktree", "--", path]
        else:
            args = ["rm", "-r", "--quiet", "--ignore-unmatch", "--", path]
        result = self._run(args[0], worktree, ["--literal-pathspecs", *args])
        if result.returncode != 0:
            raise self._failure(args[0], result)

    def _exists_at_ref(self, worktree: Path, ref: str, path: str) -> bool:
        # cat-file -e exits 128 for an absent path and for a broken object alike
        listed = self._run(
            "ls-tree",
            worktree,
            ["--literal-pathspecs", "ls-tree", "-z", "--full-tree", ref, "--", path],
        )
        if listed.returncode != 0:
            raise self._failure("ls-tree", listed)
        return bool(listed.stdout)

    def _bound_worktree(self, checkout: Path, worktree: Path, branch: str) -> _Worktree | None:
        result = self._run(LIST_OPERATION, checkout, ["worktree", "list", "--porcelain", "-z"])
        if result.returncode != 0:
            raise self._failure(LIST_OPERATION, result)
        registered = _parse_worktrees(result.stdout)
        found = next((w for w in registered if w.path.resolve() == worktree.resolve()), None)
        if found is None:
            return None
        if found is registered[0]:
            raise _error(CLEAN_UP_OPERATION, f"{worktree} is the main worktree")
        if found.ref != f"refs/heads/{branch}":
            actual = found.ref or "a detached head"
            detail = f"{worktree} is checked out on {actual}, not {branch}"
            raise _error(CLEAN_UP_OPERATION, detail)
        return found

    def _require_worktree_gone(self, checkout: Path, worktree: Path, branch: str) -> None:
        if not worktree.exists() and self._bound_worktree(checkout, worktree, branch) is None:
            return
        logger.warning(
            "worktree still present after removal",
            extra={"branch": branch, "path": str(worktree)},
        )
        raise _error(CLEAN_UP_OPERATION, f"{worktree} still present after worktree remove")

    def _require_head_on(self, worktree: Path, branch: str) -> None:
        result = self._run("symbolic-ref", worktree, ["symbolic-ref", "--quiet", "--short", "HEAD"])
        if result.returncode == 1:
            raise _error("push", f"{worktree} has a detached head, not {branch}")
        if result.returncode != 0:
            raise self._failure("symbolic-ref", result)
        head = result.stdout.strip()
        if head != branch:
            raise _error("push", f"{worktree} is checked out on {head}, not {branch}")

    def _remove_step(
        self,
        operation: str,
        checkout: Path,
        args: Sequence[str],
        gone_markers: Sequence[str],
        branch: str,
    ) -> None:
        result = self._run(operation, checkout, args)
        if result.returncode == 0:
            return
        if any(marker in result.stderr for marker in gone_markers):
            logger.info("git state already gone", extra={"branch": branch, "result": operation})
            return
        raise self._failure(operation, result)

    def _rebase_outcome(
        self, operation: str, worktree: Path, result: ProcessResult
    ) -> Clean | Conflict:
        if result.returncode == 0:
            logger.info("git rebase finished", extra={"result": "clean"})
            return Clean()
        files = self._unmerged(worktree) if self.rebase_in_progress(worktree) else ()
        if not files:
            raise self._failure(operation, result)
        logger.info("git rebase finished", extra={"result": "conflict", "count": len(files)})
        return Conflict(files)

    def _unmerged(self, worktree: Path) -> tuple[str, ...]:
        result = self._run("diff", worktree, ["diff", "--name-only", "-z", "--diff-filter=U"])
        if result.returncode != 0:
            raise self._failure("diff", result)
        return tuple(sorted(set(_parse_paths(result.stdout))))

    def _staged(self, worktree: Path) -> tuple[str, ...]:
        # staged deletions are dropped: git add by pathspec fails on a path that is gone
        result = self._run(
            "diff", worktree, ["diff", "--cached", "--name-only", "-z", "--diff-filter=d"]
        )
        if result.returncode != 0:
            raise self._failure("diff", result)
        return _parse_paths(result.stdout)

    def _has_new_markers(self, worktree: Path, name: str) -> bool:
        path = worktree / name
        if not path.is_file():
            return False
        size = self._marker_size_of(worktree, name)
        current = _marker_lines(path.read_text(encoding="utf-8", errors="replace"), size)
        if not current:
            return False
        sides: tuple[str, ...] = PICK_SIDES
        if not self._rebase_head_exists(worktree):
            logger.warning("rebase head missing")
            sides = ("HEAD",)
        baselines = [_marker_lines(self._blob_text(worktree, side, name), size) for side in sides]
        return _has_unexplained_markers(current, baselines)

    def _marker_size_of(self, worktree: Path, name: str) -> int:
        result = self._run(
            "check-attr", worktree, ["check-attr", "-z", "conflict-marker-size", "--", name]
        )
        if result.returncode != 0:
            raise self._failure("check-attr", result)
        fields = result.stdout.split("\0")
        if len(fields) < 3:
            raise _error("check-attr", "unreadable output")
        return _marker_size(fields[2])

    def _rebase_head_exists(self, worktree: Path) -> bool:
        result = self._run(
            "rev-parse", worktree, ["rev-parse", "--verify", "--quiet", "REBASE_HEAD"]
        )
        if result.returncode not in (0, 1):
            raise self._failure("rev-parse", result)
        return result.returncode == 0

    def _blob_text(self, worktree: Path, rev: str, name: str) -> str:
        exists = self._run("cat-file", worktree, ["cat-file", "-e", f"{rev}:{name}"])
        if exists.returncode != 0:
            return ""
        shown = self._run("show", worktree, ["show", f"{rev}:{name}"])
        if shown.returncode != 0:
            raise self._failure("show", shown)
        return shown.stdout

    def _run(
        self, operation: str, path: Path, args: Sequence[str], stdin_text: str | None = None
    ) -> ProcessResult:
        try:
            return run(
                (*self._argv_prefix, "-C", str(path), *args),
                cwd=None,
                env=self._env,
                timeout=self._timeout_seconds,
                stdin_text=stdin_text,
            )
        except ProcessError as error:
            raise _error(operation, redact(str(error), self._secrets)) from None

    def _failure(self, operation: str, result: ProcessResult) -> SourceControlError:
        stale_lock = self._stale_lock(operation, result)
        if stale_lock is not None:
            return stale_lock
        return _error(operation, failure_detail(result, self._secrets))

    def _stale_lock(self, operation: str, result: ProcessResult) -> StaleLockError | None:
        found = STALE_LOCK_PATTERN.search(result.stderr)
        if found is None:
            return None
        logger.warning("git lock file left behind", extra={"operation": f"git {operation}"})
        return StaleLockError(f"git {operation}", redact(found.group(1), self._secrets))

    def _ref(self, value: str, operation: str) -> None:
        if not value or value.startswith("-"):
            raise _error(operation, "invalid ref")
