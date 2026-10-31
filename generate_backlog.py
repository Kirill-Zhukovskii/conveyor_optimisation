"""Generate backlog.csv separately from the Pygame application."""

import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from conveyor_opt.backlog_generator import main


if __name__ == "__main__":
    raise SystemExit(main())

