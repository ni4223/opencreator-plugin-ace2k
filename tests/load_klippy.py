"""Kalico's own loader on a printer's files: load_klippy.py KLIPPER_FOLDER PRINTER_CFG

It prints what it found as JSON. A program of its own, because a module can be loaded only once.
"""

import json
import os
import sys
from unittest import mock

sys.path.insert(0, sys.argv[1])
if sys.platform != "linux":  # Kalico's C code doesn't build there
    sys.modules["klippy.chelper"] = mock.MagicMock()

import klippy.compat  # noqa: E402

klippy.compat.install()

import klippy.printer  # noqa: E402
from klippy import configfile, reactor  # noqa: E402

args = {"config_file": sys.argv[2], "gcode_fd": os.open(os.devnull, os.O_RDWR), "apiserver": None}
printer = klippy.printer.Printer(reactor.SelectReactor(), None, args)
pconfig = printer.objects["configfile"] = configfile.PrinterConfig(printer)
config = pconfig.read_main_config()
printer._load_modules(config)

sections = [section.get_name() for section in config.get_prefix_sections("")]
ace = [name for name in sections if "ace2k" in name.lower()]
stock = [name for name in sections if name.startswith("AFC_ACE2 ")]
found = {"on": [], "error": None}
try:
    if "mcu ace2k" in ace or "AFC_ACE2K ACE_1" in ace:
        found["on"] = ace
        for section in ace:
            name = section.split()[0]
            if name != "mcu" and name not in printer.printer_modules:
                raise printer.config_error(f"Section '{section}' is not a valid config section")
        if stock or "mcu ace2k" not in ace:
            printer.load_object(config, "ace2k")
    elif ace:  # what SAVE_CONFIG has put there
        for section in ace:
            printer.load_object(config, section, None)
        found["scale"] = config.getsection("ace2k").get("lane1_encoder_scale")
        found["warning"] = "".join(warning["message"] for warning in pconfig.status_warnings)
    if sections == ace:  # a config with nothing else: Klipper's last check fits too
        pconfig.check_unused_options(config, True)
except printer.config_error as e:
    found["error"] = str(e)
found["on"] += stock

if "mcu ace2k" in ace and not found["error"]:
    for section in [*ace, "ace2k_env", "ace2k_tag anycubic"]:  # as Printer.load_object does
        if not section.startswith("mcu "):
            init = printer.printer_modules[section.split()[0]].get_init_function(section)
            assert callable(init), section

    loaded = sys.modules
    driver = loaded["klippy.plugins.ace2k_driver.AFC_ACE2K"]
    found["one AFC"] = (
        driver.State is loaded["klippy.extras.AFC"].State
        and driver.AFCLaneState is loaded["klippy.extras.AFC_lane"].AFCLaneState
        and issubclass(driver.afcACE2K, loaded["klippy.extras.AFC_unit"].afcUnit)
    )
    modules = {id(module): module for module in loaded.values()}.values()
    files = [str(getattr(module, "__file__", "")) for module in modules]
    ours = [os.path.realpath(file) for file in files if "/klipper/" in file and "ace2k" in file]
    found["modules"], found["twice"] = len(ours), len(ours) - len(set(ours))
    scale = config.getsection("ace2k").get("lane1_encoder_scale", None)
    found["scale"] = scale
print(json.dumps(found))
