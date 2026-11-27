import re

REPO_NAME = re.compile(r"[A-Za-z0-9._-]+")


def is_valid_repo_name(name: str) -> bool:
    return REPO_NAME.fullmatch(name) is not None


def repo_name_from_url(url: str) -> str:
    return re.split(r"[/:]", url.rstrip("/").removesuffix(".git"))[-1]
