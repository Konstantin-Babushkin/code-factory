import pytest
from cf.jsonvalue import (
    Json,
    ShapeError,
    as_list,
    as_object,
    optional_int,
    optional_str,
    parse_json,
    required_float,
    required_str,
)


def test_parse_json_returns_the_value_and_rejects_text_that_is_not_json() -> None:
    assert parse_json('{"a": [1, null]}') == {"a": [1, None]}
    with pytest.raises(ShapeError, match="not JSON"):
        parse_json("{oops")


def test_as_object_and_as_list_name_what_has_the_wrong_shape() -> None:
    assert as_object({"a": 1}, "x") == {"a": 1}
    assert as_list([1], "x") == [1]
    with pytest.raises(ShapeError, match="x is not an object"):
        as_object([], "x")
    with pytest.raises(ShapeError, match="y is not a list"):
        as_list({}, "y")


@pytest.mark.parametrize("value", [None, 1, True, [], {}])
def test_required_str_rejects_anything_but_a_string(value: Json) -> None:
    with pytest.raises(ShapeError, match="field k"):
        required_str({"k": value}, "k")


def test_required_str_rejects_a_missing_field_and_returns_a_string() -> None:
    with pytest.raises(ShapeError):
        required_str({}, "k")
    assert required_str({"k": "v"}, "k") == "v"


def test_optional_str_is_none_when_missing_or_null_and_rejects_other_types() -> None:
    assert optional_str({}, "k") is None
    assert optional_str({"k": None}, "k") is None
    assert optional_str({"k": "v"}, "k") == "v"
    with pytest.raises(ShapeError, match="field k"):
        optional_str({"k": 1}, "k")


def test_optional_int_accepts_integers_only() -> None:
    assert optional_int({}, "k") is None
    assert optional_int({"k": None}, "k") is None
    assert optional_int({"k": 4}, "k") == 4
    for bad in (True, 1.5, "4"):
        with pytest.raises(ShapeError, match="field k"):
            optional_int({"k": bad}, "k")


def test_required_float_accepts_numbers_only() -> None:
    assert required_float({"k": 2}, "k") == 2.0
    assert required_float({"k": 2.5}, "k") == 2.5
    for bad in (None, True, "2"):
        with pytest.raises(ShapeError, match="field k"):
            required_float({"k": bad}, "k")
    with pytest.raises(ShapeError):
        required_float({}, "k")
