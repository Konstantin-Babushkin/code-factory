PYTHONPATH=tests uv run python -c '
import tempfile
from pathlib import Path
from gitrepos import BRANCH, commit_file, git, make_repos
from code_factory.clients.git import GitClient
tmp = Path(tempfile.mkdtemp())
repos = make_repos(tmp)
log = tmp / "argv.log"
wrapper = ("sh", "-c", "printf \"%s\\n\" \"$*\" >> \"$ARGV_LOG\"; exec git \"$@\"", "git")
c = GitClient(wrapper, env={**repos.env, "ARGV_LOG": str(log)}, timeout_seconds=30)
commit_file(repos.worktree, repos.env, "b.txt", "x\n", "feat: b")
c.push(repos.worktree, BRANCH)
pushes = [l for l in log.read_text().splitlines() if " push " in l]
remote = git(repos.checkout, repos.env, "ls-remote", "--heads", "origin", BRANCH)
head = git(repos.worktree, repos.env, "rev-parse", "HEAD")
expected = "push --force-with-lease origin refs/heads/cf/T-0001:refs/heads/cf/T-0001"
print("REFSPEC OK" if any(l.endswith(expected) for l in pushes) and remote.split()[0] == head else f"FAILED {pushes} {remote}")
' 2>/dev/null | tail -1
