"""Basketball channel launcher for the shared sports editor."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path


def main() -> None:
    engine = Path(__file__).resolve().with_name("sports_highlights.py")
    sys.argv = [
        str(engine),
        "--sport",
        "basketball",
        "--channel-name",
        "The Hardwood Lab",
        "--output-root",
        str(engine.parent / "output"),
        *sys.argv[1:],
    ]
    runpy.run_path(str(engine), run_name="__main__")


if __name__ == "__main__":
    main()
