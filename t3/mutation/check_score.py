import json
import sys
from pathlib import Path


def killed_percent(stats_path: Path) -> float:
    stats = json.loads(stats_path.read_text(encoding="utf-8"))
    total = stats["total"] - stats["skipped"]
    return 100.0 if total == 0 else 100.0 * stats["killed"] / total


def main(stats_path: Path, threshold: float) -> int:
    score = killed_percent(stats_path)
    print(f"mutmut: {score:.1f}% of mutants killed (threshold {threshold:.0f}%)")
    return 0 if score >= threshold else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), float(sys.argv[2])))
