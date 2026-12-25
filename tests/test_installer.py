"""Runs the installer against a fake printer in a temporary folder: python3 tests/test_installer.py

tests/printer has OpenCreator's own version of the config file that gets changed, and of its ACE
macros.
"""

import contextlib
import hashlib
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import installer  # noqa: E402
from settings import ACE2K, ORIGINAL, RECOVERY, Firmware  # noqa: E402

CONFIG = "usr/data/opencreator/klipper/config"
KLIPPY = "usr/data/opencreator/klipper/klipper/klippy"
MACROS, FILAMENT = f"{CONFIG}/ace/ace-macros.cfg", f"{CONFIG}/printer.filament.cfg"


class InstallerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copytree(HERE / "printer", self.root / CONFIG)
        self.put(f"{CONFIG}/printer.cfg", "[include printer.filament.cfg]\n")
        self.put(f"{CONFIG}/printer.afc-standalone.cfg", "[gcode_macro _DOCK_AFTER_UNLOAD]\n")
        self.put(f"{CONFIG}/updates.conf", "# auto\nmode: off\n")
        self.put(f"{KLIPPY}/mcu.py", 'config.getboolean("ignore_reflash_warning", False)\n')
        for name in ("AFC", "AFC_lane", "AFC_respond", "AFC_unit"):  # what the driver needs of AFC
            self.put(f"{KLIPPY}/extras/{name}.py", "")
        self.put("opt/bin/oc-plugin", "")
        self.klipper, self.print, self.ace, self.printer_ace = "ready", "standby", None, None
        for name, value in (
            ("Setup._get", lambda setup, path, checksum: b"release file"),
            ("flasher.load", lambda pyz: None),
            ("flasher.in_use", lambda s, port: False),
            ("flasher.ask", lambda s, port: self.ace),
            ("Printer.ports", lambda printer: ["/dev/ttyACM9"] if self.ace else []),
        ):
            patcher = mock.patch(f"installer.{name}", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.before = self.files()

    # --- the fake printer --------------------------------------------------------------------
    def put(self, name, text):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(text)

    def text(self, name):
        return (self.root / name).read_text()

    def files(self):
        """Every file and folder, but not the backup."""
        return {
            str(p.relative_to(self.root)): p.is_file() and (p.read_bytes(), p.stat().st_mode)
            for p in self.root.rglob("*")
            if not str(p.relative_to(self.root)).startswith(installer.BACKUP)
        }

    def moonraker(self, request, timeout):
        path = request.full_url.partition("7125")[2]
        status = {"print_stats": {"state": self.print}, "idle_timeout": {"state": "Idle"}}
        result = {"klippy_state": self.klipper}
        if path.startswith("/printer/objects/list"):
            result = {"objects": list(status)}
        elif path.startswith("/printer/objects/query"):
            result = {"status": status}
        return io.BytesIO(json.dumps({"result": result}).encode())

    def run_it(self, *words, ok=True):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = installer.main(list(words), installer.Setup(self.root, self.moonraker))
        self.assertEqual(status, 0 if ok else 1, out.getvalue())
        return out.getvalue()

    def refuses(self, *words, why):
        before = self.files()
        said = self.run_it(*words, ok=False)
        self.assertIn(why, said)
        self.assertIn("Nothing was changed.", said)
        self.assertEqual(self.files(), before)

    # --- install -----------------------------------------------------------------------------
    def test_install_and_uninstall_leave_the_printer_as_it_was(self):
        self.put(f"{KLIPPY}/extras/ace2k.py", "somebody's own version")
        before = self.files()
        said = self.run_it("install")
        self.assertIn("oc-ace-firmware ace2k --dry-run", said)
        after = self.files()
        for name in ("ace2k.py", "AFC_ACE2K.py", "ace2k_tags/__init__.py"):
            self.assertEqual(
                after[f"{KLIPPY}/extras/{name}"][0], (HERE.parent / "klipper" / name).read_bytes()
            )
        self.assertEqual(self.text(FILAMENT).count("namespace(lanes=[])"), 1)
        self.assertTrue(os.access(self.root / "opt/bin/oc-ace-firmware", os.X_OK))
        changed = {name for name in before if after[name] != before[name]}
        self.assertEqual(changed, {FILAMENT, f"{KLIPPY}/extras/ace2k.py"})

        self.put(f"{KLIPPY}/extras/ace2k_tags/__pycache__/bambu.cpython-313.pyc", "")
        self.ace = Firmware(ORIGINAL, "?")
        self.run_it("uninstall")
        self.assertEqual(self.files(), before)
        self.refuses("uninstall", why="isn't installed")

    def test_the_flash_command_finds_all_it_needs(self):
        self.run_it("install")
        setup = installer.Setup(self.root, self.moonraker)
        self.put(f"{CONFIG}/ace/ace-2-pro.cfg", "")
        installer.Config(setup.s).check(ACE2K)
        self.assertEqual(self.root / installer.FLASH_COMMAND, setup.s.flasher.parent)

    def test_a_second_install_changes_nothing(self):
        self.run_it("install")
        before = self.files()
        self.assertIn("installed already", self.run_it("install"))
        self.assertEqual(self.files(), before)

    def test_a_newer_version_goes_over_an_older_one(self):
        self.run_it("install")
        record = self.root / installer.BACKUP / "installed.json"
        data = json.loads(record.read_text())
        for name in (FILAMENT, f"{KLIPPY}/extras/ace2k.py"):
            self.put(name, "our older version")
            data["files"][name]["sha256"] = hashlib.sha256(b"our older version").hexdigest()
        record.write_text(json.dumps(data))
        self.run_it("install")
        self.assertIn("namespace(lanes=[])", self.text(FILAMENT))
        self.ace = Firmware(ORIGINAL, "?")
        self.run_it("uninstall")
        self.assertEqual(self.files(), self.before)

    def test_a_power_cut_in_an_upgrade_keeps_the_originals(self):
        module = self.root / KLIPPY / "extras/ace2k.py"
        module.write_text("somebody's own version")
        before = self.files()
        ours, patches = installer.Setup._new_files, installer.Setup._patches

        def old_files(setup):
            return {p: (b"# old\n" + data, mode) for p, (data, mode) in ours(setup).items()}

        def old_patches(setup):
            return {p: [(a, "# old\n" + b) for a, b in h] for p, h in patches(setup).items()}

        with (
            mock.patch("installer.Setup._new_files", old_files),
            mock.patch("installer.Setup._patches", old_patches),
        ):
            self.run_it("install")
        setup = installer.Setup(self.root, self.moonraker)
        setup.plan_install()
        installer.write(setup.record_file, setup.changes[setup.record_file])  # and then the cut
        self.run_it("install")
        self.assertEqual(module.read_bytes(), (HERE.parent / "klipper/ace2k.py").read_bytes())
        self.ace = Firmware(ORIGINAL, "?")
        self.run_it("uninstall")
        self.assertEqual(self.files(), before)

    def test_dry_run_changes_nothing(self):
        self.assertIn("dry run", self.run_it("install", "--dry-run"))
        self.assertEqual(self.files(), self.before)
        self.assertFalse((self.root / installer.BACKUP).exists())

    def test_it_keeps_a_config_the_user_changed(self):
        self.put(f"{CONFIG}/ace/ace2k.cfg", "mine")
        self.assertIn("keep", self.run_it("install"))
        self.assertEqual(self.text(f"{CONFIG}/ace/ace2k.cfg"), "mine")

    def test_one_shared_file_that_does_not_fit_stops_everything(self):
        text = self.text(FILAMENT)
        self.put(FILAMENT, text.replace("No filament detected in T{runout.tool}", "Nothing in it"))
        self.refuses("install", why="another version")

    def test_it_refuses_when_the_printer_is_not_ready_for_it(self):
        for state in ("printing", "paused"):
            self.print = state
            self.refuses("install", why=f"A print is {state}")
        self.print = "standby"
        self.klipper = "startup"
        self.refuses("install", why="Klipper isn't ready")
        self.klipper = "ready"
        self.put(f"{CONFIG}/updates.conf", "mode: auto\n")
        self.refuses("install", why="Automatic updates are on")
        self.put(f"{CONFIG}/updates.conf", "mode: off\n")
        self.put(f"{KLIPPY}/mcu.py", "")
        self.refuses("install", why="Kalico is too old")

    def test_it_needs_the_macros_of_a_newer_opencreator(self):
        for name in (MACROS, f"{CONFIG}/printer.afc-standalone.cfg"):
            text = self.text(name)
            self.put(
                name, text.replace("_AFC_TOOL_LOAD LANE", "TOOL_LOAD LANE").replace("_DOCK", "")
            )
            self.refuses("install", why="OpenCreator is too old")
            self.put(name, text)
        self.run_it("install")

    def test_install_can_repair_a_klipper_that_has_stopped(self):
        for state in ("error", "shutdown"):
            self.klipper = state
            self.run_it("install")
            (self.root / KLIPPY / "extras/ace2k.py").unlink()
            self.assertIn("ace2k.py", self.run_it("install"))

    def test_a_failure_in_the_middle_takes_everything_back(self):
        real = os.replace
        for last in (1, 5, 40, 47):
            done = []

            def replace(src, dst, last=last, done=done):
                done.append(dst)
                if len(done) == last:
                    raise OSError(28, "No space left on device")
                real(src, dst)

            with self.subTest(last), mock.patch("installer.os.replace", replace):
                self.refuses("install", why="Everything was put back")
                self.assertFalse((self.root / installer.BACKUP).exists())

    def test_a_power_cut_in_the_middle_can_be_cleaned_up(self):
        setup = installer.Setup(self.root, self.moonraker)
        setup.plan_install()
        for path, new in list(setup.changes.items())[:20]:
            installer.write(path, new)
        self.ace = Firmware(ORIGINAL, "?")
        self.run_it("uninstall")
        self.assertEqual(self.files(), self.before)

    # --- uninstall ---------------------------------------------------------------------------
    def test_uninstall_needs_the_original_firmware(self):
        self.run_it("install")
        for kind in (ACE2K, RECOVERY):
            self.ace = Firmware(kind, "?")
            self.refuses("uninstall", "--ace-gone", why="doesn't have its original firmware")
        self.ace = None
        self.refuses("uninstall", why="can't find the ACE")
        self.put(f"{CONFIG}/printer.cfg", "[include ace/ace2k.cfg]\n")
        self.refuses("uninstall", "--ace-gone", why="still the one for ace2k")
        self.put(f"{CONFIG}/printer.cfg", "")
        self.run_it("uninstall", "--ace-gone")
        self.assertEqual(self.text(FILAMENT), self.before[FILAMENT][0].decode())

    def test_uninstall_keeps_what_was_changed_since(self):
        self.run_it("install")
        module = f"{KLIPPY}/extras/ace2k.py"
        self.put(FILAMENT, "# from an update\n" + self.text(FILAMENT))
        self.put(module, "from an update")
        self.ace = Firmware(ORIGINAL, "?")
        self.assertIn(f"keep   {self.root / module}", self.run_it("uninstall"))
        self.assertEqual(
            self.text(FILAMENT), "# from an update\n" + self.before[FILAMENT][0].decode()
        )
        self.assertEqual(self.text(module), "from an update")


class DownloadTest(unittest.TestCase):
    def test_a_download_that_breaks_off_is_explained(self):
        broken = mock.Mock(side_effect=http.client.IncompleteRead(b""))
        with self.assertRaisesRegex(installer.Stop, "Download it on your computer"):
            installer.Setup(Path("/nowhere"), broken)._get(Path("/nowhere/file"), "0")

    def test_only_the_right_file_is_taken(self):
        setup = installer.Setup(Path("/nowhere"), lambda url, **_: io.BytesIO(b"data"))
        good = hashlib.sha256(b"data").hexdigest()
        self.assertEqual(setup._get(Path("/nowhere/file"), good), b"data")
        with self.assertRaisesRegex(installer.Stop, "isn't the file I expect"):
            setup._get(Path("/nowhere/file"), "0")


if __name__ == "__main__":
    unittest.main()
