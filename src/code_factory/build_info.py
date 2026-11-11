import importlib.resources
import re

RUNNER_SHA_FILE = "runner_sha.txt"
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")


def parse_runner_sha(text: str) -> str | None:
    stripped = text.strip()
    return stripped if SHA_PATTERN.fullmatch(stripped) else None


# git archive expands the placeholder; a working-tree run keeps it and has no pinned sha
def installed_runner_sha() -> str | None:
    text = importlib.resources.files("code_factory").joinpath(RUNNER_SHA_FILE).read_text("utf-8")
    return parse_runner_sha(text)
