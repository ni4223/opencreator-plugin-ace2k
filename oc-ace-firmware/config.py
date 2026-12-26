"""Klipper's config for each firmware: which one is on, switching it, and the backups.

The one place that knows how the ACE is switched on:
- the original firmware by a line in printer.cfg, `[include ace/ace-2-pro.cfg]`, or by a file of
  the user's own in custom/klipper/ that has this line. That file goes off and on as a whole,
  because the rest of it belongs to the same driver;
- ace2k by the file ace/ace2k-on.cfg, which the plugin's config/switch.cfg includes. So it is only
  on while the plugin is, and an update of printer.cfg can't lose it. An older install used a line
  in printer.cfg, `[include ace/ace2k.cfg]`: that counts too, and migrate() replaces it.

use(None) switches both off: Klipper then runs without an ACE, whatever is on it. Every change
goes through that state, so a cut in the middle can't leave both on.
"""

import filecmp
import glob
import os
import re
import shutil
import time
from pathlib import Path

from settings import ACE2K, ORIGINAL

SAVED = "#*# "  # printer.cfg ends with a block Klipper writes, each line marked like this
SAVED_START = "#*# <"
SAVED_HEADING = (  # as Klipper's configfile.py looks for it
    "#*# <---------------------- SAVE_CONFIG ---------------------->\n"
    "#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n"
    "#*#\n"
)
INCLUDE = re.compile(r"^\[include ([^\]#\n]+)\]", re.M)
OFF = ".off-for-ace2k"
AFC_STATE = "AFC/AFC.var.unit"
BACKED_UP = ("custom", "ace", "AFC")

# Sections of ace2k and its driver, which SAVE_CONFIG may have put into printer.cfg
NEW_SECTION = re.compile(r"(mcu )?ace2k(_\w+)?\b|AFC_ACE2K\b", re.I)
# Sections that only work next to an ACE config, so they may not be anywhere else
ACE_SECTION = re.compile(
    NEW_SECTION.pattern + r"|AFC_ACE2(_| |$)|AFC_hub ACE_|AFC_lane lane\d|temperature_sensor ACE_",
    re.I,
)
# What ace2k's config can't work without. The hubs are at its end, so a cut file lacks them
NEEDED = ("[mcu ace2k]", "[ace2k]", "[AFC_ACE2K ", "[AFC_lane ", "[AFC_hub ")
REINSTALL = "Type: oc-plugin remove ace2k\nThen install the plugin again, as in the README."


class ConfigError(Exception):
    """The config isn't in a shape this command can switch."""


class Config:
    def __init__(self, settings):
        self.s = settings
        self.root = settings.config
        self.main = self.root / "printer.cfg"
        self.own_folder = self.root / "custom/klipper"
        self.backups = settings.work / "backups"

    # --- looking -----------------------------------------------------------------------------
    def _files(self):
        """Every file Klipper reads, except the two ACE configs, each with the files it includes."""
        found, waiting = {}, [self.main]
        ace_configs = [self.root / self.s.old_include, self.root / self.s.new_include]
        for file in waiting:  # grows while it runs
            if file in found or file in ace_configs:
                continue
            found[file] = [
                Path(os.path.abspath(path))
                for name in INCLUDE.findall(_read(file))
                for path in glob.glob(
                    f"{glob.escape(str(file.parent))}/{name.strip()}", recursive=True
                )
                or [file.parent / name.strip()]  # Klipper wants it, but it isn't there
            ]
            waiting += [path for path in found[file] if path.is_file() or path.is_symlink()]
        return found

    def _switches(self, name):
        """The files that switch on the ACE config called name."""
        return [file for file, included in self._files().items() if self.root / name in included]

    def active(self):
        """The firmware the config is made for, or None when the ACE is off in it."""
        new, old = self._switches(self.s.new_include), self._switches(self.s.old_include)
        if new and old:
            raise ConfigError("Both ACE configs are switched on in Klipper's config.")
        return ACE2K if new else ORIGINAL if old else None

    def check(self, target):
        """Raise ConfigError when a switch to target wouldn't work."""
        self.active()
        if target == ACE2K:
            enable = f"Type: oc-plugin enable ace2k\nIf that doesn't help: {REINSTALL}"
            needed = {self.root / self.s.new_include: REINSTALL}
            needed[self.root / self.s.plugin_include] = enable
            needed |= {self.s.klippy / "plugins" / name: enable for name in self.s.new_modules}
        else:
            needed = {self.root / self.s.old_include: "Update OpenCreator first."}
        for file, advice in needed.items():
            if not file.is_file():
                raise ConfigError(f"A file is missing: {file}\n{advice}")
        if target == ACE2K and not self.complete():
            file = self.root / self.s.new_include
            raise ConfigError(f"This file isn't complete: {file}\nDelete it. {REINSTALL}")
        own = self.check_switches()
        for file, section, saved in self.sections(ACE_SECTION, but=own):
            if saved and NEW_SECTION.match(section):
                continue  # use() takes these out itself
            if NEW_SECTION.match(section):
                home = self.root / self.s.new_include
            else:
                home = own[0] if own else self.root / self.s.old_include
            raise ConfigError(
                f"[{section}] in {file} belongs to the ACE, so it would stop Klipper "
                f"when the ACE's config changes.\nMove it into {home}."
            )

    def check_switches(self):
        """The user's own files that switch the ACE on. ConfigError: one that can't be switched."""
        own = []
        for name in (self.s.old_include, self.s.new_include):
            for file in self._switches(name):
                if name == self.s.old_include and file.parent == self.own_folder:
                    own.append(file)
                elif file == self.root / self.s.new_switch:
                    continue
                elif file != self.main or not _include(name, on=True).search(_read(file)):
                    old = f"Put this one into printer.cfg: [include {name}]"
                    new = "Restart Klipper, then try again."
                    raise ConfigError(
                        f"{file} switches the ACE on in a way I can't switch off.\n"
                        f"It includes {name}. Take that line out. "
                        f"{old if name == self.s.old_include else new}"
                    )
        return own

    def complete(self):
        """Whether ace2k's config is there, and not empty or cut short."""
        file = self.root / self.s.new_include
        text = _read(file) if file.is_file() else ""
        return all(f"\n{section}" in f"\n{text}" for section in NEEDED)

    def sections(self, pattern, but=()):
        """(file, section, whether SAVE_CONFIG put it there) for each section outside the ACE's."""
        for file in sorted(self._files().keys() - but):
            for line in _read(file).splitlines():
                section = re.match(r"(#\*# )?\[([^\]]+)\]", line)
                if section and pattern.match(section[2]):
                    yield file, section[2], bool(section[1])

    def overridden(self):
        """The user's own versions of the ACE's macros: Klipper reads the ACE's after them."""
        names = []
        for file in (self.root / self.s.new_include, self.root / self.s.macros):
            names += re.findall(r"^\[gcode_macro (\w+)\]", _read(file), re.M)
        macros = re.compile(rf"gcode_macro ({'|'.join(names)})$", re.I)
        extended = self.root / self.s.extended_macros
        return [f"[{name}] in {file}" for file, name, _ in self.sections(macros, but={extended})]

    def port(self):
        """The port that ace2k's config names."""
        text = _read(self.root / self.s.new_include)
        found = re.search(r"^\[mcu ace2k\][^\[]*?^serial\s*[:=]\s*(\S+)", text, re.M | re.S)
        return found and found[1]

    # --- the backup --------------------------------------------------------------------------
    def back_up(self):
        """Copy the config to a new folder and return it.

        Its name has a number, because the printer's clock can go back. And it has the firmware
        whose saved data is in it: with a saved [ace2k] that is ace2k, also when an update of
        OpenCreator took its include line out.
        """
        last = max((int(b.name.split("-")[0]) for b in self.backups.glob("*-from-*")), default=0)
        saved = split_saved(_read(self.main))[1]
        firmware = self.active() or (ACE2K if saved else "none")
        name = f"{last + 1:04}-{time.strftime('%Y%m%d-%H%M%S')}-from-{firmware}"
        part = self.backups / (name + ".part")  # a copy that was cut short never counts
        part.mkdir(parents=True)
        for file in self.root.glob("*.cfg"):
            shutil.copy2(file, part)
        for folder in BACKED_UP:
            if (self.root / folder).is_dir():
                shutil.copytree(self.root / folder, part / folder)
        for copy in part.rglob("*"):
            source = self.root / copy.relative_to(part)
            if copy.is_file() and not filecmp.cmp(copy, source, shallow=False):
                raise ConfigError(f"The backup of {source} isn't the same as the file.")
        os.sync()
        return part.rename(self.backups / name)

    def _last(self, firmware):
        """The newest backup made while the config was for firmware, or None."""
        return max(self.backups.glob(f"*-from-{firmware}"), default=None)

    # --- the switch --------------------------------------------------------------------------
    def use(self, firmware):
        """Switch the config to firmware. None: no ACE. Only after check() and back_up().

        What the last user of that config saved comes back with it: AFC's lanes, and for ace2k
        the calibration in the SAVE_CONFIG block.
        """
        text = _read(self.main)
        text = _switch_off(text, self.s.old_include)
        text = _switch_off(text, self.s.new_include)
        text, _ = split_saved(text)
        _write(self.main, text)
        for file in self._switches(self.s.old_include):
            file.rename(file.with_name(file.name + OFF))
        (self.root / self.s.new_switch).unlink(missing_ok=True)
        os.sync()
        if firmware is None:
            return

        last = self._last(firmware)
        if last and (last / AFC_STATE).is_file():
            _write(self.root / AFC_STATE, _read(last / AFC_STATE))
        if firmware == ACE2K:
            if last:
                _write(self.main, add_saved(text, split_saved(_read(last / "printer.cfg"))[1]))
            self._switch_on_ace2k()
        elif own := list(self.own_folder.glob("*" + OFF)):
            for file in own:
                file.rename(file.with_name(file.name.removesuffix(OFF)))
        else:
            _write(self.main, _switch_on(text, self.s.old_include))
        os.sync()

    def migrate(self):
        """Replace the line of an older install in printer.cfg. The ACE stays on."""
        text = _read(self.main)
        if (off := _switch_off(text, self.s.new_include)) != text:
            self._switch_on_ace2k()
            _write(self.main, off)

    def _switch_on_ace2k(self):
        name = Path(self.s.new_include).name  # in the same folder
        _write(
            self.root / self.s.new_switch, f"# oc-ace-firmware made this file\n[include {name}]\n"
        )


# --- printer.cfg as text ---------------------------------------------------------------------
def _include(name, on):
    """Matches the include line of name. on: only a line that isn't commented out."""
    mark = "" if on else r"(?:#[ \t]*)?"
    return re.compile(rf"^{mark}(\[include (?:\.{{1,2}}/)*{re.escape(name)}\].*)$", re.M)


def _switch_off(text, name):
    return _include(name, on=True).sub(r"#\1", text)


def _switch_on(text, name):
    """Uncomment the include line of name, or add it at the end."""
    line = _include(name, on=False)
    if line.search(text):
        return line.sub(r"\1", text, count=1)
    new = f"[include {name}]\n"
    head, start, saved = text.partition(SAVED_START)
    return f"{head.rstrip()}\n\n{new}\n{start}{saved}"


def split_saved(text):
    """Return text without the saved sections of ace2k, and those sections."""
    head, start, block = text.partition(SAVED_START)
    # Each section runs to the next one. The first piece is Klipper's own heading
    heading, *sections = re.split(r"^(?=#\*# \[)", block, flags=re.M)
    ours = [s for s in sections if NEW_SECTION.match(s[len(SAVED) + 1 :])]
    if not ours:
        return text, ""
    rest = "".join(s for s in sections if s not in ours)
    return head + start + heading + _trim(rest), _trim("".join(ours))


def add_saved(text, sections):
    """Put sections back at the end of the saved block."""
    if not sections:
        return text
    if SAVED_START not in text:
        text = text.rstrip() + "\n\n" + SAVED_HEADING
    text = text.rstrip("\n") + "\n"
    return text + ("" if text.endswith("#*#\n") else "#*#\n") + sections


def _trim(sections):
    """Sections without the empty line that parted them from the next one."""
    return sections.removesuffix("#*#\n")


def _read(file):
    return file.read_bytes().decode("utf-8", "surrogateescape")


def _write(file, text):
    """Replace the file in one step, so a power cut leaves the old or the new one."""
    new = file.with_name(file.name + ".new")
    new.write_bytes(text.encode("utf-8", "surrogateescape"))
    if file.exists():
        shutil.copymode(file, new)
    with new.open() as f:
        os.fsync(f.fileno())
    new.replace(file)
