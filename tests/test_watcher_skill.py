from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / ".ai_skills" / "watcher" / "SKILL.md"

MISSED_SHIFT_RULE_PARTS = (
    "has no log key and no report key",
    '"did":[],"open":["no watcher thread ran"],"forTheHuman":[]}',
    "history is never backfilled",
    "Skip the report when you are not the holder.",
)


def test_skill_reports_an_ended_shift_that_has_no_log() -> None:
    text = SKILL.read_text()
    missing = [part for part in MISSED_SHIFT_RULE_PARTS if part not in text]
    assert missing == []
