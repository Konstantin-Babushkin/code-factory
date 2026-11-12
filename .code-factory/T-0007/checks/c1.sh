uv run python -c '
from pathlib import Path
from code_factory.clients.git import GitClient
from code_factory.ports import SourceControlError
c = GitClient(("/nonexistent/git",), env={}, timeout_seconds=5)
bad = ["main", "HEAD:refs/heads/main", "a:b", "cf/a:b", "cf/a..b", "cf/a b", "cf/a\tb", "cf/a/", "cf/", "cf//a", "cf/a.lock", "cf/a.", "cf/a@{1}", "cf/a~1", "cf/a^", "cf/a?", "cf/a*", "cf/a[", "cf/a\\b", "refs/heads/cf/a", "-x", "", "+cf/a"]
ok = True
for name in bad:
    for op, call in (("push", lambda n: c.push(Path("/tmp"), n)), ("clean_up", lambda n: c.clean_up(Path("/tmp"), Path("/tmp/x"), n))):
        try:
            call(name)
            print("NOT REJECTED", op, repr(name)); ok = False
        except SourceControlError as e:
            if "invalid branch" not in str(e):
                print("WRONG ERROR", op, repr(name), e); ok = False
print("ALL REJECTED" if ok else "FAILED")
' 2>/dev/null | tail -1
