"""The whole command, both ways, against a fake printer."""

import shutil
import signal
from pathlib import Path

import pytest
from world import (
    ACE2K,
    EMPTY_LANES,
    KLIPPY,
    LOADER,
    LOOP,
    NEW,
    ORIGINAL,
    PRINTER_CFG,
    SCALE,
    STOCK,
    UPDATER_LOOP,
)

import ace_firmware
import background
import flasher
from printer import PrinterError
from settings import Firmware

BOTH = pytest.mark.parametrize("target", [ACE2K, ORIGINAL])
MODULES = (
    "ace2k.py",
    "ace2k_mips_baud.py",
    "ace2k_tag.py",
    "ace2k_driver.py",
    "AFC_ACE2K.py",
)
FAILURES = ("breaks", "refuses", "leaves the loader", "leaves the old one", "leaves nothing")


def files(world):
    """Every file of the printer, except /proc."""
    found = {}
    for folder in (world.s.config, world.s.work, world.s.here, (world.s.klippy / "plugins")):
        found |= {f: f.read_bytes() for f in folder.rglob("*") if f.is_file()}
        found = {f: data for f, data in found.items() if world.s.program not in f.parents}
    return found


def on(world, target):
    """The ACE as it is before a run to target."""
    world.firmware = STOCK if target == ACE2K else NEW
    return world


@pytest.fixture
def start(request, target):
    """A World ready for a run to target."""
    return request.getfixturevalue("world" if target == ACE2K else "world2k")


# --- it works --------------------------------------------------------------------------------
def test_forward(world, command):
    command(world, ACE2K)
    assert command.status == 0 and command.last.startswith("DONE. The ACE has ace2k")
    assert world.firmware == NEW
    assert world.log == ["klipper: original", "klipper off", "flash", "klipper: ace2k"]
    text = (world.s.config / "printer.cfg").read_text()
    assert text == PRINTER_CFG.replace(
        "[include ace/ace-2-pro.cfg]", "#[include ace/ace-2-pro.cfg]"
    )
    assert (world.s.config / world.s.new_switch).is_file()


def test_back(world2k, command):
    world = world2k
    (world.s.config / "AFC/AFC.var.unit").write_text("what ace2k's driver saved")
    command(world, ORIGINAL)
    assert command.status == 0
    assert command.last.startswith("DONE. The ACE has the original firmware")
    assert world.firmware.version == "AFCACE2PRO"
    assert world.log == ["klipper off", "flash", "klipper: original"]
    assert (world.s.config / "AFC/AFC.var.unit").read_text() == EMPTY_LANES
    text = (world.s.config / "printer.cfg").read_text()
    assert text == PRINTER_CFG
    assert not (world.s.config / world.s.new_switch).exists()


def test_lines_that_are_all_commented_out(world, command):
    """As OpenCreator ships printer.cfg."""
    pro, old = (f"[include ace/{name}.cfg]\n" for name in ("ace-pro", "ace-2-pro"))
    main = world.s.config / "printer.cfg"
    shipped = PRINTER_CFG.replace(f"#{pro}{old}", f"#{pro}#{old}")
    main.write_text(shipped)
    world.kill(KLIPPY, signal.SIGTERM)
    assert world.klippy == "no ACE"
    for _ in range(2):
        assert command(world, ACE2K).status == 0
        assert main.read_text() == shipped
        assert command(world, ORIGINAL).status == 0
        assert main.read_text() == shipped.replace(f"#{old}", old)


def test_the_line_of_an_older_install(world2k, command):
    """It counts as on, and goes off."""
    (world2k.s.config / world2k.s.new_switch).unlink()
    main = world2k.s.config / "printer.cfg"
    main.write_text("[include ace/ace2k.cfg]\n" + main.read_text())
    assert command(world2k, ORIGINAL).status == 0
    assert main.read_text().startswith("#[include ace/ace2k.cfg]\n")


def test_note_about_the_users_own_macros(world, command):
    note = "these macros of yours won't count"
    assert note not in command(world, ACE2K, "--dry-run").text
    own = world.s.config / "custom/klipper/mine.cfg"
    own.write_text("[gcode_macro TOOL_LOAD]\n[gcode_macro TOOL_LOAD_2]\n")
    command(world, ACE2K, "--dry-run")
    assert note in command.text and f"[gcode_macro TOOL_LOAD] in {own}" in command.text
    assert "TOOL_LOAD_2" not in command.text


def test_a_flash_runs_what_was_there_at_its_start(world, command):
    """An update may replace the plugin's files while the question is open."""
    ours = world.s.here / "flasher.py"
    ours.write_text("first")
    (world.s.here / "gone_later.py").write_text("")
    ran, run = [], world.run

    def note(s, image, *args, **kwargs):
        program = Path(flasher.command(s, image, "/dev/x")[1])
        ran.append((program.read_text(), sorted(f.name for f in program.parent.glob("*.py"))))
        run(s, image, *args, **kwargs)

    def update():
        ours.write_text("second")
        (world.s.here / "gone_later.py").unlink(missing_ok=True)
        return "yes"

    world.run = note
    assert command(world, ACE2K, answer=update).status == 0
    assert command(world, ORIGINAL).status == 0
    assert ran == [("first", ["flasher.py", "gone_later.py"]), ("second", ["flasher.py"])]


@BOTH
def test_plugin_removed_while_the_question_is_open(start, target, command):
    def remove():
        shutil.rmtree(start.s.here)
        return "yes"

    log = list(start.log)
    command(start, target, answer=remove)
    assert command.status == 1 and "The plugin was removed meanwhile." in command.last
    assert start.log == log


def test_the_way_back_works_without_ace2ks_own_firmware(world2k, command):
    world2k.s.image(ACE2K).file.unlink()
    assert command(world2k, ORIGINAL).status == 0


def test_calibration_comes_back_with_ace2k(world2k, command):
    command(world2k, ORIGINAL)
    command(world2k, ACE2K)
    assert command.status == 0
    assert (world2k.s.config / "printer.cfg").read_text().endswith(SCALE)


@BOTH
@pytest.mark.parametrize("needed", [False, True])
def test_firmware_restart_only_when_a_board_needs_it(start, target, command, needed):
    start.stop_stops_boards = needed
    assert command(start, target).status == 0
    assert start.restarts == needed


@BOTH
def test_with_the_disconnect_patch(start, target, command):
    """Klipper stays ready when the ACE goes away. The run is the same."""
    start.optional = True
    start.log.clear()
    assert command(start, target).status == 0
    assert start.log == ["klipper off", "flash", f"klipper: {target}"]


@BOTH
@pytest.mark.parametrize("error", ["Pin PB1 is used twice", "Unable to load module 'ace2k'"])
def test_klipper_error_after_a_good_flash(start, target, command, error):
    """The last line has Klipper's error and its log. The way back only if it can help."""
    start.broken_for, start.error = target, error
    command(start, target)
    assert start.restarts == 0 and command.status == 1
    assert command.last.startswith("STOPPED.") and error in command.last
    assert "Once the underlying" not in command.text and "cut short" not in command.text
    assert str(start.s.klipper_log) in command.last
    way_back = "oc-ace-firmware original" in command.last
    assert way_back == (target == ACE2K and "ace2k" in error)


def test_plan_says_what_it_installs_and_checked(world, command):
    """In plain words, before it asks for the yes."""
    command(world, ACE2K)
    assert "I will install: ace2k (" in command.text and "You want" not in command.text
    assert "Checked: all four lanes are empty" in command.text and "LOOK FIRST" not in command.text
    assert "Don't restart Klipper before the last line" in command.text


def test_klipper_error_that_was_there_before(world, command):
    """The ACE itself says that it isn't drying, so no working Klipper is needed."""
    world.broken_for = ORIGINAL
    assert command(world, ACE2K).status == 0 and "LOOK FIRST" in command.text
    assert "Checked:" not in command.text


def test_users_own_ace_file(world, command):
    """An ACE switched on by a file in custom/klipper, with settings of its own driver."""
    main = world.s.config / "printer.cfg"
    main.write_text(PRINTER_CFG.replace("[include ace/ace-2", "#[include ace/ace-2"))
    own = world.s.config / "custom/klipper/ace.cfg"
    own.write_text("[include ../../ace/ace-2-pro.cfg]\n[AFC_ACE2 ACE_1]\neject_buffer: 475\n")
    before, printer_cfg = own.read_text(), main.read_text()
    command(world, ACE2K)
    assert command.status == 0 and not own.exists()
    command(world, ORIGINAL)
    assert command.status == 0 and own.read_text() == before
    assert "\n[include ace/" not in main.read_text()
    assert main.read_text() == printer_cfg


@BOTH
def test_second_run_has_nothing_to_do(start, target, command):
    command(start, target)
    before = files(start)
    command(start, target)
    assert command.status == 0 and "Nothing to do" in command.last
    assert files(start) == before and command.questions == 0


def test_newer_ace2k_goes_over_an_older_one(world2k, command):
    world2k.firmware = type(NEW)(ACE2K, "0.16.0")
    command(world2k, ACE2K)
    assert world2k.firmware == NEW and command.status == 0
    assert (world2k.s.config / "printer.cfg").read_text().endswith(SCALE)


# --- the checks ------------------------------------------------------------------------------
def spoil(world, how, target):
    s = world.s

    def updater(name):
        world.updater = name
        world._show_processes()

    {
        "printing": lambda: setattr(world, "job", "printing"),
        "paused": lambda: setattr(world, "job", "paused"),
        "moving": lambda: setattr(world, "idle", "Printing"),
        "filament": lambda: world.filament.__setitem__(2, True),
        "unknown lane": lambda: world.filament.pop(),
        "head": lambda: setattr(world, "in_head", True),
        "dryer": lambda: setattr(world, "dryer", "heating"),
        "heater fault": lambda: setattr(world, "dryer", "ptc_error"),
        "ace2k fault": lambda: setattr(world, "dryer", "fault"),
        "unknown dryer": lambda: setattr(world, "dryer", ""),
        "starting": lambda: setattr(type(world), "state", "startup"),
        "updater": lambda: updater("opencreator_updater.py"),
        "board flash": lambda: updater("oc-mcu-flash"),
        "no moonraker": lambda: setattr(world, "moonraker", False),
        "no port": lambda: (s.tty / "ttyACM0").rename(s.tty / "other"),
        "two ports": lambda: world.add_port("ttyACM1"),
        "bad flasher": lambda: s.flasher.write_text("x"),
        "bad image": lambda: s.image(target).file.write_text("x"),
        "no original": lambda: s.image(ORIGINAL).file.unlink(),
        "disk": lambda: object.__setattr__(s, "min_free_mb", 10**12),
        "loop": lambda: (s.proc / "9000001/cmdline").write_text("sh\0other\0"),
        "stray": lambda: (s.config / "custom/klipper/z.cfg").write_text("[AFC_hub ACE_1_hub1]\n"),
        "config": lambda: (s.config / ("ace/ace2k.cfg" if target == ACE2K else "ace/ace-2-pro.cfg"))
        .unlink(),
        "ace off": lambda: setattr(world, "firmware", None),
    }[how]()  # fmt: skip


CHECKS = {
    "printing": "A print is printing",
    "paused": "A print is paused",
    "moving": "moving",
    "filament": "lane 3",
    "unknown lane": "can't read whether all four lanes",
    "head": "Head extruder2 still holds",
    "dryer": "dryer isn't off (heating)",
    "heater fault": "has a fault (ptc_error). Switch the ACE off and on (if it's hot, let it",
    "ace2k fault": "has a fault (fault). Switch the ACE off and on (if it's hot, let it",
    "unknown dryer": "dryer isn't off (not known)",
    "starting": "Klipper is starting",
    "updater": "installing an update",
    "board flash": "installing an update",
    "no moonraker": "Moonraker doesn't answer",
    "no port": "can't find the ACE",
    "two ports": "more than one ACE",
    "bad flasher": "can't download ace2k_flash.pyz",
    "bad image": ("can't download new.bin", "damaged"),
    "no original": "no way back",
    "disk": "disk is full",
    "loop": "start loop",
    "stray": "Move it into",
    "config": "A file is missing",
}


def _tuple(why):
    return why if isinstance(why, tuple) else (why,)


@BOTH
@pytest.mark.parametrize("how", CHECKS)
def test_check_refuses_and_changes_nothing(start, target, command, how, monkeypatch):
    monkeypatch.setattr(type(start), "state", type(start).state)  # put back after the test
    spoil(start, how, target)
    before, log = files(start), list(start.log)
    command(start, target)
    assert command.status == 1 and any(why in command.text for why in _tuple(CHECKS[how]))
    assert command.last == "Nothing was changed."
    assert files(start) == before and start.log == log and command.questions == 0


def test_check_refuses_an_ace_that_is_off(world, command):
    world.firmware = None
    before = files(world)
    command(world, ACE2K)
    assert command.status == 1 and "Is it switched on?" in command.text
    assert files(world) == before


def test_check_refuses_a_port_in_use(world, command):
    """AFC's own flash of the ACE: its config is on, but Klipper has let the ACE go."""
    world.firmware, world.port_in_use = None, True
    command(world, ACE2K, "--dry-run")
    assert command.status == 1 and "connected or updated" in command.text and not world.asked


@pytest.mark.parametrize("what", [{"ace_status_stale": True}, {"ace_connected": False}])
def test_old_status_of_the_original_firmware_does_not_count(world, what):
    status = world.objects()["AFC_ACE2 ACE_1"]
    assert world.printer._original({"AFC_ACE2 ACE_1": status}).connected
    assert not world.printer._original({"AFC_ACE2 ACE_1": status | what}).connected


@pytest.mark.parametrize("what", [{"connected": False}, {"version": None}])
def test_old_status_of_ace2k_does_not_count(world2k, what):
    status, driver = world2k.objects()["ace2k"], {"ace_connected": True}
    assert world2k.printer._ace2k(status, driver).connected
    ace = world2k.printer._ace2k(status | what, driver)
    assert not ace.connected and not ace.late


def test_ace_too_late_for_its_driver_after_the_flash(world, command):
    """ace2k is connected, but its driver has no lanes until Klipper restarts."""
    run = world.run

    def late(*args, **kwargs):
        run(*args, **kwargs)
        world.late = True

    world.run = late
    command(world, ACE2K)
    assert command.status == 1 and command.last == (
        "STOPPED. The ACE has ace2k and its config is on. Klipper found the ACE too late to use "
        "its lanes. Next: type RESTART in Fluidd's console, wait a minute, then run the same "
        "command again"
    )
    world.late = False  # as told
    assert command(world, ACE2K).status == 0 and "Nothing to do" in command.last


@BOTH
def test_look_first_when_the_driver_has_no_lanes(world2k, target, command):
    """AFC doesn't show a full head then, so the user must look."""
    world2k.late = world2k.in_head = True
    command(world2k, target, "--dry-run")
    assert command.status == 0 and "LOOK FIRST" in command.text
    assert "no head holds filament" in command.text


@BOTH
def test_check_still_refuses_a_full_lane_when_the_driver_has_no_lanes(world2k, target, command):
    """The lane can only be ejected after a restart of Klipper."""
    world2k.late, world2k.filament[2] = True, True
    command(world2k, target)
    assert "filament in lane 3" in command.text and "type RESTART in Fluidd" in command.text
    assert command.last == "Nothing was changed." and command.questions == 0


def test_unknown_slots_are_not_called_full(world, command):
    world.slot_status = ""
    assert "can't read whether all four lanes" in command(world, ACE2K).text


@pytest.mark.parametrize("ids", [("1a86", "7523"), ("0483", "55d3")])
def test_another_usb_device_is_not_the_ace(world, command, ids):
    usb = world.s.tty.parent / "usb-ttyACM0"
    (usb / "idVendor").write_text(ids[0])
    (usb / "idProduct").write_text(ids[1])
    assert "can't find the ACE" in command(world, ACE2K).text


ODD = {
    "another file": ("printer.override.cfg", "[include ace/{}]\n"),
    "wildcard": ("printer.override.cfg", "[include ace/{:.5}*.cfg]\n"),
    "file in a file": ("custom/klipper/a.cfg", "[include b/c.cfg]\n"),
}


@BOTH
@pytest.mark.parametrize("how", ODD)
def test_check_refuses_an_ace_it_cannot_switch_off(start, target, command, how):
    main = start.s.config / "printer.cfg"
    name = {ACE2K: "ace-2-pro.cfg", ORIGINAL: "ace2k.cfg"}[target]
    main.write_text(main.read_text().replace(f"\n[include ace/{name}]", ""))
    file, line = ODD[how]
    (start.s.config / file).write_text(line.format(name))
    (start.s.config / "custom/klipper/b").mkdir()
    (start.s.config / "custom/klipper/b/c.cfg").write_text(f"[include ../../../ace/{name}]\n")
    assert start.config.active() == start.firmware.kind
    before = files(start)
    command(start, target)
    assert command.status == 1 and "in a way I can't switch off" in command.text
    assert files(start) == before


def test_files_klipper_does_not_read_are_left_alone(world, command):
    """Such as Klipper's own backups of printer.cfg."""
    (world.s.config / "config_backups").mkdir()
    for name in ("config_backups/printer-1.cfg", "printer-old.cfg"):
        (world.s.config / name).write_text("[include ace/ace-2-pro.cfg]\n[AFC_ACE2 ACE_1]\n")
    assert command(world, ACE2K).status == 0


@BOTH
def test_check_refuses_an_ace_switched_on_inside_the_ace_folder(start, target, command):
    main = start.s.config / "printer.cfg"
    old = start.s.old_include if target == ACE2K else start.s.new_include
    main.write_text(main.read_text().replace(f"\n[include {old}]", "\n[include ace/my.cfg]"))
    if target == ORIGINAL:
        (start.s.config / start.s.new_switch).unlink()
        main.write_text("[include ace/my.cfg]\n" + main.read_text())
    (start.s.config / "ace/my.cfg").write_text(f"[include {old.removeprefix('ace/')}]\n")
    before = files(start)
    command(start, target)
    assert "my.cfg switches the ACE on in a way I can't switch off" in command.text
    assert files(start) == before


@BOTH
def test_check_refuses_a_config_file_that_is_a_dead_link(start, target, command):
    (start.s.config / "custom/klipper/gone.cfg").symlink_to("nowhere.cfg")
    before = files(start)
    command(start, target)
    assert "I can't read a file." in command.text and "gone.cfg" in command.text
    assert command.last == "Nothing was changed." and files(start) == before


@pytest.mark.parametrize("name", MODULES)
def test_check_refuses_when_a_module_is_missing(world, command, name):
    ((world.s.klippy / "plugins") / name).unlink()
    command(world, ACE2K)
    assert f"A file is missing: {(world.s.klippy / 'plugins') / name}" in command.text
    assert command.last == "Nothing was changed."


@BOTH
def test_check_refuses_a_full_head_when_klipper_has_lost_the_ace(start, target, command):
    start.connected, start.in_head = False, True
    before = files(start)
    command(start, target)
    # UNSET_LANE_LOADED does nothing, and says nothing, while all heads are docked
    steps = ("G28", "AFC_SELECT_TOOL TOOL=extruder2\n", "Heat", "by hand", "UNSET_LANE_LOADED\n",
             "TURN_OFF_HEATERS\n")  # fmt: skip
    places = [command.text.index(step) for step in steps]
    assert places == sorted(places)
    assert command.last == "Nothing was changed." and files(start) == before
    start.in_head = False
    command(start, target, "--dry-run")
    assert command.status == 0 and "no head holds filament" in command.text


def test_a_lost_ace_does_not_count_as_already_there(world, command):
    """Klipper has the original firmware's config, but the ACE waits in its loader."""
    world.firmware = LOADER
    command(world, ORIGINAL)
    assert command.status == 0 and "flash" in world.log and world.firmware.kind == ORIGINAL


@BOTH
def test_check_refuses_a_flasher_that_cannot_be_loaded(start, target, command, monkeypatch):
    def load(pyz):
        raise ImportError("No module named 'serial'")

    before, log = files(start), list(start.log)
    monkeypatch.setattr(start, "load", load)
    command(start, target)
    assert "can't load the flasher: No module named 'serial'" in command.text
    assert command.last == "Nothing was changed." and command.questions == 0
    assert files(start) == before and start.log == log


def test_process_lines_as_the_printer_shows_them(world):
    folder = "/usr/data/opencreator/startup/scripts/"
    for pid, line in {
        1: f"sh {folder}/10-klipper.sh", 2: f"sh {folder}/99-opencreator-updater.sh",
        3: f"tail -f {folder}/10-klipper.sh", 4: f"sh {folder}/10-klipper.sh.bak",
        5: "grep 10-klipper.sh",
    }.items():  # fmt: skip
        world._process(pid, line.replace(" ", "\0") + "\0")
    for pid in (LOOP, UPDATER_LOOP):
        world._process(pid, "")
    assert world.printer._processes(world.s.start_loop) == [1]
    assert world.printer._processes(world.s.updater_loop) == [2]


def test_check_refuses_two_ace_configs_at_once(world, command):
    main = world.s.config / "printer.cfg"
    main.write_text(PRINTER_CFG + "[include ace/ace2k.cfg]\n")
    assert "Both ACE configs are switched on" in command(world, ACE2K).text


def test_check_refuses_two_aces_in_klipper(world, command):
    objects = world.objects
    world.objects = lambda: objects() | {"AFC_ACE2 ACE_2": objects()["AFC_ACE2 ACE_1"]}
    assert "More than one ACE is set up" in command(world, ACE2K).text


def test_check_refuses_when_it_cannot_read_whether_the_printer_moves(world, command):
    objects = world.objects
    world.objects = lambda: {k: v for k, v in objects().items() if k != "idle_timeout"}
    assert "can't read whether the printer is printing" in command(world, ACE2K).text


def test_check_refuses_a_klipper_that_is_about_to_start(world, command):
    """It isn't there yet, and nobody holds it."""
    world.printer._call = lambda path, post=False: {"klippy_state": "disconnected"}
    before = files(world)
    assert "Klipper is starting" in command(world, ACE2K).text and files(world) == before


def test_check_refuses_a_config_klipper_has_not_loaded(world, command):
    world.config.use(None)
    assert "Klipper wasn't restarted" in command(world, ACE2K).text


def test_check_refuses_ace2k_config_for_another_port(world, command):
    cfg = world.s.config / "ace/ace2k.cfg"
    cfg.write_text(cfg.read_text().replace("serial: /dev/ace2k", "serial: /dev/ttyACM1"))
    assert "expects /dev/ttyACM1" in command(world, ACE2K).text


def test_check_accepts_the_port_itself(world, command):
    cfg = world.s.config / "ace/ace2k.cfg"
    cfg.write_text(cfg.read_text().replace("serial: /dev/ace2k", "serial: /dev/ttyACM0"))
    command(world, ACE2K, "--dry-run")
    assert command.status == 0


@BOTH
def test_dry_run_changes_nothing(start, target, command):
    before, log = files(start), list(start.log)
    command(start, target, "--dry-run")
    assert command.status == 0 and command.questions == 0
    assert "What I will do" in command.text and "nothing was changed" in command.last
    assert files(start) == before and start.log == log


@BOTH
@pytest.mark.parametrize("answer", ["", "y", "no"])
def test_only_yes_starts(start, target, command, answer):
    before = files(start)
    command(start, target, answer=answer)
    assert command.status == 1 and command.questions == 1 and files(start) == before


@BOTH
def test_a_print_started_during_the_question(start, target, command):
    config = start.s.config / "printer.cfg"
    before = config.read_bytes()

    def answer():
        start.job = "printing"
        return "yes"

    command(start, target, answer=answer)
    assert command.last.startswith("STOPPED. A print is printing.")
    assert "flash" not in start.log and config.read_bytes() == before


@BOTH
@pytest.mark.parametrize("step", ["back_up", "check"])
def test_a_print_starts_at_the_last_moment(start, target, command, monkeypatch, step):
    """During the backup, or during the check after the question."""
    config = start.s.config / "printer.cfg"
    before, real, calls = config.read_bytes(), getattr(start.config, step).__func__, []

    def late(self, *args):
        calls.append(step)
        found = real(self, *args)
        if step == "back_up" or len(calls) == 2:
            start.job = "printing"
        return found

    monkeypatch.setattr(f"config.Config.{step}", late)
    command(start, target)
    assert command.last.startswith("STOPPED. A print is printing")
    assert "Nothing was changed. Next: run the same command again" in command.last
    assert start.log == start.log[:1] * len(start.log) and config.read_bytes() == before


@BOTH
def test_print_is_the_last_thing_asked_before_the_stop(start, target, command):
    """A print that starts during any other question would be killed."""
    asked, urlopen, kill = [], start.urlopen, start.kill

    def killed(pid, how):
        if pid == KLIPPY:
            asked.append("stop")
        kill(pid, how)

    start.printer._urlopen = lambda r, timeout: asked.append(r.full_url) or urlopen(r, timeout)
    start.printer._kill = killed
    command(start, target)
    before = asked[: asked.index("stop")]
    assert command.status == 0 and before[-1].endswith("query?print_stats&idle_timeout")
    assert "/server/info" in before[-3], "nothing about the ACE was asked after the backup"


@pytest.mark.parametrize("boards", [False, True])
@pytest.mark.parametrize(
    ("what", "value", "reason"),
    [("dryer_itself", "keeping", "dryer isn't off (keeping)"), ("filament", None, "lane 1")],
)
def test_the_ace_itself_has_the_last_word(world, command, monkeypatch, what, value, reason, boards):
    """What starts in Klipper's last moment isn't in Klipper's status yet."""
    main, stop = world.s.config / "printer.cfg", world.printer.stop
    before, world.stop_stops_boards = main.read_bytes(), boards

    def late():
        setattr(world, what, value or [True, False, False, False])
        stop()

    monkeypatch.setattr(world.printer, "stop", late)
    command(world, ACE2K)
    assert command.last.startswith("STOPPED.") and reason in command.last
    assert "Nothing was changed." in command.last and "switch the ACE off" not in command.last
    assert world.log == ["klipper: original", "klipper off", "klipper: original"]
    assert main.read_bytes() == before and world.state == "ready" and world.restarts == boards


def test_no_flash_when_the_ace_does_not_say_whether_it_dries(world, command, monkeypatch):
    monkeypatch.setattr(world, "status", lambda s, port: ([], "not known"))
    command(world, ACE2K)
    assert command.last.startswith("STOPPED. I can't read") and "flash" not in world.log
    assert world.klippy == ORIGINAL


def test_a_refusal_says_when_klipper_does_not_run(world, command):
    world.broken_for, world.dryer_itself = ORIGINAL, "keeping"
    command(world, ACE2K)
    assert "Nothing was changed. Klipper reports: Bad config." in command.last


def test_advice_when_the_original_firmware_stays(world, command):
    world.flash = "leaves the old one"
    command(world, ACE2K)
    assert command.last.endswith(
        "as before. Next: switch the ACE off and on (if it's hot, let it cool first), then run "
        "the same command again"
    )


@BOTH
def test_the_connection_changes_during_the_question(world2k, target, command):
    """The user agreed to something else."""
    world2k.optional, world2k.firmware = True, type(NEW)(ACE2K, "0.16.0")
    config = (world2k.s.config / "printer.cfg").read_bytes()

    def answer():
        world2k.firmware = LOADER
        return "yes"

    command(world2k, target, answer=answer)
    assert "Something changed since the question" in command.last and world2k.log == []
    assert (world2k.s.config / "printer.cfg").read_bytes() == config


def test_a_reason_of_two_lines_still_ends_in_one(world, command):
    def answer():
        world.s.image(ORIGINAL).file.write_text("x")
        return "yes"

    command(world, ACE2K, answer=answer)
    assert command.last.startswith("STOPPED. This file is damaged")
    assert "Copy it again. Nothing was changed. Next:" in command.last
    assert "cut short" not in command.text


@BOTH
def test_update_that_starts_during_the_question(start, target, command):
    config = start.s.config / "printer.cfg"
    before = config.read_bytes()

    def answer():
        start.updater = "opencreator_updater.py"
        start._show_processes()
        return "yes"

    command(start, target, answer=answer)
    assert command.last.startswith("STOPPED. OpenCreator is installing an update")
    assert "flash" not in start.log and config.read_bytes() == before
    assert not start.updater_paused


# --- failures, and the run after them --------------------------------------------------------
@BOTH
@pytest.mark.parametrize("how", FAILURES)
def test_failed_flash_then_again(start, target, command, how):
    old, scale = start.firmware, target == ORIGINAL and how != "leaves nothing"
    start.flash = how
    command(start, target)
    assert command.status == 1
    assert command.last.startswith("STOPPED.") and "Next: " in command.last
    assert start.state == "ready"
    if start.firmware == old:
        assert start.klippy == old.kind
        if scale:
            assert (start.s.config / "printer.cfg").read_text().endswith(SCALE)
    else:
        assert start.klippy == "no ACE"
        assert "The printer works without it" in command.last
        assert ("if it's hot, let it cool first" in command.last) == (start.firmware is None)

    start.flash = "works"
    if start.firmware is None:  # as told: the ACE off and on. Its loader waits
        start.firmware = LOADER
    command(start, target)
    assert command.status == 0
    assert start.firmware.kind == start.klippy == target


@BOTH
@pytest.mark.parametrize("why", ["warm", "dryer_itself"])
def test_ace2k_that_is_still_warm(world2k, target, command, why):
    """It refuses until it's cool. Without power its fans would stop."""
    world2k.firmware = type(NEW)(ACE2K, "0.16.0")
    setattr(world2k, why, "cooldown")
    command(world2k, target)
    assert command.last.endswith(
        "Next: leave the ACE switched on, wait 10 minutes, then run the same command again"
    )
    assert world2k.klippy == ACE2K and (world2k.s.config / "printer.cfg").read_text().endswith(
        SCALE
    )
    setattr(world2k, why, None)
    assert command(world2k, target).status == 0


@pytest.mark.parametrize("patched", [False, True], ids=["unpatched", "disconnect patch"])
@BOTH
def test_way_out_when_the_cable_route_never_works(world2k, target, command, patched):
    world2k.optional, world2k.flash = patched, "leaves the old one"
    world2k.firmware = type(NEW)(ACE2K, "0.16.0")
    command(world2k, target)
    assert "Next: type ACEK_RESTORE_STOCK in Fluidd's console" in command.last
    assert "switch the ACE off" not in command.last
    world2k.firmware, world2k.flash = LOADER, "works"  # as told
    assert world2k.state == ("ready" if patched else "error")
    assert command(world2k, target).status == 0 and world2k.klippy == target


def test_no_console_command_for_a_klipper_that_does_not_run(world2k, command):
    world2k.broken_for, world2k.flash = ACE2K, "leaves the old one"
    command(world2k, ORIGINAL)
    assert "ACEK" not in command.last and "switch the printer off and on, then" in command.last


@BOTH
def test_ace_comes_back_under_another_name(start, target, command, monkeypatch):
    run, asked = start.run, []

    def moved(*args, **kwargs):
        run(*args, **kwargs)
        (start.s.tty / "ttyACM0").rename(start.s.tty / "ttyACM1")

    monkeypatch.setattr(start, "run", moved)
    monkeypatch.setattr(start, "ask", lambda s, port, first: asked.append(port) or start.firmware)
    assert command(start, target).status == 0 and asked == ["/dev/ttyACM1"]


@BOTH
def test_flasher_crash_after_a_good_write_counts_as_done(start, target, command):
    start.flash = "crashes after the write"
    assert command(start, target).status == 0
    assert start.klippy == target


@BOTH
@pytest.mark.parametrize("step", ["back_up", "use"])
def test_config_step_breaks(start, target, command, step, monkeypatch):
    def broken(self, *args):
        raise OSError("disk")

    with monkeypatch.context() as m:
        m.setattr(f"config.Config.{step}", broken)
        command(start, target)
    assert command.status == 1 and "flash" not in start.log
    assert "disk" in command.text and "Next: " in command.last
    assert command(start, target).status == 0


@BOTH
def test_cut_after_the_flash(start, target, command, monkeypatch):
    """A power cut or a kill: Klipper starts with whatever config is there."""

    class Killed(BaseException):
        pass

    def cut(*args, **kwargs):
        start.run(*args, **kwargs)
        raise Killed

    from ace_firmware import check, work

    monkeypatch.setattr("flasher.run", cut)
    monkeypatch.setattr("flasher.status", start.status)
    monkeypatch.setattr("flasher.load", start.load)
    look = check(start.s, start.printer, start.config, target)
    log = start.s.work / "logs/20261224-run.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with pytest.raises(Killed):
        work(start.s, start.printer, start.config, look, target, log)
    assert start.klippy == "no ACE" and start.wrong == []
    start.board_stopped = False  # the reboot
    flashes = start.log.count("flash")
    command(start, target)
    assert command.status == 0 and start.klippy == target
    assert start.log.count("flash") == flashes, "the ACE had it already"
    assert "No flash this time" in command.text


def test_original_that_klipper_cannot_see(world, command):
    """As after a run that was cut short. The ACE itself says whether it dries."""
    world.config.use(None)
    world.kill(9_000_002, 15)
    world.dryer = "heating"
    assert "dryer isn't off" in command(world, ACE2K).last and world.klippy == "no ACE"
    world.dryer = "stop"
    assert command(world, ACE2K).status == 0


def test_back_when_klipper_does_not_start(world2k, command):
    """The way out when ace2k doesn't work for someone."""
    world2k.broken_for = ACE2K
    command(world2k, ORIGINAL)
    assert "LOOK FIRST" in command.text and command.status == 0
    assert world2k.klippy == ORIGINAL


def test_ace_fell_back_to_its_loader(world2k, command):
    world2k.firmware = LOADER
    assert world2k.state == "error"
    assert command(world2k, ACE2K).status == 0
    assert (world2k.s.config / "printer.cfg").read_text().endswith(SCALE)


@BOTH
def test_ace_missing_in_a_klipper_that_is_ready(world2k, command, target):
    """With the disconnect patch, Klipper is ready and keeps trying the port."""
    world2k.optional = True
    world2k.firmware = LOADER
    assert world2k.state == "ready"
    assert command(world2k, target).status == 0 and world2k.klippy == target


def test_loop_left_paused_by_someone_else(world, command):
    world.paused = True
    world.kill(9_000_002, 15)
    assert world.klippy is None
    command(world, ACE2K)
    assert command.status == 0 and world.klippy == ACE2K


def test_afc_state_of_loaded_lanes_survives_a_repair(world2k, command):
    state = world2k.s.config / "AFC/AFC.var.unit"
    state.write_text("lanes 1 and 2 loaded")
    world2k.firmware = LOADER
    command(world2k, ACE2K)
    assert state.read_text() == "lanes 1 and 2 loaded"


def test_calibration_warning_is_shown(world2k, command, monkeypatch):
    real = world2k.run

    def run(s, image, port, log, keep_open=()):
        real(s, image, port, log)
        log.write_text("WARNING: the calibration differs from x in pairs [1]\n")

    monkeypatch.setattr(world2k, "run", run)
    assert "calibration differs" in command(world2k, ORIGINAL).text


def test_calibration_survives_an_update_that_dropped_the_include(world2k, command):
    """OpenCreator's forced update: a new printer.cfg, with the old saved block."""
    main = world2k.s.config / "printer.cfg"
    newer = SCALE.replace("1.2877", "1.3000")
    world2k.config.back_up()  # an older one, with the older scale
    main.write_text(PRINTER_CFG.replace("[include ace/ace-2", "#[include ace/ace-2") + newer)
    world2k.klippy, world2k.broken_for = "no ACE", "no ACE"  # [ace2k] is saved, but not loaded
    command(world2k, ACE2K)
    assert command.status == 0 and main.read_text().endswith(newer)


def test_damaged_backup_stops_the_run(world, command, monkeypatch):
    monkeypatch.setattr("shutil.copy2", lambda file, folder: (folder / file.name).write_text("?"))
    command(world, ACE2K)
    assert "isn't the same" in command.last and world.log == ["klipper: original"]


def test_backup_is_on_the_disk_before_it_counts(world2k, monkeypatch):
    part = "0009-20261224-000000-from-ace2k.part"  # a power cut in a later backup
    (world2k.config.backups / part).mkdir()
    seen = []
    monkeypatch.setattr(
        "os.sync", lambda: seen.append([b.suffix for b in world2k.config.backups.glob("*k*")])
    )
    before = world2k.config._last(ORIGINAL)
    assert world2k.config._last(ACE2K) is None and before
    made = world2k.config.back_up()
    assert seen == [[".part", ".part"]]
    assert world2k.config._last(ACE2K) == made


def test_power_cut_leaves_the_old_or_the_new_file(world, monkeypatch):
    """The new text is on the disk before it takes the old file's place, in one step."""
    from pathlib import Path

    main, steps = world.s.config / "printer.cfg", []
    main.chmod(0o640)
    old = main.read_text()
    replace = Path.replace

    def fsync(handle):
        new = main.with_name("printer.cfg.new").read_text()
        steps.append(("on disk", main.read_text() == old, "#[include ace/ace-2" in new))

    def moved(self, target):
        steps.append("replaced")
        return replace(self, target)

    monkeypatch.setattr("os.fsync", fsync)
    monkeypatch.setattr("os.sync", lambda: steps.append("sync"))
    monkeypatch.setattr(Path, "replace", moved)
    world.config.use(None)
    assert steps == [("on disk", True, True), "replaced", "sync"]
    assert main.stat().st_mode & 0o777 == 0o640


# --- two at once -----------------------------------------------------------------------------
@BOTH
def test_two_at_once(start, target, command):
    other = background.lock(start.s.here)
    before = files(start)
    command(start, target)
    assert command.status == 1 and "open in another window" in command.text
    assert files(start) == before and other


# --- Klipper's side --------------------------------------------------------------------------
def test_klipper_that_ignores_the_stop(world):
    kill, asked = world.kill, []

    def stubborn(pid, how):
        asked.append(how)
        if how != signal.SIGTERM:
            kill(pid, how)

    world.printer._kill = stubborn
    with world.printer.hold():
        world.printer.stop()
        assert world.klippy is None
    assert signal.SIGKILL in asked and world.klippy == ORIGINAL


def test_only_one_firmware_restart(world):
    world.board_stopped = True
    real = world.urlopen

    def deaf(request, timeout):  # the restart is asked, but the board stays stopped
        answer = real(request, timeout)
        world.board_stopped = True
        return answer

    world.printer._urlopen = deaf
    with pytest.raises(PrinterError, match="as it is shutdown"):
        world.printer.wait_ready()
    assert world.restarts == 1


def test_old_error_stays_for_a_moment_after_the_firmware_restart(world):
    world.board_stopped = True
    real = world.urlopen

    def slow(request, timeout):
        answer = real(request, timeout)
        world.board_stopped = world.now < 5
        return answer

    world.printer._urlopen = slow
    world.printer.wait_ready()
    assert world.restarts == 1 and world.now >= 5


def test_ace_that_klipper_never_finds(world, command):
    objects = world.objects
    world.objects = lambda: (
        objects()
        if world.firmware == STOCK
        else {k: v for k, v in objects().items() if "2k" not in k}
    )
    command(world, ACE2K)
    assert command.last.startswith("STOPPED. The ACE has ace2k and its config is on. Klipper runs")
    assert "no connection to ace2k" in command.last and "original" in command.last


def test_saved_block_with_only_ace2k_in_it(world):
    main = world.s.config / "printer.cfg"
    world.config.use(ACE2K)
    text = main.read_text().replace("#*# [extruder]\n#*# pid_kp = 20\n", "")
    main.write_text(text + SCALE.removeprefix("#*#\n"))
    folder = world.config.back_up()
    world.config.use(None)
    assert "[ace2k]" not in main.read_text() and "scale" not in main.read_text()
    world.config.use(ACE2K)
    assert main.read_text().endswith("auto-generated.\n" + SCALE)
    assert folder.name.endswith("-from-ace2k")


def test_plan_keeps_another_original_version(world):
    """It doesn't name the version of the file, which isn't what the ACE keeps."""
    look = ace_firmware.Look("/dev/ttyACM1", Firmware(ORIGINAL, "V1.1.31"), by_klipper=False)
    text = ace_firmware.plan(world.s, look, ORIGINAL)
    assert "It keeps: the original firmware\n" in text and "Checked:" not in text
