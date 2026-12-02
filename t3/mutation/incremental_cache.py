import os
import shutil
import sys
from pathlib import Path


def seed(cache: Path, local: Path) -> str:
    if local.exists():
        return f"stryker cache: keeping existing {local}"
    if not cache.is_file():
        return f"stryker cache: none at {cache}, the first run is a full pass"
    local.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cache, local)
    return f"stryker cache: seeded {local} from {cache}"


def publish(cache: Path, local: Path) -> str:
    if not local.is_file() or local.stat().st_size == 0:
        return f"stryker cache: nothing to publish, {local} is missing or empty"
    cache.parent.mkdir(parents=True, exist_ok=True)
    staging = cache.with_name(f"{cache.name}.{os.getpid()}.tmp")
    try:
        shutil.copyfile(local, staging)
        staging.replace(cache)
    finally:
        staging.unlink(missing_ok=True)
    return f"stryker cache: published {local} to {cache}"


def main(argv: list[str]) -> int:
    match argv:
        case ["seed", cache, local]:
            print(seed(Path(cache), Path(local)))
        case ["publish", cache, local]:
            print(publish(Path(cache), Path(local)))
        case _:
            print("usage: incremental_cache.py seed|publish CACHE_FILE LOCAL_FILE", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
