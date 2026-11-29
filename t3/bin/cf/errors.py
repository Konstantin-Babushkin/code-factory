MISSING_BINARY_EXIT_CODE = 127
TIMEOUT_EXIT_CODE = 124


class ToolError(Exception):
    def __init__(
        self, command: str, exit_code: int, detail: str, *, is_missing_binary: bool = False
    ) -> None:
        super().__init__(f"{command} failed: {detail}")
        self.command = command
        self.exit_code = exit_code
        self.detail = detail
        self.is_missing_binary = is_missing_binary


class T3Error(ToolError):
    pass


class GitError(ToolError):
    pass


class SpendError(ToolError):
    pass


class CliError(Exception):
    pass


class UsageError(CliError):
    pass


def first_line(text: str) -> str:
    stripped = text.strip()
    return stripped.splitlines()[0] if stripped else ""


def timed_out_detail(timeout_seconds: float) -> str:
    return f"timed out after {timeout_seconds:g}s"
