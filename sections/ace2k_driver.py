"""Makes the plugin's folder klipper/ the package `ace2k_driver`, for the config sections here.

OpenCreator links single files into klippy/plugins. This one leads Python back to the plugin, so
the modules in klipper/ stay together and find each other, just as in ace2k's own release.
"""

from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[1] / "klipper")]
