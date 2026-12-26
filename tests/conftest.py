"""The flash command's printer.py is loaded before the driver's tests bring in Kalico's import hook,
which would take `import printer` for klippy's own."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "oc-ace-firmware")]

import printer  # noqa: E402, F401
