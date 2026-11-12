cd /home/factory/.t3/worktrees/code-factory/cf-T-0003-2026-11-09-co-23a3b6bee0b3e290 && {
uv run python - <<'PY'
import os, subprocess, tempfile
from pathlib import Path
from code_factory.clients.git import PROGRAM, GitClient
from code_factory.ports import SourceControlError
def sh(cwd, *a): subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, env=env)
def scenario(extra):
    root = Path(tempfile.mkdtemp()); r = root / "r"
    sh(root, "init", "-q", "-b", "main", str(r))
    (r / "a.txt").write_text("one\ntwo\n"); (r / "old.txt").write_text("x\n")
    sh(r, "add", "-A"); sh(r, "commit", "-qm", "seed"); sh(r, "checkout", "-qb", "br")
    (r / "a.txt").write_text("branch\ntwo\n"); sh(r, "mv", "old.txt", "new.txt"); extra(r)
    sh(r, "add", "-A"); sh(r, "commit", "-qm", "br"); sh(r, "checkout", "-q", "main")
    (r / "a.txt").write_text("main\ntwo\n"); sh(r, "commit", "-qam", "m"); sh(r, "checkout", "-q", "br")
    c = GitClient(PROGRAM, env=env, timeout_seconds=30)
    first = c.rebase(r, "main"); (r / "a.txt").write_text("merged\ntwo\n")
    return r, c, first
env = {"PATH": os.environ["PATH"], "HOME": tempfile.mkdtemp(), "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
def good(r):
    (r / "café.txt").write_text("c\n"); (r / "with space.txt").write_text("s\n")
    (r / "g[1].txt").write_text("g\n"); (r / "bin.dat").write_bytes(b"\x00\x01\xff\x00")
r, c, first = scenario(good)
print("first:", first)
print("continue:", c.continue_rebase(r))
root = Path(tempfile.mkdtemp()); q = root / "q"
sh(root, "init", "-q", "-b", "main", str(q)); (q / "café.txt").write_text("one\n")
sh(q, "add", "-A"); sh(q, "commit", "-qm", "seed"); sh(q, "checkout", "-qb", "br")
(q / "café.txt").write_text("branch\n"); sh(q, "commit", "-qam", "b"); sh(q, "checkout", "-q", "main")
(q / "café.txt").write_text("main\n"); sh(q, "commit", "-qam", "m"); sh(q, "checkout", "-q", "br")
qc = GitClient(PROGRAM, env=env, timeout_seconds=30)
print("non-ascii conflict:", qc.rebase(q, "main"), qc.continue_rebase(q))
def bad(r): (r / os.fsdecode(b"bad\xff.txt")).write_text("b\n")
r, c, _ = scenario(bad)
try:
    c.continue_rebase(r); print("undecodable: no error")
except SourceControlError as e:
    print("undecodable:", "unsupported path" if "unsupported path" in str(e) else "other error", "| in progress:", c.rebase_in_progress(r))
PY
} 2>&1 | tail -4
