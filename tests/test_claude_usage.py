import json
import logging
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from code_factory.clients.claude_usage import ClaudeUsageReader
from code_factory.health import run_cost_usd
from code_factory.models import TokenUsage, UsageLimitHit
from code_factory.ports import UsageFormatError, UsageSource

FIXTURE = Path(__file__).parent / "fixtures" / "claude" / "session_sample.jsonl"
CWD = Path("/home/factory/.t3/worktrees/repo/cf-T-0001-x")
OTHER_CWD = Path("/home/factory/.t3/worktrees/repo/cf-T-0002-y")
T0 = datetime(2026, 11, 9, 10, 0, 0, tzinfo=UTC)


def assistant_line(
    message_id: str,
    cwd: Path,
    at: datetime,
    output_tokens: int | str = 10,
    usage: bool = True,
) -> str:
    message: dict[str, object] = {
        "id": message_id,
        "model": "claude-sonnet-5-5",
        "role": "assistant",
    }
    if usage:
        message["usage"] = {
            "input_tokens": 1,
            "output_tokens": output_tokens,
            "cache_creation_input_tokens": 2,
            "cache_read_input_tokens": 3,
        }
    return json.dumps(
        {"type": "assistant", "cwd": str(cwd), "timestamp": at.isoformat(), "message": message}
    )


def zero_usage_line(
    message_id: str, cwd: Path, at: datetime, model: str = "<synthetic>", cache_read: int = 0
) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "cwd": str(cwd),
            "timestamp": at.isoformat(),
            "message": {
                "id": message_id,
                "model": model,
                "role": "assistant",
                "usage": {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": cache_read,
                },
            },
        }
    )


def api_error_line(error: str, cwd: Path, at: datetime | None) -> str:
    record: dict[str, object] = {
        "type": "assistant",
        "cwd": str(cwd),
        "isApiErrorMessage": True,
        "error": error,
        "apiErrorStatus": 429,
        "message": {
            "id": f"err_{error}",
            "model": "<synthetic>",
            "role": "assistant",
            "usage": {
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            },
        },
    }
    if at is not None:
        record["timestamp"] = at.isoformat()
    return json.dumps(record)


def write_transcript(
    projects: Path, relative: str, lines: list[str], mtime: datetime = T0 + timedelta(days=1)
) -> Path:
    path = projects / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.utime(path, (mtime.timestamp(), mtime.timestamp()))
    return path


def install_fixture(projects: Path) -> Path:
    path = projects / "-encoded-cwd" / "session.jsonl"
    path.parent.mkdir(parents=True)
    shutil.copy(FIXTURE, path)
    stamp = (T0 + timedelta(days=1)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_reader_satisfies_usage_source(tmp_path: Path) -> None:
    source: UsageSource = ClaudeUsageReader(tmp_path)
    assert source.usage_since(T0) == []


def test_fixture_usage_maps_every_token_field(tmp_path: Path) -> None:
    install_fixture(tmp_path)

    usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    assert len(usages) == 17
    assert usages[0] == TokenUsage(
        message_id="msg_0001",
        model="claude-opus-5-5",
        at=datetime(2026, 11, 16, 1, 8, 16, 654000, tzinfo=UTC),
        input_tokens=2,
        output_tokens=155,
        cache_write_tokens=16330,
        cache_read_tokens=27844,
    )
    assert usages[-1] == TokenUsage(
        message_id="msg_0017",
        model="claude-opus-5-5",
        at=datetime(2026, 11, 16, 1, 11, 23, 480000, tzinfo=UTC),
        input_tokens=2,
        output_tokens=479,
        cache_write_tokens=427,
        cache_read_tokens=63711,
    )


def token_count(counts: dict[str, object], key: str) -> int:
    value = counts[key]
    assert isinstance(value, int)
    return value


def cost_state_totals(path: Path) -> dict[str, tuple[int, int, int, int]]:
    model_usage: object = None
    for text in path.read_text(encoding="utf-8").splitlines():
        raw: object = json.loads(text)
        if isinstance(raw, dict) and raw.get("type") == "cost-state":
            model_usage = raw["modelUsage"]
    assert isinstance(model_usage, dict)
    totals: dict[str, tuple[int, int, int, int]] = {}
    for model, counts in model_usage.items():
        assert isinstance(model, str)
        assert isinstance(counts, dict)
        totals[model] = (
            token_count(counts, "inputTokens"),
            token_count(counts, "outputTokens"),
            token_count(counts, "cacheCreationInputTokens"),
            token_count(counts, "cacheReadInputTokens"),
        )
    return totals


def test_fixture_usage_matches_cost_state_totals(tmp_path: Path) -> None:
    install_fixture(tmp_path)

    usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    summed: dict[str, tuple[int, int, int, int]] = {}
    for usage in usages:
        prior = summed.get(usage.model, (0, 0, 0, 0))
        summed[usage.model] = (
            prior[0] + usage.input_tokens,
            prior[1] + usage.output_tokens,
            prior[2] + usage.cache_write_tokens,
            prior[3] + usage.cache_read_tokens,
        )
    assert summed == cost_state_totals(FIXTURE)


def test_repeated_message_id_yields_one_usage_last_line_wins(tmp_path: Path) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [
            assistant_line("msg_1", CWD, T0 + timedelta(seconds=1), output_tokens=10),
            assistant_line("msg_1", CWD, T0 + timedelta(seconds=2), output_tokens=99),
        ],
    )

    usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    assert [(u.message_id, u.output_tokens) for u in usages] == [("msg_1", 99)]


def test_non_usage_lines_are_ignored(tmp_path: Path) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [
            json.dumps(
                {
                    "type": "user",
                    "cwd": str(CWD),
                    "timestamp": T0.isoformat(),
                    "message": {"content": []},
                }
            ),
            json.dumps({"type": "summary", "summary": "x", "leafUuid": "y"}),
            assistant_line("msg_1", CWD, T0 + timedelta(seconds=1), usage=False),
            assistant_line("msg_2", CWD, T0 + timedelta(seconds=2)),
        ],
    )

    usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    assert [u.message_id for u in usages] == ["msg_2"]


def test_lines_before_since_are_dropped(tmp_path: Path) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [
            assistant_line("old", CWD, T0 - timedelta(seconds=1)),
            assistant_line("edge", CWD, T0),
            assistant_line("new", CWD, T0 + timedelta(seconds=1)),
        ],
    )

    usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    assert [u.message_id for u in usages] == ["edge", "new"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_file_older_than_since_is_not_opened(tmp_path: Path) -> None:
    stale = write_transcript(
        tmp_path,
        "p/stale.jsonl",
        [assistant_line("stale", CWD, T0 - timedelta(days=2))],
        mtime=T0 - timedelta(days=1),
    )
    stale.chmod(0)
    write_transcript(
        tmp_path, "p/fresh.jsonl", [assistant_line("fresh", CWD, T0 + timedelta(seconds=1))]
    )

    try:
        usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)
    finally:
        stale.chmod(0o600)

    assert [u.message_id for u in usages] == ["fresh"]


def test_subagent_transcript_with_same_cwd_counts(tmp_path: Path) -> None:
    write_transcript(
        tmp_path, "p/s.jsonl", [assistant_line("main", CWD, T0 + timedelta(seconds=1))]
    )
    write_transcript(
        tmp_path,
        "p/s/subagents/agent-1.jsonl",
        [assistant_line("sub", CWD, T0 + timedelta(seconds=2))],
    )

    usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    assert [u.message_id for u in usages] == ["main", "sub"]


def test_usage_for_excludes_other_cwd_and_usage_since_includes_all(tmp_path: Path) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [
            assistant_line("late", CWD, T0 + timedelta(seconds=9)),
            assistant_line("other", OTHER_CWD, T0 + timedelta(seconds=5)),
            assistant_line("early", CWD, T0 + timedelta(seconds=1)),
        ],
    )
    reader = ClaudeUsageReader(tmp_path)

    assert [u.message_id for u in reader.usage_for(CWD, T0)] == ["early", "late"]
    assert [u.message_id for u in reader.usage_since(T0)] == ["early", "other", "late"]


def test_non_json_line_is_skipped_and_counted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        ["{not json", assistant_line("msg_1", CWD, T0 + timedelta(seconds=1)), "[1, 2", '"text"'],
    )

    with caplog.at_level(logging.WARNING):
        usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    assert [u.message_id for u in usages] == ["msg_1"]
    skipped = [r for r in caplog.records if r.getMessage() == "transcript lines skipped"]
    assert len(skipped) == 1
    assert skipped[0].__dict__["count"] == 2


def skip_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == "transcript usage line skipped"]


def test_unparseable_usage_is_skipped_and_logged_with_file_and_line_but_no_content(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write_transcript(
        tmp_path,
        "p/session-7.jsonl",
        [
            assistant_line("msg_1", CWD, T0 + timedelta(seconds=1)),
            assistant_line("msg_2", CWD, T0 + timedelta(seconds=2), output_tokens="many"),
        ],
    )

    with caplog.at_level(logging.WARNING):
        usages = ClaudeUsageReader(tmp_path).usage_for(CWD, T0)

    assert [u.message_id for u in usages] == ["msg_1"]
    records = skip_records(caplog)
    assert len(records) == 1
    extras = records[0].__dict__
    assert extras["transcript"] == "session-7.jsonl"
    assert extras["line_number"] == 2
    assert extras["reason"] == "invalid usage record"
    for content in ("many", "msg_2"):
        assert content not in records[0].getMessage()
        assert content not in str(extras)


def test_negative_token_count_is_skipped(tmp_path: Path) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [assistant_line("msg_1", CWD, T0 + timedelta(seconds=1), output_tokens=-5)],
    )

    assert ClaudeUsageReader(tmp_path).usage_since(T0) == []


def test_assistant_usage_without_timestamp_is_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    line = json.loads(assistant_line("msg_1", CWD, T0))
    del line["timestamp"]
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [json.dumps(line), assistant_line("msg_2", CWD, T0 + timedelta(seconds=2))],
    )

    with caplog.at_level(logging.WARNING):
        usages = ClaudeUsageReader(tmp_path).usage_since(T0)

    assert [u.message_id for u in usages] == ["msg_2"]
    records = skip_records(caplog)
    assert len(records) == 1
    assert records[0].__dict__["line_number"] == 1
    assert records[0].__dict__["reason"] == "usage record without timestamp"


def test_partial_usage_object_is_skipped(tmp_path: Path) -> None:
    line = json.loads(assistant_line("msg_1", CWD, T0 + timedelta(seconds=1)))
    line["message"]["usage"] = {"input_tokens": 1}
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [json.dumps(line), assistant_line("msg_2", CWD, T0 + timedelta(seconds=2))],
    )

    usages = ClaudeUsageReader(tmp_path).usage_since(T0)

    assert [u.message_id for u in usages] == ["msg_2"]


def test_synthetic_zero_usage_record_is_dropped_and_cost_is_zero(tmp_path: Path) -> None:
    write_transcript(
        tmp_path, "p/s.jsonl", [zero_usage_line("syn_1", CWD, T0 + timedelta(seconds=1))]
    )
    reader = ClaudeUsageReader(tmp_path)

    assert reader.usage_for(CWD, T0) == []
    assert reader.usage_since(T0) == []
    assert run_cost_usd(reader.usage_since(T0), {}) == 0.0


def test_zero_usage_record_with_real_model_is_dropped(tmp_path: Path) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [zero_usage_line("zero_1", CWD, T0 + timedelta(seconds=1), model="claude-sonnet-5-5")],
    )

    assert ClaudeUsageReader(tmp_path).usage_since(T0) == []


def test_record_with_only_cache_read_tokens_is_kept(tmp_path: Path) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [zero_usage_line("cache_1", CWD, T0 + timedelta(seconds=1), cache_read=5)],
    )

    usages = ClaudeUsageReader(tmp_path).usage_since(T0)

    assert [(u.message_id, u.cache_read_tokens) for u in usages] == [("cache_1", 5)]


def test_synthetic_zero_line_next_to_priced_line_leaves_only_the_priced_record(
    tmp_path: Path,
) -> None:
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [
            zero_usage_line("syn_1", CWD, T0 + timedelta(seconds=1)),
            assistant_line("msg_1", CWD, T0 + timedelta(seconds=2)),
        ],
    )

    usages = ClaudeUsageReader(tmp_path).usage_since(T0)

    assert [u.message_id for u in usages] == ["msg_1"]


def test_missing_projects_dir_yields_empty(tmp_path: Path) -> None:
    reader = ClaudeUsageReader(tmp_path / "absent")

    assert reader.usage_for(CWD, T0) == []
    assert reader.usage_since(T0) == []


def test_from_environ_reads_projects_under_home(tmp_path: Path) -> None:
    write_transcript(
        tmp_path / ".claude" / "projects",
        "p/s.jsonl",
        [assistant_line("msg_1", CWD, T0 + timedelta(seconds=1))],
    )

    reader = ClaudeUsageReader.from_environ({"HOME": str(tmp_path)})

    assert [u.message_id for u in reader.usage_since(T0)] == ["msg_1"]


def test_from_environ_without_home_raises() -> None:
    with pytest.raises(UsageFormatError, match="HOME is not set"):
        ClaudeUsageReader.from_environ({})


def test_usage_limit_hit_detected_from_typed_record(tmp_path: Path) -> None:
    at = T0 + timedelta(hours=1)
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [
            api_error_line("rate_limit", CWD, at),
            api_error_line("authentication_failed", CWD, at + timedelta(minutes=1)),
            assistant_line("msg_1", CWD, at + timedelta(minutes=2)),
        ],
    )
    reader = ClaudeUsageReader(tmp_path)

    assert reader.limit_hits_for(CWD, T0) == [UsageLimitHit(at=at)]
    assert reader.limit_hits_for(OTHER_CWD, T0) == []
    assert reader.limit_hits_for(CWD, at + timedelta(seconds=1)) == []
    assert [u.message_id for u in reader.usage_for(CWD, T0)] == ["msg_1"]


def test_usage_limit_hits_are_sorted_by_time(tmp_path: Path) -> None:
    first = T0 + timedelta(minutes=5)
    second = T0 + timedelta(minutes=9)
    write_transcript(tmp_path, "p/a.jsonl", [api_error_line("rate_limit", CWD, second)])
    write_transcript(tmp_path, "p/b.jsonl", [api_error_line("rate_limit", CWD, first)])

    hits = ClaudeUsageReader(tmp_path).limit_hits_for(CWD, T0)

    assert [hit.at for hit in hits] == [first, second]


def test_usage_limit_record_without_timestamp_is_skipped_and_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    at = T0 + timedelta(minutes=1)
    write_transcript(
        tmp_path,
        "p/s.jsonl",
        [api_error_line("rate_limit", CWD, None), api_error_line("rate_limit", CWD, at)],
    )

    with caplog.at_level(logging.WARNING):
        hits = ClaudeUsageReader(tmp_path).limit_hits_for(CWD, T0)

    assert hits == [UsageLimitHit(at=at)]
    skipped = [r for r in caplog.records if r.getMessage() == "transcript limit line skipped"]
    assert [(r.__dict__["transcript"], r.__dict__["line_number"]) for r in skipped] == [
        ("s.jsonl", 1)
    ]
    assert skipped[0].__dict__["reason"] == "limit record without timestamp"


def test_usage_limit_scan_skips_and_counts_non_json_lines(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    at = T0 + timedelta(minutes=1)
    write_transcript(
        tmp_path, "p/s.jsonl", ["{not json", api_error_line("rate_limit", CWD, at), "[1, 2"]
    )

    with caplog.at_level(logging.WARNING):
        hits = ClaudeUsageReader(tmp_path).limit_hits_for(CWD, T0)

    assert hits == [UsageLimitHit(at=at)]
    skipped = [r for r in caplog.records if r.getMessage() == "transcript lines skipped"]
    assert [r.__dict__["count"] for r in skipped] == [2]


def test_api_error_record_without_the_flag_is_not_a_limit_hit(tmp_path: Path) -> None:
    line = json.loads(api_error_line("rate_limit", CWD, T0 + timedelta(minutes=1)))
    line["isApiErrorMessage"] = False
    write_transcript(tmp_path, "p/s.jsonl", [json.dumps(line)])

    assert ClaudeUsageReader(tmp_path).limit_hits_for(CWD, T0) == []
