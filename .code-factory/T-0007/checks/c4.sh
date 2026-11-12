PYTHONPATH=tests uv run python -c '
import tempfile
from pathlib import Path
from gitrepos import git, make_repos
from code_factory.clients.git import GitClient
from code_factory.ports import SourceControlError
repos = make_repos(Path(tempfile.mkdtemp()))
c = GitClient(("git",), env=repos.env, timeout_seconds=30)
try:
    c.clean_up(repos.checkout, repos.checkout.parent / "gone", "main")
    print("FAILED: no error")
except SourceControlError as e:
    local = git(repos.checkout, repos.env, "branch", "--list", "main")
    remote = git(repos.checkout, repos.env, "ls-remote", "--heads", "origin", "main")
    print("MAIN KEPT" if "invalid branch" in str(e) and local and remote else f"FAILED {e} {local!r} {remote!r}")
' 2>/dev/null | tail -1
