"""The plugin on a pretend printer: Kalico's loader, OpenCreator's plugin manager and its config
files are the real ones. KALICO and OPENCREATOR_FS name their checkouts. Nothing goes online.
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "oc-ace-firmware")]

import background  # noqa: E402
import kalico  # noqa: E402
import config  # noqa: E402
import release  # noqa: E402
from config import Config, ConfigError  # noqa: E402
from settings import ACE2K, ORIGINAL, Settings  # noqa: E402

OPENCREATOR = kalico.checkout("OPENCREATOR_FS") / "fs/usr/data"
MANAGER = OPENCREATOR / "opencreator/plugin-manager/oc_plugin.py"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
SCALE = "#*# [ace2k]\n#*# lane1_encoder_scale = 1.2877\n"
# What Klipper finds at a start
OFF = {"on": [], "error": None}
STOCK = {"on": ["AFC_ACE2 ACE_1"], "error": None}


class PluginTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = root = Path(folder.name).resolve()
        self.klipper = root / "klipper/klipper"
        self.klippy = kalico.make_klippy(self.klipper)
        self.config = root / "klipper/config"
        shutil.copytree(OPENCREATOR / "config", self.config)
        self.printer_cfg = self.config / "printer.cfg"
        self.assertIn(config.SAVED_HEADING, self.printer_cfg.read_text())  # SCALE goes below it
        self.data = root / "plugins/.data/ace2k"
        self.plugin = root / "plugins/ace2k"
        self.command = root / "opt/bin/oc-ace-firmware"
        self.command.parent.mkdir(parents=True)
        python = root / "klipper/klippy-env/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o755)
        (root / "moonraker/moonraker/components").mkdir(parents=True)
        (self.config / "moonraker.conf").write_text("[server]\n")
        self.env = {
            **os.environ,
            "OC_PLUGINS_DIR": str(root / "plugins"),
            "OC_KLIPPER_DIR": str(self.klipper),
            "OC_CONFIG_DIR": str(self.config),
            "OC_MOONRAKER_DIR": str(root / "moonraker"),
            "OC_PLUGIN_LOGS": str(root / "logs"),
            "OC_MOONRAKER_URL": "http://127.0.0.1:1",
            "OC_INSTALL_MODE": "soc",
            "ACE2K_TEST_ROOT": str(root),
            "https_proxy": "http://127.0.0.1:1",  # so every download fails
        }
        self.settings = Settings(
            data=self.data,
            config=self.config,
            klippy=self.klippy,
            work=root / "usr/data/ace2k-flash",
        )

    # --- the printer -------------------------------------------------------------------------
    def oc_plugin(self, *words, ok=True):
        done = subprocess.run(
            [sys.executable, MANAGER, *words, *([] if words == ("sync",) else ["--no-restart"])],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        self.assertEqual(done.returncode, 0 if ok else 1, done.stdout)
        return done.stdout

    def install(self, ok=True):
        return self.oc_plugin("install", str(kalico.ROOT), ok=ok)

    def flash(self, firmware=ACE2K):
        """What oc-ace-firmware does to the config."""
        switch = Config(self.settings)
        switch.check(firmware)
        switch.back_up()
        switch.use(firmware)

    def klipper_start(self):
        done = subprocess.run(
            [sys.executable, "-B", HERE / "load_klippy.py", self.klipper, self.printer_cfg],
            capture_output=True, text=True,
        )  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def assert_works(self):
        found = self.klipper_start()
        self.assertIsNone(found["error"])
        self.assertIn("AFC_ACE2K ACE_1", found["on"])
        self.assertNotIn("AFC_ACE2 ACE_1", found["on"])
        self.assertTrue(found["one AFC"])
        self.assertEqual(found["twice"], 0)
        self.assertGreater(found["modules"], 35)
        return found

    def files(self):
        """Every file and link that isn't the manager's own."""
        own = ("plugins", "klipper/config/plugins")
        return {
            name: os.readlink(p) if p.is_symlink() else p.is_file() and p.read_bytes()
            for p in self.root.rglob("*")
            if not (name := str(p.relative_to(self.root))).startswith(own)
        }

    # --- install -----------------------------------------------------------------------------
    def test_the_manifest_links_every_section_and_fits_the_flash_command(self):
        links = {Path(name).name for name in kalico.MANIFEST["klippy_extras"]}
        self.assertEqual(links, set(Settings().new_modules))

    def test_install_flash_disable_enable(self):
        said = self.install()
        self.assertIn("oc-ace-firmware ace2k --dry-run", said)
        self.assertEqual(self.klipper_start(), OFF)  # nothing is on before the flash
        self.assertTrue(self.command.is_symlink())
        self.assertTrue(os.access(self.command, os.X_OK))

        self.flash()
        self.assert_works()

        self.oc_plugin("disable", "ace2k")
        self.assertEqual(self.klipper_start(), OFF)
        with self.assertRaisesRegex(ConfigError, "oc-plugin enable ace2k"):
            Config(self.settings).check(ACE2K)
        self.oc_plugin("enable", "ace2k")
        self.assert_works()

    def test_back_to_the_original_while_disabled(self):
        self.install()
        self.flash()
        self.oc_plugin("disable", "ace2k")
        self.flash(ORIGINAL)
        self.assertEqual(self.klipper_start(), STOCK)
        self.oc_plugin("enable", "ace2k")
        self.assertEqual(self.klipper_start(), STOCK)

    def test_both_on_by_hand_says_what_to_do(self):
        self.install()
        self.flash()
        text = self.printer_cfg.read_text()
        self.printer_cfg.write_text(text.replace("#[include ace/ace-2", "[include ace/ace-2"))
        error = self.klipper_start()["error"]
        self.assertIn("Two ACE configs are on", error)
        self.oc_plugin("remove", "ace2k")  # and remove leaves none
        self.assertEqual(self.klipper_start(), OFF)

    def test_a_misspelled_mcu_section_gives_kalicos_own_error(self):
        self.install()
        self.flash()
        cfg = self.config / "ace/ace2k.cfg"
        cfg.write_text(cfg.read_text().replace("[mcu ace2k]", "[mcu ace_2k]"))
        self.assertIn("Unknown config object 'mcu ace2k'", self.klipper_start()["error"])

    def test_remove_keeps_a_stock_config_switched_on_while_disabled(self):
        self.install()
        self.flash()
        self.oc_plugin("disable", "ace2k")
        text = self.printer_cfg.read_text()
        self.printer_cfg.write_text(text.replace("#[include ace/ace-2", "[include ace/ace-2"))
        self.oc_plugin("remove", "ace2k")
        self.assertEqual(self.klipper_start(), STOCK)
        self.assertFalse((self.config / "ace/ace2k-on.cfg").exists())

    def test_the_installed_command_knows_its_folders(self):
        """Settings itself, without a word from the tests or the manager."""
        self.install()
        code = "from settings import Settings as S; s = S(); print(s.data, s.config, s.klippy)"
        done = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=self.plugin / "oc-ace-firmware", capture_output=True, text=True,
        )  # fmt: skip
        data, on_printer, klippy = done.stdout.split()
        self.assertEqual(data, str(self.data))
        manager = MANAGER.read_text()
        self.assertIn(f'"{on_printer}"', manager)
        self.assertIn(f'"{Path(klippy).parent}"', manager)

    def test_remove_with_both_lines_in_printer_cfg(self):
        self.install()
        both = "[include ace/ace-2-pro.cfg]\n[include ace/ace2k.cfg]\n"
        self.printer_cfg.write_text(both + self.printer_cfg.read_text())
        self.oc_plugin("remove", "ace2k")
        self.assertEqual(self.klipper_start(), OFF)

    def test_the_manager_accepts_our_manifest(self):
        code = "import oc_plugin, sys; print(oc_plugin.load_manifest(sys.argv[1])['id'])"
        done = subprocess.run(
            [sys.executable, "-B", "-c", code, kalico.ROOT],
            cwd=MANAGER.parent, capture_output=True, text=True,
        )  # fmt: skip
        self.assertEqual(done.stdout, "ace2k\n", done.stderr)

    # --- printer.cfg -------------------------------------------------------------------------
    def save_calibration(self):
        with self.printer_cfg.open("a") as f:
            f.write(SCALE)

    def forced_update(self):
        """OpenCreator's own updater replaces printer.cfg, and keeps what SAVE_CONFIG saved."""
        code = """
import sys
from pathlib import Path
import opencreator_updater as updater
template, live, base = map(Path, sys.argv[1:])
u = updater.Updater(live.parent, base.parent, "", log_path=base.parent / "log")
u.take_update(live.name, live, live.read_bytes(), base, template.read_bytes(), "test")
"""
        base = self.root / "base/printer.cfg"
        base.parent.mkdir(exist_ok=True)
        done = subprocess.run(
            [sys.executable, "-B", "-c", code, OPENCREATOR / "config/printer.cfg",
             self.printer_cfg, base],
            cwd=OPENCREATOR / "opencreator/startup", capture_output=True, text=True,
        )  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_forced_update_of_printer_cfg(self):
        self.install()
        self.flash()
        self.save_calibration()
        self.forced_update()
        self.assertNotIn("[include plugins/", self.printer_cfg.read_text())
        # RESTART in Fluidd: nothing has put the manager's line back yet
        found = self.klipper_start()
        self.assertEqual((found["on"], found["error"]), ([], None))
        self.assertIn("Klipper runs without the ACE", found["warning"])
        self.oc_plugin("sync")  # before every real start of Klipper
        self.assertEqual(self.assert_works()["scale"], "1.2877")

        self.oc_plugin("disable", "ace2k")
        self.assertEqual(self.klipper_start(), {**OFF, "scale": "1.2877", "warning": ""})
        self.forced_update()
        self.oc_plugin("enable", "ace2k")
        self.assert_works()

    def test_a_forced_update_with_the_original_firmware(self):
        """The stock include goes off, as without this plugin. Ours stays off too."""
        self.install()
        self.flash()
        self.flash(ORIGINAL)
        self.forced_update()
        self.oc_plugin("sync")
        self.assertEqual(self.klipper_start(), OFF)

    def test_klipper_accepts_a_saved_calibration_alone(self):
        """With its own last check, for unused sections, with our module and without."""
        self.install()
        self.printer_cfg.write_text(config.SAVED_HEADING + SCALE)
        self.assertIsNone(self.klipper_start()["error"])
        for link in (self.klippy / "plugins").glob("*ace2k*"):
            link.unlink()
        self.assertIsNone(self.klipper_start()["error"])

    def test_a_power_cut_at_any_step_leaves_a_config_that_starts(self):
        self.install()
        states = []

        def then_start(function):
            def step(*args, **kwargs):
                done = function(*args, **kwargs)
                states.append(self.klipper_start())
                return done

            return step

        with (
            mock.patch("config._write", then_start(config._write)),
            mock.patch("pathlib.Path.unlink", then_start(Path.unlink)),
        ):
            self.flash()
            self.save_calibration()
            self.flash(ORIGINAL)
            self.flash()
        self.assertEqual([state["error"] for state in states], [None] * len(states))
        self.assertGreater(len(states), 10)
        self.assertEqual({len(state["on"]) > 0 for state in states}, {True, False})
        self.assertEqual(self.assert_works()["scale"], "1.2877")

    def test_the_line_of_an_older_install_is_replaced(self):
        text = self.printer_cfg.read_text()
        for line in ("[include ace/ace2k.cfg]", "[include ./ace/ace2k.cfg]  # mine"):
            with self.subTest(line):
                self.printer_cfg.write_text(line + "\n" + text)
                self.assertIn("already the one for ace2k", self.install())
                self.assertIn("#" + line, self.printer_cfg.read_text())
                self.assert_works()
                self.oc_plugin("disable", "ace2k")
                self.assertEqual(self.klipper_start(), OFF)
                self.oc_plugin("remove", "ace2k")

    def test_a_line_in_a_file_of_the_users_own_is_refused(self):
        (self.config / "own.cfg").write_text("[include ace/ace2k.cfg]\n")
        self.printer_cfg.write_text("[include own.cfg]\n" + self.printer_cfg.read_text())
        self.refused("own.cfg switches the ACE on", "Take that line out")

    def test_the_users_own_macros_are_named(self):
        """Klipper reads the ACE's macros last, so theirs would silently stop to count."""
        self.install()
        with self.printer_cfg.open() as f:
            text = f.read()
        self.printer_cfg.write_text("[gcode_macro TOOL_LOAD]\ngcode:\n  M117 mine\n" + text)
        lost = Config(self.settings).overridden()
        self.assertEqual(lost, [f"[gcode_macro TOOL_LOAD] in {self.printer_cfg}"])

    def test_offline_install(self):
        said = self.install()
        self.assertIn("I can't download ace2k_flash.pyz", said)
        self.assertIn(f"copy it to {self.data}", said)
        self.assertIn(self.settings.release + "ace2k-0.17.1.bin", said)
        self.assertTrue(self.plugin.is_dir())

    def test_a_changed_config_stays(self):
        mine = (kalico.ROOT / "config/ace2k.cfg").read_text() + "# mine\n"
        cfg = self.config / "ace/ace2k.cfg"
        cfg.write_text(mine)
        self.install()
        self.oc_plugin("remove", "ace2k")
        self.assertEqual(cfg.read_text(), mine)

    def test_an_empty_or_cut_config_is_noticed(self):
        cfg, shipped = self.config / "ace/ace2k.cfg", (kalico.ROOT / "config/ace2k.cfg").read_text()
        cfg.write_text("\n")
        self.install()
        self.assertEqual(cfg.read_text(), shipped)
        cfg.write_text(shipped[: shipped.index("[AFC_hub")])
        with self.assertRaisesRegex(ConfigError, "isn't complete(.|\n)*oc-plugin remove ace2k"):
            Config(self.settings).check(ACE2K)
        self.oc_plugin("remove", "ace2k")
        self.assertIn("isn't complete", self.install())
        # The advice: delete it, remove, install
        cfg.unlink()
        with self.assertRaisesRegex(ConfigError, "oc-plugin remove ace2k"):
            Config(self.settings).check(ACE2K)
        self.oc_plugin("remove", "ace2k")
        self.install()
        self.flash()
        self.assert_works()

    def test_an_old_kalico_is_refused(self):
        mcu = self.klippy / "mcu.py"
        text = mcu.read_text().replace("ignore_reflash_warning", "")
        mcu.unlink()
        mcu.write_text(text)
        self.refused("mcu.py")

    def test_someone_elses_module_is_in_the_way(self):
        module = self.klippy / "plugins/ace2k.py"
        module.write_text("# not ours\n")
        self.refused(str(module))

    def test_an_old_opencreator_is_refused(self):
        macros = self.config / "ace/ace-macros.cfg"
        macros.write_text(macros.read_text().replace("_AFC_TOOL_LOAD LANE={params.LANE}", ""))
        self.refused("ace-macros.cfg")

    def refused(self, *why):
        before = self.files()
        said = self.install(ok=False)
        for text in why:
            self.assertIn(text, said)
        self.assertIn("not installed", said)
        self.assertEqual(self.files(), before)
        self.assertFalse(self.plugin.exists())

    # --- an old install ----------------------------------------------------------------------
    def old_install(self):
        """The 42 modules in extras, and the config that is on for them."""
        extras = self.klippy / "extras"
        source = extras.resolve()
        extras.unlink()
        extras.mkdir()
        for file in source.iterdir():
            (extras / file.name).symlink_to(file)
        shutil.copytree(kalico.ROOT / "klipper", extras, dirs_exist_ok=True)
        (extras / "ace2k_mips_baud.py").write_text("")
        self.command.write_text("#!/bin/sh\n")
        return extras

    def test_an_old_install_by_hand_is_in_the_way(self):
        extras = self.old_install()
        self.refused(*(str(extras / n) for n in ("ace2k.py", "ace2k_tags", "ace2k_mips_baud.py")),
                     str(extras / "AFC_ACE2K_moves.py"), str(self.command))  # fmt: skip
        # Exactly the files it names are in the way
        for line in self.install(ok=False).splitlines():
            if (file := Path(line.strip())).is_absolute():
                shutil.rmtree(file) if file.is_dir() else file.unlink()
        self.install()

    def test_an_old_install_by_setup_sh_is_in_the_way(self):
        self.old_install()
        record = self.root / "usr/data/creator5-ace2k-backup/installed.json"
        record.parent.mkdir(parents=True)
        record.write_text("{}")
        self.refused("setup.sh uninstall")

    # --- update ------------------------------------------------------------------------------
    def test_updates_with_the_manager_and_with_fluidd(self):
        repo = self.git_install()
        section = (self.config / "plugins/moonraker/ace2k.conf").read_text()
        self.assertIn("[update_manager oc-plugin-ace2k]", section)
        self.flash()
        before = self.printer_cfg.read_text()

        # A new version of ace2k brings a new module, and the config changed too
        ace2k = repo / "klipper/ace2k.py"
        (repo / "klipper/ace2k_new.py").write_text("NEW = 1\n")
        ace2k.write_text(ace2k.read_text() + "\nfrom .ace2k_new import NEW  # noqa\n")
        with (repo / "config/ace2k.cfg").open("a") as f:
            f.write("# new\n")
        self.commit(repo, "2")
        self.git("-C", str(self.plugin), "pull", "-q", "--ff-only")  # all that Moonraker does
        self.assert_works()

        self.commit(repo, "3")
        self.command.unlink()
        self.assertIn("Running update script", self.oc_plugin("update", "ace2k"))
        self.assertTrue(self.command.is_symlink())  # the update script ran
        self.assert_works()
        self.assertNotIn("# new", (self.config / "ace/ace2k.cfg").read_text())
        self.assertEqual(self.printer_cfg.read_text(), before)
        status = self.git("-C", str(self.plugin), "status", "--porcelain")
        self.assertEqual(status, "")  # else Moonraker calls it dirty

    def git_install(self):
        repo = self.root / "repo"
        ignore = shutil.ignore_patterns(".git", "__pycache__")
        shutil.copytree(kalico.ROOT, repo, ignore=ignore)
        self.git("init", "-q", "-b", "main", str(repo))
        self.commit(repo, "1")
        self.oc_plugin("install", f"file://{repo}")
        return repo

    def git(self, *words):
        return subprocess.run([*GIT, *words], check=True, stdout=subprocess.PIPE, text=True).stdout

    def commit(self, repo, message):
        self.git("-C", str(repo), "add", "-A")
        self.git("-C", str(repo), "commit", "-q", "--allow-empty", "-m", message)

    # --- remove ------------------------------------------------------------------------------
    def test_remove_with_the_original_firmware_leaves_nothing(self):
        before = self.files()
        self.install()
        self.flash()
        self.flash(ORIGINAL)
        before_remove = self.printer_cfg.read_text()
        self.assertNotIn("still has ace2k", self.oc_plugin("remove", "ace2k"))
        self.assertEqual(self.printer_cfg.read_text(), before_remove)
        self.assertEqual(self.klipper_start(), STOCK)
        after = {k: v for k, v in self.files().items() if not k.startswith("usr")}
        # The plugin manager's own dialogs, which it puts there at the first install
        after.pop("klipper/klipper/klippy/plugins/oc_plugin_menu.py", None)
        self.assertEqual({k for k in after if after[k] != before.get(k)}, {
            "klipper/config/printer.cfg", "klipper/config/moonraker.conf"})  # fmt: skip
        self.assertEqual(after.keys(), before.keys())
        self.assertFalse(self.data.exists())

    def test_remove_with_ace2k_on_leaves_a_config_that_starts(self):
        self.install()
        self.flash()
        self.save_calibration()
        said = self.oc_plugin("remove", "ace2k")
        self.assertIn("The ACE itself still has ace2k", said)
        self.assertNotIn("warning", said)
        self.assertEqual(self.klipper_start(), OFF)
        self.assertNotIn("lane1_encoder_scale", self.printer_cfg.read_text())

        self.install()  # and back: the calibration comes from the backup
        self.flash()
        self.assertEqual(self.assert_works()["scale"], "1.2877")

    def test_remove_says_when_it_cannot_switch_the_config_off(self):
        self.install()
        own = self.config / "own.cfg"
        own.write_text("[include ace/ace2k.cfg]\n")
        self.printer_cfg.write_text("[include own.cfg]\n" + self.printer_cfg.read_text())
        said = self.oc_plugin("remove", "ace2k")
        self.assertIn("Klipper won't start", said)
        self.assertIn("warning: uninstall script failed", said)

    def test_remove_with_a_missing_config_leaves_no_dead_include(self):
        self.install()
        self.flash()
        (self.config / "ace/ace2k.cfg").unlink()
        self.oc_plugin("remove", "ace2k")
        self.assertEqual(self.klipper_start(), OFF)

    def test_remove_while_disabled(self):
        self.install()
        self.flash()
        self.oc_plugin("disable", "ace2k")
        self.assertIn("The ACE itself still has ace2k", self.oc_plugin("remove", "ace2k"))
        self.assertFalse((self.config / "ace/ace2k-on.cfg").exists())

    def test_remove_names_ace2k_sections_elsewhere(self):
        self.install()
        self.printer_cfg.write_text("[ace2k_tag bambu]\n" + self.printer_cfg.read_text())
        said = self.oc_plugin("remove", "ace2k")
        self.assertIn(f"take [ace2k_tag bambu] out of {self.printer_cfg}", said)

    def test_remove_waits_for_a_flash(self):
        self.install()
        with self.waits_for_a_flash("remove"):
            self.assertTrue(self.plugin.exists())
        self.assertFalse(self.plugin.exists())

    def test_update_waits_for_a_flash(self):
        repo = self.git_install()
        self.commit(repo, "2")
        self.command.unlink()
        with self.waits_for_a_flash("update"):
            self.assertFalse(self.command.is_symlink())
        self.assertTrue(self.command.is_symlink())

    @contextlib.contextmanager
    def waits_for_a_flash(self, word):
        """Run the manager while a flash goes on, which ends after the block."""
        log = self.settings.work / "logs/1-run.log"
        log.parent.mkdir(parents=True)
        log.touch()
        lock = background.lock(log)
        manager = subprocess.Popen(
            [sys.executable, MANAGER, word, "ace2k", "--no-restart"],
            env=self.env, stdout=subprocess.DEVNULL,
        )  # fmt: skip
        time.sleep(2)
        self.assertIsNone(manager.poll())
        yield
        os.close(lock)
        self.assertEqual(manager.wait(timeout=20), 0)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        checksum = hashlib.sha256(b"good").hexdigest()

        class Fake(Settings):
            def release_files(self, target):
                files = [(Path(folder.name) / "data" / n, checksum) for n in ("a", "b")]
                return files if target == ACE2K else files[:1]

        self.s, self.asked = Fake(), []

    def fetch(self, answer, target=ACE2K):
        def urlopen(url, timeout, context):
            self.asked.append(url)
            return io.BytesIO(answer)

        release.fetch(self.s, target, urlopen)

    def test_it_downloads_only_what_is_missing_or_damaged(self):
        self.fetch(b"good")
        self.assertEqual(self.asked, [self.s.release + "a", self.s.release + "b"])
        self.fetch(b"good")
        self.assertEqual(len(self.asked), 2)
        self.s.release_files(ACE2K)[1][0].write_bytes(b"half")
        self.fetch(b"good")
        self.assertEqual(self.asked[2:], [self.s.release + "b"])

    def test_the_way_back_needs_only_the_flasher(self):
        self.fetch(b"good", ORIGINAL)
        self.assertEqual(self.asked, [self.s.release + "a"])

    def test_a_wrong_download_is_not_kept(self):
        with self.assertRaisesRegex(release.ReleaseError, "isn't the file"):
            self.fetch(b"login page")
        self.assertFalse(self.s.release_files(ACE2K)[0][0].exists())


if __name__ == "__main__":
    unittest.main()
