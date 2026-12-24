"""Entry point: `python -m m9flasher` opens the window; any argument uses the CLI."""

import sys

from m9flasher.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
