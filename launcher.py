"""Start point for the Windows .exe built by build-exe.bat."""

import sys

from m9flasher.cli import main

sys.exit(main(sys.argv[1:]))
