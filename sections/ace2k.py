"""Klipper loads [ace2k] here. The module is klipper/ace2k.py."""

from .ace2k_driver import ace2k
from .ace2k_driver.ace2k import load_config_prefix  # noqa: F401

BOTH = """Two ACE configs are on: ace/ace2k.cfg, and OpenCreator's own for the original firmware.
Switch the one off that doesn't fit your ACE. With ace2k on it, put a # before
[include ace/ace-2-pro.cfg] in printer.cfg. With the original firmware, delete
ace/ace2k-on.cfg"""
OFF = """Klipper runs without the ACE, because an update replaced printer.cfg. Switch the printer
off and on: RESTART isn't enough. Don't print before that. If it doesn't help, type
oc-ace-firmware ace2k over SSH. AFC has forgotten the ACE's spools: check every head before
you load"""


def load_config(config):
    if config.has_section("mcu ace2k") or config.get_prefix_sections("AFC_ACE2K "):
        if config.get_prefix_sections("AFC_ACE2 "):
            raise config.error(BOTH)
        return ace2k.load_config(config)
    # Only the calibration that SAVE_CONFIG put into printer.cfg is there, not ace/ace2k.cfg
    config.get_printer().lookup_object("configfile").runtime_warning(OFF)
    return object()
