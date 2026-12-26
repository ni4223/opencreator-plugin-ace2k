"""What the plugin manager can't do by itself: setup.py install | update | uninstall.

It puts ace2k's config next to the stock one, but doesn't switch it on: the flash command does
that, together with the firmware. Every check comes before the first change.
"""

import filecmp
import os
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "oc-ace-firmware"))

import background  # noqa: E402
import release  # noqa: E402
from config import NEW_SECTION, Config, ConfigError  # noqa: E402
from settings import ACE2K, ORIGINAL, Settings  # noqa: E402

ROOT = Path(os.environ.get("ACE2K_TEST_ROOT", "/"))
COMMAND = PLUGIN / "oc-ace-firmware/oc-ace-firmware"
SHORT_COMMAND = ROOT / "opt/bin/oc-ace-firmware"
OLD_INSTALL = ROOT / "usr/data/creator5-ace2k-backup/installed.json"
FLASH_LIMIT_S = 600
# What ace2k's config relies on in OpenCreator: kalico#32 and opencreator-fs#65
NEEDED = {
    "mcu.py": "ignore_reflash_warning",
    "ace/ace-macros.cfg": "_AFC_TOOL_LOAD LANE={params.LANE}",
    "printer.afc-standalone.cfg": "[gcode_macro _DOCK_AFTER_UNLOAD]",
}


class Stop(Exception):
    """It can't go on."""


class Setup:
    def __init__(self):
        self.s = Settings(
            data=Path(os.environ["OC_PLUGIN_DATA"]),
            config=Path(os.environ["OC_CONFIG_DIR"]),
            klippy=Path(os.environ["OC_KLIPPER_DIR"]) / "klippy",
            work=ROOT / "usr/data/ace2k-flash",
        )
        self.config = Config(self.s)
        self.shipped_cfg = PLUGIN / "config/ace2k.cfg"
        self.cfg = self.s.config / self.s.new_include
        self.switch = self.s.config / self.s.new_switch

    def install(self):
        self.check_opencreator()
        self.check_old_install()
        self.config.check_switches()
        self.update()
        if self.uses_ace2k():
            print("Klipper's config is already the one for ace2k. It's used after the restart.")
            for macro in self.config.overridden():
                print(f"NOTE: {macro} no longer counts. Copy it to the end of {self.cfg}")
        else:
            print("Next: flash the ACE, as in the README. Try it: oc-ace-firmware ace2k --dry-run")

    def update(self):
        self.wait_for_flash()  # it uses the files that are fetched here
        if not self.cfg.is_file() or not self.cfg.read_bytes().strip():
            release.write(self.cfg, self.shipped_cfg.read_bytes())
        elif not self.config.complete():
            print(
                f"WARNING: {self.cfg} isn't complete. Delete it, then type: oc-plugin remove ace2k"
            )
            print("Then install the plugin again.")
        self.config.migrate()
        if SHORT_COMMAND.parent.is_dir() and not os.path.lexists(SHORT_COMMAND):
            SHORT_COMMAND.symlink_to(COMMAND)
        try:
            release.fetch(self.s, ACE2K)
        except release.ReleaseError as e:
            print(f"{e}\nThe flash needs it, and tries again. All else is in place.")

    def uninstall(self):
        self.wait_for_flash()
        if self.active() == ORIGINAL:  # switched on by the user, while the plugin was disabled
            self.switch.unlink(missing_ok=True)
        elif self.uses_ace2k():
            self.switch_off()
        for file, section, saved in self.config.sections(NEW_SECTION):
            if not saved:
                print(f"WARNING: Klipper won't start until you take [{section}] out of {file}")
        if self.is_our_command():
            SHORT_COMMAND.unlink()
        if self.cfg.is_file() and filecmp.cmp(self.cfg, self.shipped_cfg, shallow=False):
            self.cfg.unlink()

    # --- before the install ------------------------------------------------------------------
    def check_opencreator(self):
        for name, text in NEEDED.items():
            file = (self.s.klippy if name == "mcu.py" else self.s.config) / name
            if not file.is_file() or text not in file.read_text():
                raise Stop(
                    f"This printer's OpenCreator is too old, or you changed this file: {file}\n"
                    "Update OpenCreator first. See 'OpenCreator is too old' in the README."
                )

    def check_old_install(self):
        """Klipper refuses a module that is in extras too. We can't know whose those are."""
        ours = {*(PLUGIN / "klipper").glob("[!_.]*"), *(PLUGIN / "sections").glob("*.py")}
        names = {*(file.name for file in ours), *self.s.new_modules}
        found = [self.s.klippy / "extras" / name for name in sorted(names)]
        found = [file for file in found if file.is_file() or (file / "__init__.py").is_file()]
        links = [self.s.klippy / "plugins" / name for name in self.s.new_modules]
        found += [f for f in links if os.path.lexists(f) and PLUGIN not in f.resolve().parents]
        if os.path.lexists(SHORT_COMMAND) and not self.is_our_command():
            found.append(SHORT_COMMAND)
        if not found:
            return
        if OLD_INSTALL.is_file():
            raise Stop(
                "The old setup.sh of this project is still installed. Take it off first:\n"
                "  oc-ace-firmware original\n"
                "  sh /usr/data/creator5-ace2k/setup.sh uninstall\n"
                "Then install the plugin again."
            )
        raise Stop(
            "These files are in the way. They may be from an older install by hand:\n"
            + "\n".join(f"  {file}" for file in found)
            + "\nIf you put them there, delete them, and install again before\n"
            "you restart Klipper. "
            "See 'Files of an older install' in the README."
        )

    # --- before the plugin's files go away ---------------------------------------------------
    def wait_for_flash(self):
        """The manager deletes us whatever we say, and a flash needs our files to its end."""
        end = time.monotonic() + FLASH_LIMIT_S
        while background.running_log(self.s.work / "logs") and time.monotonic() < end:
            time.sleep(1)

    def switch_off(self):
        """Klipper wouldn't start with ace2k's config and without our modules."""
        try:
            print(f"Backup of Klipper's config: {self.config.back_up()}")
        except (OSError, ConfigError) as e:
            print(f"I couldn't back up Klipper's config: {e}")
        self.config.use(None)
        if self.uses_ace2k():
            raise Stop(
                f"Klipper won't start: its config still includes {self.s.new_include}.\n"
                "Take that line out. It isn't in printer.cfg, but in a file of your own."
            )
        print(
            "The ACE is switched off in Klipper's config. The printer works without it.\n"
            "The ACE itself still has ace2k, and OpenCreator's own driver can't use that.\n"
            "To go on with ace2k: install this plugin again, then type oc-ace-firmware ace2k\n"
            "To go back: install this plugin again, type oc-ace-firmware original, then remove it."
        )

    # --- looking -----------------------------------------------------------------------------
    def uses_ace2k(self):
        """Also while the plugin is disabled, and Klipper doesn't read the switch."""
        return self.switch.exists() or self.active() in (ACE2K, "both")

    def active(self):
        try:
            return self.config.active()
        except ConfigError:
            return "both"

    @staticmethod
    def is_our_command():
        return SHORT_COMMAND.is_symlink() and os.readlink(SHORT_COMMAND) == str(COMMAND)


if __name__ == "__main__":
    try:
        getattr(Setup(), sys.argv[1])()
    except (Stop, ConfigError, OSError) as e:
        sys.exit(f"STOPPED. {e}")
