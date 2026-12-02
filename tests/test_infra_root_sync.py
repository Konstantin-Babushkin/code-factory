import os
import re
from pathlib import Path

import pytest
from shell import ProcessResult, run
from stubs import write_script

FACTORY_DIR = Path(__file__).parents[1] / "infra" / "factory"
SYNC = FACTORY_DIR / "sync_root.sh"
UPDATE = FACTORY_DIR / "update.sh"
SCOPE = FACTORY_DIR / "makefile_scope.awk"
GIT_ENV = {
    "PATH": os.environ["PATH"],
    "HOME": "/nonexistent",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}
MAKEFILE_BODY = """\
.PHONY: verify t3.test

verify:
\techo verify

t3.test:
\techo one
"""
T3_ONLY_MAKEFILE = MAKEFILE_BODY.replace("echo one", "echo two")
FACTORY_MAKEFILE = MAKEFILE_BODY.replace("echo verify", "echo verify twice")
HOST_RECIPE_MAKEFILE = "factory.up: g\n\techo a\n\techo b\n"
T3_HEADER_CUT_INTO_HOST_RECIPE = "factory.up: g\n\techo a\nt3.x:\n\techo b\n"
SKIPPED_LINE = re.compile(r"factory-update root: skip: (.*)")


def git(cwd: Path, *arguments: str) -> str:
    result = run(("git", *arguments), cwd=cwd, env=GIT_ENV, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def commit(repo: Path, **files: str) -> str:
    for name, text in files.items():
        path = repo / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        git(repo, "add", str(path))
    git(repo, "commit", "-m", "change")
    return git(repo, "rev-parse", "HEAD")


class Hosts:
    def __init__(self, root: Path) -> None:
        self.origin = root / "origin.git"
        self.root = root / "root"
        self.pusher = root / "pusher"
        git(root, "init", "--bare", "-b", "main", str(self.origin))
        git(root, "clone", str(self.origin), str(self.pusher))
        self.first = commit(self.pusher, **{"README.md": "first", "Makefile": MAKEFILE_BODY})
        git(self.pusher, "push", "origin", "main")
        git(root, "clone", str(self.origin), str(self.root))

    def publish(self, **files: str) -> str:
        sha = commit(self.pusher, **files)
        git(self.pusher, "push", "origin", "main")
        git(self.root, "fetch", "-q", "origin", "main")
        return sha

    def sync(self) -> ProcessResult:
        return run(("sh", str(SYNC)), cwd=self.root, env=GIT_ENV, timeout=30)

    def head(self) -> str:
        return git(self.root, "rev-parse", "HEAD")


@pytest.fixture
def hosts(tmp_path: Path) -> Hosts:
    return Hosts(tmp_path)


def skip_reason(result: ProcessResult) -> str:
    found = SKIPPED_LINE.search(result.stdout)
    assert found, result.stdout
    return found.group(1)


def test_sync_fast_forwards_a_clean_root_on_main(hosts: Hosts) -> None:
    new = hosts.publish(**{"docs__a.md": "a"})

    result = hosts.sync()

    assert result.returncode == 0, result.stderr
    assert hosts.head() == new
    assert f"fast-forwarded root main {hosts.first} -> {new}" in result.stdout
    assert (hosts.root / "docs" / "a.md").read_text(encoding="utf-8") == "a"


def test_sync_twice_changes_nothing_the_second_time(hosts: Hosts) -> None:
    new = hosts.publish(**{"docs__a.md": "a"})
    hosts.sync()

    result = hosts.sync()

    assert hosts.head() == new
    assert f"root already current at {new}" in result.stdout


def test_sync_leaves_a_root_on_another_branch(hosts: Hosts) -> None:
    git(hosts.root, "checkout", "-q", "-b", "feature")
    hosts.publish(**{"docs__a.md": "a"})

    result = hosts.sync()

    assert skip_reason(result) == "root is on feature, not main"
    assert git(hosts.root, "rev-parse", "HEAD") == hosts.first


def test_sync_leaves_a_detached_root(hosts: Hosts) -> None:
    git(hosts.root, "checkout", "-q", "--detach")
    hosts.publish(**{"docs__a.md": "a"})

    result = hosts.sync()

    assert skip_reason(result) == "root is on a detached HEAD"
    assert hosts.head() == hosts.first


def test_sync_leaves_a_root_with_uncommitted_changes(hosts: Hosts) -> None:
    (hosts.root / "README.md").write_text("edited", encoding="utf-8")
    hosts.publish(**{"docs__a.md": "a"})

    result = hosts.sync()

    assert skip_reason(result) == "root has uncommitted changes"
    assert hosts.head() == hosts.first
    assert (hosts.root / "README.md").read_text(encoding="utf-8") == "edited"


def test_sync_ignores_untracked_files(hosts: Hosts) -> None:
    (hosts.root / "scratch.txt").write_text("x", encoding="utf-8")
    new = hosts.publish(**{"docs__a.md": "a"})

    hosts.sync()

    assert hosts.head() == new
    assert (hosts.root / "scratch.txt").exists()


def test_sync_leaves_a_diverged_root(hosts: Hosts) -> None:
    local = commit(hosts.root, **{"local.md": "local"})
    hosts.publish(**{"docs__a.md": "a"})

    result = hosts.sync()

    assert skip_reason(result).startswith("diverged")
    assert hosts.head() == local


def test_sync_leaves_the_root_when_the_diff_touches_infra_factory(hosts: Hosts) -> None:
    hosts.publish(**{"docs__a.md": "a", "infra__factory__update.sh": "echo"})

    result = hosts.sync()

    assert skip_reason(result).startswith("rule infra/factory/")
    assert hosts.head() == hosts.first


def test_sync_leaves_the_root_when_the_makefile_diff_goes_beyond_t3_targets(
    hosts: Hosts,
) -> None:
    hosts.publish(Makefile=FACTORY_MAKEFILE)

    result = hosts.sync()

    assert skip_reason(result).startswith("rule Makefile:")
    assert hosts.head() == hosts.first


def test_sync_goes_on_when_the_makefile_diff_touches_only_t3_targets(hosts: Hosts) -> None:
    new = hosts.publish(Makefile=T3_ONLY_MAKEFILE)

    hosts.sync()

    assert hosts.head() == new


def test_sync_leaves_the_root_when_a_t3_header_is_cut_into_a_host_recipe(hosts: Hosts) -> None:
    base = hosts.publish(Makefile=HOST_RECIPE_MAKEFILE)
    git(hosts.root, "merge", "--ff-only", "-q", "origin/main")
    hosts.publish(Makefile=T3_HEADER_CUT_INTO_HOST_RECIPE)

    result = hosts.sync()

    assert skip_reason(result).startswith("rule Makefile:")
    assert hosts.head() == base


def test_sync_leaves_the_root_when_the_new_makefile_cannot_be_read(hosts: Hosts) -> None:
    hosts.publish(Makefile=T3_ONLY_MAKEFILE)
    fake_bin = hosts.root.parent / "bin"
    fake_bin.mkdir()
    real_git = run(("which", "git"), cwd=hosts.root, env=GIT_ENV, timeout=30).stdout.strip()
    write_script(fake_bin / "git", f'[ "$1" = show ] && exit 1\nexec {real_git} "$@"')

    result = run(
        ("sh", str(SYNC)),
        cwd=hosts.root,
        env={**GIT_ENV, "PATH": f"{fake_bin}:{GIT_ENV['PATH']}"},
        timeout=30,
    )

    assert skip_reason(result).startswith("cannot read Makefile at")
    assert hosts.head() == hosts.first


def test_sync_leaves_the_root_when_origin_main_is_unknown(tmp_path: Path) -> None:
    lonely = tmp_path / "lonely"
    lonely.mkdir()
    git(lonely, "init", "-b", "main")
    head = commit(lonely, **{"README.md": "x"})

    result = run(("sh", str(SYNC)), cwd=lonely, env=GIT_ENV, timeout=30)

    assert result.returncode == 0
    assert skip_reason(result) == "cannot read origin/main"
    assert git(lonely, "rev-parse", "HEAD") == head


FAKE_DOCKER = """\
case "$1" in
  inspect) echo sha256:aaaa ;;
  image) echo "$PIN_SHA" ;;
  *) echo "fake docker: unexpected $*" >&2; exit 2 ;;
esac
"""


def update_in_clone(hosts: Hosts, tmp_path: Path, pin: str) -> ProcessResult:
    factory = hosts.root / "infra" / "factory"
    factory.mkdir(parents=True)
    for source in (UPDATE, SYNC, SCOPE):
        (factory / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "docker", FAKE_DOCKER)
    env = {**GIT_ENV, "PATH": f"{bin_dir}:{GIT_ENV['PATH']}", "PIN_SHA": pin}
    return run(("sh", "infra/factory/update.sh", "radar"), cwd=hosts.root, env=env, timeout=30)


def test_update_advances_the_root_even_when_the_image_is_current(
    hosts: Hosts, tmp_path: Path
) -> None:
    new = hosts.publish(**{"docs__a.md": "a"})

    result = update_in_clone(hosts, tmp_path, pin=new)

    assert result.returncode == 0, result.stderr
    assert hosts.head() == new
    assert "skip: image is current" in result.stdout


def test_update_advances_the_root_when_the_diff_has_no_cf_change(
    hosts: Hosts, tmp_path: Path
) -> None:
    new = hosts.publish(**{"docs__a.md": "a"})

    result = update_in_clone(hosts, tmp_path, pin=hosts.first)

    assert result.returncode == 0, result.stderr
    assert hosts.head() == new
    assert "skip: no cf change" in result.stdout


def test_update_advances_the_root_when_the_new_sha_failed_before(
    hosts: Hosts, tmp_path: Path
) -> None:
    new = hosts.publish(**{"t3__x.ts": "x"})
    common_dir = Path(git(hosts.root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    (common_dir / "factory-update.failed").write_text(f"{new}\n", encoding="utf-8")

    result = update_in_clone(hosts, tmp_path, pin=hosts.first)

    assert result.returncode == 0, result.stderr
    assert hosts.head() == new
    assert "failed before" in result.stdout
