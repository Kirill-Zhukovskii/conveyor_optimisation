"""Convenient project launcher when using requirements.txt."""

import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from conveyor_opt.app import main


if __name__ == "__main__":
    raise SystemExit(main())
