"""A fake printer with an ACE: Klipper and its start loop, Moonraker, /proc, and the flasher."""

import io
import json
import signal
import sys
import urllib.error
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "oc-ace-firmware"))

from config import Config  # noqa: E402
from printer import Printer  # noqa: E402
from settings import ACE2K, ORIGINAL, RECOVERY, Firmware, Image, Settings  # noqa: E402

LOOP, KLIPPY, UPDATER_LOOP, UPDATER = range(9_000_001, 9_000_005)  # above every real process id
SCRIPTS = "/usr/data/opencreator/startup/scripts"  # read on the printer, with the double slash
STOCK = Firmware(ORIGINAL, "V1.1.31")
NEW = Firmware(ACE2K, "0.17.1")
LOADER = Firmware(RECOVERY, "V1.0.3")
SAVED = (
    "#*# <---------------------- SAVE_CONFIG ---------------------->\n"
    "#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n"
    "#*#\n#*# [extruder]\n#*# pid_kp = 20\n"
)
SCALE = "#*#\n#*# [ace2k]\n#*# lane1_encoder_scale = 1.2877\n"
PRINTER_CFG = (
    "[include printer.override.cfg]\n[include printer.base.cfg]\n#[include ace/ace-pro.cfg]\n"
    "[include ace/ace-2-pro.cfg]\n\n"
    "[tmc2209 extruder]\nrun_current: 0.70\n[include custom/klipper/*.cfg]\n"
    "[include plugins/*.cfg]\n\n" + SAVED
)
EMPTY_LANES = json.dumps({"ACE_1": "empty lanes"})
SUM = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"  # of b"abc"


@dataclass(frozen=True)
class FakeSettings(Settings):
    flasher_sha256: str = SUM
    min_free_mb: int = 1

    def image(self, kind):
        real = super().image(kind)
        file = self.data / "new.bin" if kind == ACE2K else self.config / "ace_firmware/AFC.bin"
        return Image(real.firmware, file, SUM)


class World:
    def __init__(self, tmp, firmware=STOCK):
        self.s = s = FakeSettings(
            here=tmp / "here", data=tmp / "here", work=tmp / "work", config=tmp / "config",
            klippy=tmp / "klippy", proc=tmp / "proc", tty=tmp / "tty", dev=Path("/dev"),
        )  # fmt: skip
        for folder in (s.here, s.config / "ace", s.config / "AFC", s.config / "ace_firmware",
                       s.config / "custom/klipper", s.config / "plugins", s.klippy / "plugins",
                       s.proc):  # fmt: skip
            folder.mkdir(parents=True)
        for file in (s.flasher, s.image(ACE2K).file, s.image(ORIGINAL).file):
            file.write_bytes(b"abc")
        for name in s.new_modules:
            (s.klippy / "plugins" / name).parent.mkdir(exist_ok=True)
            (s.klippy / "plugins" / name).write_text("")
        (s.config / "printer.cfg").write_text(PRINTER_CFG)
        (s.config / "printer.base.cfg").write_text("[printer]\n")
        (s.config / "printer.override.cfg").write_text("")
        (s.config / "ace/ace-2-pro.cfg").write_text("[AFC_ACE2 ACE_1]\n[AFC_lane lane1]\n")
        (s.config / "ace/ace2k.cfg").write_text((ROOT / "config/ace2k.cfg").read_text())
        (s.config / s.macros).write_text("[gcode_macro TOOL_LOAD]\n")
        (s.config / s.plugin_include).symlink_to(ROOT / "config/switch.cfg")
        (s.config / "AFC/AFC.var.unit").write_text(EMPTY_LANES)
        self.add_port("ttyACM0")

        self.firmware = firmware
        self.config = Config(s)
        self.printer = Printer(s, kill=self.kill, urlopen=self.urlopen, clock=self)
        self.now = 0.0
        self.paused = False
        self.board_stopped = False  # Klipper's own board waits for a FIRMWARE_RESTART
        self.stop_stops_boards = False
        self.updater = ""  # the updater that runs now
        self.updater_paused = False
        self.port_in_use = False
        self.restarts = 0
        self.broken_for = None  # the config that Klipper doesn't start with
        self.error = "Bad config"
        self.optional = False  # Klipper is ready without the ACE (the disconnect patch)
        self.moonraker = True
        self.job, self.idle = "standby", "Idle"
        self.filament = [False] * 4
        self.slot_status = "empty"  # of an empty slot
        self.in_head = False
        self.connected = True  # whether Klipper reaches an ACE that fits its config
        self.late = False  # the ACE connected after Klipper's start: its driver has no lanes
        self.dryer = "stop"  # as Klipper reports it
        self.dryer_itself = None  # as the ACE itself says, when that's something else
        self.warm = False  # ace2k's fans must run: it reports its dryer as idle, but doesn't leave
        self.flash = "works"
        self.loaded = False  # the flasher's modules
        self.asked = 0
        self.log = []  # what happened, in order
        self.wrong = []  # what must never happen
        self.klippy = None  # the config Klipper runs with; None: Klipper is off
        self.start_klippy()
        self._show_processes()

    def add_port(self, name):
        usb = self.s.tty.parent / f"usb-{name}"
        (usb / "interface").mkdir(parents=True)
        (usb / "idVendor").write_text("1a86\n")
        (usb / "idProduct").write_text("55d3\n")
        (self.s.tty / name).mkdir(parents=True)
        (self.s.tty / name / "device").symlink_to(usb / "interface")

    # --- the clock
    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    # --- processes
    def start_klippy(self):
        mode = self.config.active()
        kind = self.firmware and self.firmware.kind
        if mode and kind != mode:
            self.wrong.append(f"Klipper started with the config of {mode} on {kind}")
        text = (self.s.config / "printer.cfg").read_text()
        if mode != ACE2K and "#*# [ace2k]" in text:
            self.wrong.append("Klipper started with a saved [ace2k] and no ACE config")
        self.klippy = mode or "no ACE"
        self.log.append(f"klipper: {self.klippy}")

    def kill(self, pid, how):
        if pid == LOOP:
            self.paused = how == signal.SIGSTOP
        elif pid == UPDATER_LOOP:
            self.updater_paused = how == signal.SIGSTOP
        elif self.klippy is None:
            raise ProcessLookupError
        else:
            if "printing" in (self.job, self.idle.lower()):
                self.wrong.append("Klipper was stopped in a print")
            self.board_stopped |= self.stop_stops_boards
            self.klippy = None
            self.log.append("klipper off")
        if self.klippy is None and not self.paused:
            self.start_klippy()
        self._show_processes()

    def _show_processes(self):
        state = "T" if self.paused else "S"
        self._process(LOOP, f"sh\0{SCRIPTS}//{self.s.start_loop}\0", state)
        self._process(UPDATER_LOOP, f"sh\0{SCRIPTS}//{self.s.updater_loop}\0")
        self._process(UPDATER, f"python3\0/startup/{self.updater}\0soc\0--tick\0")
        self._process(KLIPPY, "python\0/klippy/klippy.py\0/printer.cfg\0" if self.klippy else "")

    def _process(self, pid, cmdline, state="S"):
        folder = self.s.proc / str(pid)
        folder.mkdir(exist_ok=True)
        (folder / "cmdline").write_text(cmdline)
        (folder / "stat").write_text(f"{pid} (a) b) {state} 1 1")

    # --- Moonraker
    @property
    def state(self):
        if self.klippy is None:
            return "disconnected"
        fits = self.klippy != ACE2K or self.optional or self.firmware.kind == ACE2K
        return (
            "ready"
            if fits and not self.board_stopped and self.klippy != self.broken_for
            else "error"
        )

    def urlopen(self, request, timeout):
        if not self.moonraker:
            raise urllib.error.URLError("refused")
        url = urllib.parse.urlsplit(request.full_url)
        if url.path == "/server/info":
            answer = {"klippy_state": self.state}
        elif url.path == "/printer/info":
            why = "Can not update MCU 'mcu' config as it is shutdown"
            why = why if self.board_stopped else self.error
            advice = "\nOnce the underlying issue is corrected, use the RESTART command\nHalted"
            answer = {"state_message": why + advice}
        elif url.path == "/printer/firmware_restart":
            assert request.get_method() == "POST"
            self.restarts += 1
            self.board_stopped = False
            answer = "ok"
        elif url.path == "/printer/objects/list":
            answer = {"objects": list(self.objects())}
        else:
            names = [urllib.parse.unquote(q) for q in url.query.split("&")]
            answer = {"status": {n: self.objects()[n] for n in names}}
        return io.BytesIO(json.dumps({"result": answer}).encode())

    def objects(self):
        found = {"print_stats": {"state": self.job}, "idle_timeout": {"state": self.idle}}
        fits = self.firmware is not None and self.firmware.kind == self.klippy
        connected = fits and self.connected
        if self.klippy == ORIGINAL:
            slots = [{"status": "ready" if f else self.slot_status} for f in self.filament]
            found["AFC_ACE2 ACE_1"] = {
                "ace_connected": connected, "ace_status_stale": False, "ace_slots": slots,
                "ace_dryer": self.dryer,
            }  # fmt: skip
        if self.klippy == ACE2K:
            found["AFC_ACE2K ACE_1"] = {"ace_connected": connected and not self.late}
            found["ace2k"] = {
                "connected": connected, "version": self.firmware.version if connected else None,
                "lanes": [{"insert": f} for f in self.filament],
                "dryer": {"state": "idle" if self.dryer == "stop" else self.dryer},
            }  # fmt: skip
        if self.klippy in (ORIGINAL, ACE2K) and not self.late:
            found["AFC_lane lane1"] = {"unit": "ACE_1", "tool_loaded": False}
            found["AFC_lane lane3"] = {
                "unit": "ACE_1:3", "tool_loaded": self.in_head, "extruder": "extruder2",
            }  # fmt: skip
        return found

    # --- the flasher
    def run(self, s, image, port, log, keep_open=()):
        """The real one's behaviour, as far as this command can see it."""
        self.log.append("flash")
        old, dries = self.firmware, (self.dryer_itself or self.dryer) != "stop"
        if dries and old.kind == ORIGINAL:
            self.wrong.append("flashed while the dryer was on")
        if self.config.active():
            self.wrong.append("flashed with an ACE config on: a power cut now would leave it")
        if self.klippy or not self.paused or not self.updater_paused:
            self.wrong.append("flashed while Klipper or the updater could use the ACE or config")
        log.write_text("Unit on /dev/ttyACM0\nthe flasher's reason\n")
        if old.kind == ACE2K and (dries or self.warm):
            log.write_text("The unit on /dev/ttyACM0 refused to enter recovery: a lane moves, or\n")
            return
        if self.flash == "breaks":
            raise OSError("cannot start")
        if self.flash == "refuses":
            return
        self.firmware = {
            "works": image.firmware,
            "crashes after the write": image.firmware,
            "leaves the loader": LOADER,
            "leaves the old one": old,
            "leaves nothing": None,
        }[self.flash]

    def load(self, pyz):
        self.loaded = True

    def ask(self, s, port, first=ORIGINAL):
        assert port == "/dev/ttyACM0"
        self.asked += 1
        if not self.loaded:
            self.wrong.append("asked before the flasher was loaded")
        if self.klippy == ACE2K:
            self.wrong.append("asked on a port that Klipper uses")
        return self.firmware

    def status(self, s, port):
        if self.klippy or not self.paused:
            self.wrong.append("asked for the dryer while Klipper could still start it")
        dryer = self.dryer_itself or self.dryer
        return [not full for full in self.filament], "" if dryer == "stop" else dryer
