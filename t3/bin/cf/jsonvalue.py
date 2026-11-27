import json

type Json = bool | int | float | str | list[Json] | dict[str, Json] | None


class ShapeError(ValueError):
    pass


def parse_json(text: str) -> Json:
    try:
        value: Json = json.loads(text)
    except json.JSONDecodeError as error:
        raise ShapeError(f"not JSON: {error.msg}") from error
    return value


def as_object(value: Json, what: str) -> dict[str, Json]:
    if not isinstance(value, dict):
        raise ShapeError(f"{what} is not an object")
    return value


def as_list(value: Json, what: str) -> list[Json]:
    if not isinstance(value, list):
        raise ShapeError(f"{what} is not a list")
    return value


def required_str(obj: dict[str, Json], key: str) -> str:
    value = obj.get(key)
    if not isinstance(value, str):
        raise ShapeError(f"field {key} is not a string")
    return value


def optional_str(obj: dict[str, Json], key: str) -> str | None:
    value = obj.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ShapeError(f"field {key} is not a string")
    return value


def optional_int(obj: dict[str, Json], key: str) -> int | None:
    value = obj.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ShapeError(f"field {key} is not an integer")
    return value


def required_float(obj: dict[str, Json], key: str) -> float:
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ShapeError(f"field {key} is not a number")
    return float(value)
