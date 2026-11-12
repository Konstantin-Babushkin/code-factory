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

(m / "docs").mkdir()
commit_file(m, e, "docs/merge.md", DOC, "docs: merge guide")
git(w, e, "reset", "--hard", "main")
branch_commit({"docs/merge.md": DOC.replace("intro", "intro v2"), "a.txt": "branch\ntwo\n"})
commit_file(m, e, "a.txt", "main\ntwo\n", "feat: main")
first = c.rebase(w, "main")
(w / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")
second = c.continue_rebase(w)
shown = git(w, e, "show", "HEAD:docs/merge.md") if second == Clean() else ""
ok = first == Conflict(("a.txt",)) and second == Clean() and not c.rebase_in_progress(w) and shown.startswith("intro v2") and ">>>>>>> topic" in shown
print("EDITED FILE KEPT" if ok else f"FAILED {first} {second}")
' 2>/dev/null | tail -1
