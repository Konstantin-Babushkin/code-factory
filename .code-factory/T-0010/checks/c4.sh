PYTHONPATH=tests uv run python -c '
import tempfile
from pathlib import Path
from gitrepos import git, make_repos, commit_file
from code_factory.clients.git import GitClient
from code_factory.models import Clean, Conflict
repos = make_repos(Path(tempfile.mkdtemp()))
c = GitClient(("git",), env=repos.env, timeout_seconds=30)
w, m, e = repos.worktree, repos.checkout, repos.env
DOC = "intro\n<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> topic\nend\n"
def branch_commit(files):
    (w / "docs").mkdir(exist_ok=True)
    for name, text in files.items():
        (w / name).write_text(text, encoding="utf-8")
    git(w, e, "add", "-A")
    git(w, e, "commit", "--message", "feat: branch")

(m / ".gitattributes").write_text("a.txt conflict-marker-size=10\n", encoding="utf-8")
git(m, e, "add", ".gitattributes")
git(m, e, "commit", "--message", "chore: attrs")
git(w, e, "reset", "--hard", "main")
branch_commit({"a.txt": "branch\ntwo\n"})
commit_file(m, e, "a.txt", "main\ntwo\n", "feat: main")
first = c.rebase(w, "main")
size10 = "<<<<<<<<<< HEAD" in (w / "a.txt").read_text(encoding="utf-8")
left = c.continue_rebase(w)
(w / "a.txt").write_text("merged\n<<<<<<< example\ntwo\n", encoding="utf-8")
done = c.continue_rebase(w)
ok = size10 and first == Conflict(("a.txt",)) and left == Conflict(("a.txt",)) and done == Clean() and not c.rebase_in_progress(w)
print("MARKER SIZE HONORED" if ok else f"FAILED {size10} {first} {left} {done}")
' 2>/dev/null | tail -1
