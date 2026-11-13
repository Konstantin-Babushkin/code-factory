from pathlib import Path

DEBT_DIR = Path(__file__).resolve().parents[1] / "docs" / "tech_debt"
ACTIVE_DIR = DEBT_DIR / "active"
RESOLVED_DIR = DEBT_DIR / "resolved"
CLOSED_STATUSES = frozenset({"resolved", "wontfix"})
SEVERITIES = frozenset({"blocker", "must", "nice"})
EFFORTS = frozenset({"low", "high"})


def label_value(text: str, label: str) -> str | None:
    for line in text.splitlines():
        if line.startswith(label):
            return line[len(label) :].strip()
    return None


def label_findings(text: str) -> list[str]:
    findings: list[str] = []
    for label, allowed in (("Severity:", SEVERITIES), ("Effort:", EFFORTS)):
        value = label_value(text, label)
        name = label.removesuffix(":")
        if value is None:
            findings.append(f"{name}: missing")
        elif value not in allowed:
            findings.append(f"{name}: invalid")
    return findings


def closed_findings(text: str) -> list[str]:
    status = label_value(text, "Status:")
    if status not in CLOSED_STATUSES:
        return ["Status: not resolved or wontfix"]
    if status == "wontfix" and label_value(text, "Closed:") is None:
        return ["Closed: missing"]
    return []


def test_valid_labels_have_no_findings() -> None:
    assert label_findings("Severity: must\nEffort: low\n") == []


def test_trailing_spaces_after_the_value_are_accepted() -> None:
    assert label_findings("Severity: nice  \nEffort: high \n") == []


def test_missing_severity_is_reported() -> None:
    assert label_findings("Effort: low\n") == ["Severity: missing"]


def test_template_placeholder_severity_is_invalid() -> None:
    text = "Severity: <blocker | must | nice>\nEffort: low\n"

    assert label_findings(text) == ["Severity: invalid"]


def test_unknown_effort_is_invalid() -> None:
    assert label_findings("Severity: must\nEffort: medium\n") == ["Effort: invalid"]


def test_lowercase_label_counts_as_missing() -> None:
    assert label_findings("Severity: must\neffort: low\n") == ["Effort: missing"]


def test_first_matching_line_decides() -> None:
    text = "Severity: must\nEffort: medium\nEffort: low\n"

    assert label_findings(text) == ["Effort: invalid"]


def test_every_active_debt_item_has_valid_labels() -> None:
    findings = [
        f"{path.name}: {finding}"
        for path in sorted(ACTIVE_DIR.rglob("*.md"))
        for finding in label_findings(path.read_text())
    ]

    assert findings == []


def test_resolved_item_has_no_closed_findings() -> None:
    assert closed_findings("Status: resolved\nResolved in: abc123\n") == []


def test_wontfix_item_with_a_reason_has_no_closed_findings() -> None:
    assert closed_findings("Status: wontfix\nClosed: 2026-11-12, duplicate\n") == []


def test_wontfix_item_without_a_reason_is_reported() -> None:
    assert closed_findings("Status: wontfix\n") == ["Closed: missing"]


def test_active_status_under_resolved_is_reported() -> None:
    assert closed_findings("Status: active\n") == ["Status: not resolved or wontfix"]


def test_every_closed_debt_item_has_a_closed_status() -> None:
    findings = [
        f"{path.name}: {finding}"
        for path in sorted(RESOLVED_DIR.rglob("*.md"))
        for finding in closed_findings(path.read_text())
    ]

    assert findings == []
