from cf.errors import first_line
from cf.model import SpendReport
from cf.spending import format_spend_lines


def test_spend_lists_today_then_each_task_in_the_order_asked() -> None:
    report = SpendReport("Asia/Singapore", 83.744, {"T-1": 4.0, "T-2": 0.405}, ())
    assert format_spend_lines(report, ["T-2", "T-1"]) == [
        "today (Asia/Singapore): $83.74",
        "  T-2  $0.41",
        "  T-1  $4.00",
    ]


def test_spend_names_unpriced_models() -> None:
    report = SpendReport("UTC", 1.0, {}, ("a", "b"))
    assert format_spend_lines(report, []) == [
        "today (UTC): $1.00",
        "unpriced models counted at the dearest known price: a, b",
    ]


def test_an_error_detail_is_the_first_non_empty_line_only() -> None:
    assert first_line("  boom\nsecret=abc\n") == "boom"
    assert first_line("\n  \n") == ""
    assert first_line("") == ""
