"""Allow running zpm via `python3 -m zpm`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
