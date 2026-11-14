uv run python - <<'PY'
import logging, os, stat, tempfile
from pathlib import Path
from code_factory.clients.t3 import T3Client
from code_factory.ports import AgentIDEOutcomeUnknown
from code_factory.models import ThreadSpec
records = []
class H(logging.Handler):
    def emit(self, r): records.append(r)
logging.getLogger("code_factory").addHandler(H()); logging.getLogger("code_factory").setLevel(logging.INFO)
def client(hung):
    d = Path(tempfile.mkdtemp()); s = d / "t3"
    s.write_text(f'#!/bin/sh\ncase "$1 $2" in\n  "{hung}") exec sleep 30 ;;\n  *) echo "[]" ;;\nesac\n'); s.chmod(0o755)
    return T3Client((str(s),), env={"PATH": os.environ["PATH"]}, timeout_seconds=0.5)
for hung, call in [("thread start", lambda c: c.start_thread(Path("/tmp"), "hi", ThreadSpec(title="0001 discuss x", worktree_base="main", branch="cf/T-0001-probe", task_id="T-0001"))),
                   ("thread send", lambda c: c.send("thr-probe", "hi"))]:
    try: call(client(hung)); print(hung, "NO-ERROR")
    except AgentIDEOutcomeUnknown as e: pass
    r = [x for x in records if x.getMessage() == "t3 call outcome unknown"][-1]
    print(hung, "|", getattr(r, "result", None), "|", getattr(r, "branch", None), "|", getattr(r, "thread_id", None))
PY
