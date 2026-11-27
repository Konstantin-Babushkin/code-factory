import sys
from pathlib import Path

CF_ARGV = (sys.executable, "-m", "cf")
CF_PYTHONPATH = str(Path(__file__).parents[1] / "t3" / "bin")
