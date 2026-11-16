import json
import sys
from pathlib import Path

KEPT_TYPES = frozenset({"assistant", "user", "cost-state"})
DROPPED_KEYS = ("toolUseResult", "wireToolInputs")
CWD = "/home/factory/.t3/worktrees/repo/cf-T-0001-x"


class _Placeholders:
    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._table: dict[str, str] = {}

    def replace(self, value: object) -> object:
        if not isinstance(value, str):
            return value
        return self._table.setdefault(value, f"{self._prefix}_{len(self._table) + 1:04d}")


class _Sanitizer:
    def __init__(self) -> None:
        self._messages = _Placeholders("msg")
        self._sessions = _Placeholders("session")
        self._requests = _Placeholders("req")
        self._request_refs = _Placeholders("reqref")
        self._prompts = _Placeholders("prompt")
        self._turns = _Placeholders("turn")
        self._uuids = _Placeholders("uuid")

    def line(self, raw: dict[str, object]) -> dict[str, object]:
        record = {key: value for key, value in raw.items() if key not in DROPPED_KEYS}
        if "cwd" in record:
            record["cwd"] = CWD
        for key, table in (
            ("sessionId", self._sessions),
            ("requestId", self._requests),
            ("requestRef", self._request_refs),
            ("promptId", self._prompts),
            ("turnAttributionKey", self._turns),
            ("uuid", self._uuids),
            ("parentUuid", self._uuids),
            ("sourceToolAssistantUUID", self._uuids),
        ):
            if key in record:
                record[key] = table.replace(record[key])
        message = record.get("message")
        if isinstance(message, dict):
            cleaned: dict[str, object] = {**message, "content": []}
            if "id" in cleaned:
                cleaned["id"] = self._messages.replace(cleaned["id"])
            record["message"] = cleaned
        return record


def sanitized_lines(text: str) -> list[str]:
    sanitizer = _Sanitizer()
    lines: list[str] = []
    for text_line in text.splitlines():
        if not text_line.strip():
            continue
        raw: object = json.loads(text_line)
        if not isinstance(raw, dict) or raw.get("type") not in KEPT_TYPES:
            continue
        record = sanitizer.line(raw)
        lines.append(json.dumps(record, separators=(",", ":"), ensure_ascii=False))
    return lines


def main() -> None:
    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    sys.stdout.write("".join(f"{line}\n" for line in sanitized_lines(text)))


if __name__ == "__main__":
    main()
