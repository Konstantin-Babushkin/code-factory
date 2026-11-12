uv run python -c '
from pathlib import Path
from code_factory.clients.git import GitClient
from code_factory.ports import SourceControlError
c = GitClient(("/nonexistent/git",), env={}, timeout_seconds=5)
good = ["cf/T-0001", "cf/T-0007-2026-11-09-git-ref-guard-allows-refspecs", "cf/T-0007-2026-11-09-git-ref-guard-allows-refspecs-01-discuss", "cf/T-0012-a.b_c"]
ok = True
for name in good:
    for op, call in (("push", lambda n: c.push(Path("/tmp"), n)), ("clean_up", lambda n: c.clean_up(Path("/tmp"), Path("/tmp/x"), n))):
        try:
            call(name)
        except SourceControlError as e:
            if "cannot start git" not in str(e):
                print("GUARD BLOCKED", op, repr(name), e); ok = False
print("ALL ACCEPTED" if ok else "FAILED")
' 2>/dev/null | tail -1
