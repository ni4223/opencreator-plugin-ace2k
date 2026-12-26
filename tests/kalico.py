"""Where the tests find Kalico and the plugin manager, and a klippy folder to put plugins into.

KALICO is a checkout of https://github.com/FlashForge-C5-Modding-Group/kalico, branch something.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "opencreator-plugin.json").read_text())


def checkout(variable):
    """The folder that this environment variable names."""
    if not os.environ.get(variable):
        sys.exit(f"Set {variable} to a checkout of it. The README says how.")
    return Path(os.environ[variable]).resolve()


def make_klippy(folder):
    """Kalico's klippy below folder. Everything is a link, but plugins/ is empty and our own."""
    klippy = Path(folder) / "klippy"
    (klippy / "plugins").mkdir(parents=True)
    source = checkout("KALICO") / "klippy"
    for file in source.iterdir():
        if file.name != "plugins":
            (klippy / file.name).symlink_to(file)
    (klippy / "plugins/__init__.py").symlink_to(source / "plugins/__init__.py")
    return klippy


def link_modules(klippy):
    """The links the plugin manager makes."""
    for name in MANIFEST["klippy_extras"]:
        (klippy / "plugins" / Path(name).name).symlink_to(ROOT / name)
