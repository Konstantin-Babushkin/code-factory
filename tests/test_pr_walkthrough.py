import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".ai_skills/pr-walkthrough/scripts/render.py"
PR = "https://github.com/o/r/pull/7"
DIFF = """diff --git a/src/app.py b/src/app.py
index 1..2 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,3 +1,4 @@
 keep
-old
+new
+more
diff --git a/docs/a.md b/docs/a.md
new file mode 100644
--- /dev/null
+++ b/docs/a.md
@@ -0,0 +1 @@
+doc
"""


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pr_walkthrough_render", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


R = _load()


Json = dict[str, object]
DROP = object()


def _put(data: Json, path: tuple[str | int, ...], value: object) -> None:
    node: object = data
    for key in path[:-1]:
        node = cast("Json", node)[key] if isinstance(key, str) else cast("list[object]", node)[key]
    last = path[-1]
    if value is DROP:
        del cast("Json", node)[cast("str", last)]
    elif isinstance(last, str):
        cast("Json", node)[last] = value
    else:
        cast("list[object]", node)[last] = value


def _data() -> Json:
    flow = [{"text": "a"}, {"text": "b", "tone": "good"}]
    return {
        "meta": {"number": 7, "title": "T", "url": PR, "base": "main", "head": "x"},
        "context": {"why": ["w"], "what": ["x"], "how": ["h"]},
        "before_after": {
            "before": {"bullets": ["b"], "flow": flow},
            "after": {"bullets": ["a"], "flow": flow},
        },
        "proofs": [{"claim": "c", "by": "ci", "status": "pass", "url": "https://ci/1"}],
        "notes": {"src/app.py": "prod change"},
        "views": [
            {
                "id": "v",
                "label": "V",
                "color": "#000",
                "nodes": [
                    {
                        "id": "n1",
                        "title": "N1",
                        "col": 0,
                        "row": 0,
                        "files": [{"path": "src/app.py", "line": 2}],
                    },
                    {"id": "n2", "title": "N2", "col": 1, "row": 0},
                ],
                "edges": [{"from": "n1", "to": "n2", "label": "calls"}],
                "tour": [{"node": "n1", "text": "t1"}, {"node": "n2", "text": "t2"}],
            }
        ],
    }


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], "no"),
        (["pass"], "ok"),
        (["pass", "claimed"], "check"),
        (["pass", "claimed", "missing"], "no"),
        (["pass", "fail"], "no"),
    ],
)
def test_verdict(statuses: list[str], expected: str) -> None:
    assert R.verdict([{"status": s} for s in statuses]) == expected


def test_diff_stats_counts_added_and_deleted_lines_per_file() -> None:
    assert R.diff_stats(DIFF) == {"src/app.py": (2, 1), "docs/a.md": (1, 0)}


def test_diff_url_uses_the_sha256_anchor_of_the_path() -> None:
    url = R.diff_url(PR, "src/app.py", 2)
    assert url.startswith(f"{PR}/files#diff-")
    assert url.endswith("R2")
    assert len(url.split("#diff-")[1]) == 64 + 2


def test_valid_data_has_no_errors() -> None:
    assert R.validate(_data(), {"src/app.py", "docs/a.md"}) == []


TWO_EDGES = [{"from": "n1", "to": "n2"}, {"from": "n1", "to": "zz"}]
TWO_STEPS = [{"node": "n1", "text": "t1"}, {"node": "zz", "text": "t"}]


@pytest.mark.parametrize(
    ("path", "value", "error"),
    [
        (("context", "why"), ["x" * 71], "context.why: bullet > 70 chars"),
        (("context", "how"), [], "context.how: need 1-3 bullets"),
        (("before_after", "after", "flow"), [{"text": "only"}], "before_after.after: need 2-5"),
        (("before_after", "before", "flow", 0, "tone"), "meh", "tone must be bad|good"),
        (("proofs",), DROP, "proofs missing"),
        (("proofs", 0, "status"), "ok", "proofs[0]: status must be one of"),
        (("notes", "nope.py"), "x", "notes: 'nope.py' not in PR diff"),
        (("views", 0, "edges"), TWO_EDGES, "edge to 'zz' not a node"),
        (("views", 0, "nodes", 1, "col"), 0, "two nodes share a col/row cell"),
        (("views", 0, "tour"), TWO_STEPS, "tour node 'zz' not a node"),
        (("views", 0, "nodes", 1, "id"), DROP, "v: node 1 has no id"),
        (("context",), "why", "malformed JSON shape"),
    ],
)
def test_invalid_data_is_reported_by_name(
    path: tuple[str | int, ...], value: object, error: str
) -> None:
    data = _data()
    _put(data, path, value)
    errs = R.validate(data, {"src/app.py", "docs/a.md"})
    assert any(error in e for e in errs), errs


def test_render_page_carries_every_section_in_the_chosen_language() -> None:
    page = R.render(_data(), R.diff_stats(DIFF), "ru")
    for text in (
        "Контекст",
        "До / после",
        "Доказательства",
        "Готов: всё доказано",
        "Изменения",
        "prod change",
    ):
        assert text in page
    assert "$" not in page.split("<script>")[0].replace("&#x27;", "")
    assert "http" not in page.split("<style>")[1].split("</style>")[0]


def test_unknown_language_falls_back_to_english() -> None:
    assert R.load_ui("xx")["context"] == "Context"


def test_cli_writes_the_page_and_rejects_bad_data(tmp_path: Path) -> None:
    diff = tmp_path / "7.diff"
    diff.write_text(DIFF)
    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text(json.dumps(_data()))
    data = _data()
    _put(data, ("proofs", 0, "status"), "ok")
    bad.write_text(json.dumps(data))
    out = tmp_path / "7.html"
    base = [sys.executable, str(SCRIPT), "--diff", str(diff), "--lang", "en", "--out", str(out)]

    ok = subprocess.run(
        [*base, "--data", str(good)], capture_output=True, text=True, check=False, cwd=tmp_path
    )
    assert ok.returncode == 0, ok.stderr
    assert "Ready: every claim has proof" in out.read_text()

    rejected = subprocess.run(
        [*base, "--data", str(bad)], capture_output=True, text=True, check=False, cwd=tmp_path
    )
    assert rejected.returncode == 1
    assert "proofs[0]: status must be one of" in rejected.stderr
