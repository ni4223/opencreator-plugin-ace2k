"""The printer: what Klipper reports, and stopping, starting and waiting for it."""

import contextlib
import json
import os
import signal
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from settings import ACE2K, ORIGINAL, Firmware

STOP_LIMIT_S = 20
READY_LIMIT_S = 180
ACE_LIMIT_S = 60
# A board still stopped from before. Only a FIRMWARE_RESTART clears it
BOARD_STOPPED = "as it is shutdown"
ACE_USB_ID = ("1a86", "55d3")


class PrinterError(Exception):
    """Klipper could not be stopped, started or asked."""


@dataclass
class Ace:
    """The ACE as Klipper sees it."""

    firmware: Firmware
    connected: bool
    lanes_empty: list = field(default_factory=list)  # True, False, or None: not known
    dryer: str = ""  # "" is off
    in_head: str = ""  # a head that holds filament from the ACE
    late: bool = False  # connected after Klipper's start: AFC has no lanes until the next one


class Printer:
    def __init__(self, settings, kill=os.kill, urlopen=urllib.request.urlopen, clock=time):
        self.s, self._kill, self._urlopen, self.clock = settings, kill, urlopen, clock

    # --- Moonraker ---------------------------------------------------------------------------
    def _call(self, path, post=False):
        request = urllib.request.Request(self.s.moonraker + path, data=b"" if post else None)
        try:
            with self._urlopen(request, timeout=10) as answer:
                return json.load(answer).get("result")
        except (OSError, ValueError, AttributeError):
            return None

    def state(self):
        """Klipper's state: ready, startup, error, shutdown, disconnected. None: no Moonraker."""
        return (self._call("/server/info") or {}).get("klippy_state")

    def message(self):
        return (self._call("/printer/info") or {}).get("state_message") or "no reason given"

    def objects(self, *names):
        """The status of every Klipper object whose name starts with one of names."""
        listed = (self._call("/printer/objects/list") or {}).get("objects") or []
        wanted = [o for o in listed if any(o == n or o.startswith(n + " ") for n in names)]
        if not wanted:
            return {}
        query = "&".join(urllib.parse.quote(o) for o in wanted)
        return (self._call("/printer/objects/query?" + query) or {}).get("status") or {}

    def busy(self):
        """Why the printer must be left alone, or None. Only for a Klipper that is ready."""
        seen = self.objects("print_stats", "idle_timeout")
        job = seen.get("print_stats", {}).get("state")
        if job in ("printing", "paused"):
            return f"A print is {job}."
        if job is None or "idle_timeout" not in seen:
            return "I can't read whether the printer is printing."
        if seen["idle_timeout"].get("state") == "Printing":
            return "The printer is moving or running a command."
        return None

    def ace(self):
        """The ACE as Klipper sees it, or None when Klipper isn't set up for one."""
        seen = self.objects("ace2k", "AFC_ACE2", "AFC_ACE2K")
        new = seen.pop("ace2k", None)
        drivers = {name: status for name, status in seen.items() if name.startswith("AFC_")}
        if new is None and not drivers:
            return None
        units = {name.split(" ", 1)[1] for name in drivers}
        if new is None:
            ace = self._original(drivers)
        else:
            ace = self._ace2k(new, next(iter(drivers.values()), {}))
        for lane in self.objects("AFC_lane").values():
            if lane.get("tool_loaded") and str(lane.get("unit", "")).split(":")[0] in units:
                ace.in_head = lane["extruder"]
        return ace

    @staticmethod
    def _ace2k(status, driver):
        insert = [lane.get("insert") for lane in status.get("lanes", [])]
        dryer = (status.get("dryer") or {}).get("state") or "not known"
        version = status.get("version")
        connected = bool(version) and status.get("connected", True)
        lanes_work = bool(driver.get("ace_connected"))
        return Ace(
            Firmware(ACE2K, version or "?"),
            connected and lanes_work,
            [None if i is None else not i for i in insert],
            "" if dryer == "idle" else dryer,
            late=connected and not lanes_work,
        )

    @staticmethod
    def _original(units):
        if len(units) > 1:
            raise PrinterError("More than one ACE is set up. This command handles one.")
        status = next(iter(units.values()))
        fresh = status.get("ace_connected") and not status.get("ace_status_stale")
        dryer = status.get("ace_dryer") or "not known"
        return Ace(
            Firmware(ORIGINAL, "?"),
            bool(fresh),
            # Just after a start the status is "": not known yet
            [slot["status"] == "empty" if slot.get("status") else None
             for slot in status.get("ace_slots", [])],
            "" if dryer == "stop" else dryer,
        )  # fmt: skip

    # --- the USB port ------------------------------------------------------------------------
    def ports(self):
        """The ports with the ACE's USB adapter."""
        found = []
        for tty in sorted(self.s.tty.glob("ttyACM*")):
            usb = tty.resolve() / "device" / ".."
            with contextlib.suppress(OSError):
                ids = tuple((usb / f).read_text().strip() for f in ("idVendor", "idProduct"))
                if ids == ACE_USB_ID:
                    found.append(str(self.s.dev / tty.name))
        return found

    # --- processes ---------------------------------------------------------------------------
    def _processes(self, name):
        """The ids of the processes that run the script called name."""
        found = []
        for folder in self.s.proc.glob("[0-9]*"):
            with contextlib.suppress(OSError):
                words = (folder / "cmdline").read_bytes().decode(errors="replace").split("\0")
                program = os.path.basename(words[0])
                if program.startswith(("sh", "ash", "bash", "busybox", "python")) and any(
                    os.path.basename(w) == name for w in words[1:3]
                ):
                    found.append(int(folder.name))
        return found

    def _loop(self):
        """The id of the loop that starts Klipper again whenever it ends."""
        found = self._processes(self.s.start_loop)
        if len(found) != 1:
            raise PrinterError(f"Klipper's start loop: expected 1 process, found {len(found)}.")
        return found[0]

    def held(self):
        """True when the start loop is paused, so Klipper can't come up."""
        try:
            stat = (self.s.proc / str(self._loop()) / "stat").read_text()
        except OSError:
            return False
        return stat.rpartition(")")[2].split()[0] == "T"

    def updating(self):
        """Whether OpenCreator's updater runs: it writes the config and flashes the boards."""
        return any(self._processes(name) for name in self.s.updaters)

    @contextlib.contextmanager
    def hold(self):
        """Keep Klipper and OpenCreator's updater from starting inside this block.

        What runs already goes on. A small shell waits for our end of a pipe to close, and then
        lets the loops run again. So they are released however this program ends, even when it is
        killed. The block gets that end of the pipe: a child that has it too holds them longer.
        """
        loops = [self._loop(), *self._processes(self.s.updater_loop)]
        watchdog = subprocess.Popen(
            ["sh", "-c", 'read x; kill -CONT "$@"', "sh", *map(str, loops)],
            stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
        )  # fmt: skip
        try:
            self._signal(loops, signal.SIGSTOP)
            yield watchdog.stdin.fileno()
        finally:
            self._signal(loops, signal.SIGCONT)
            watchdog.stdin.close()
            watchdog.wait()

    def _signal(self, pids, how):
        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                self._kill(pid, how)

    def stop(self):
        """End Klipper and wait until it is gone. Only inside hold()."""
        for how in (signal.SIGTERM, signal.SIGKILL):
            self._signal(self._processes("klippy.py"), how)
            if self._wait(STOP_LIMIT_S, lambda: not self._processes("klippy.py")):
                return
        raise PrinterError("Klipper doesn't stop.")

    def wait_ready(self):
        """Wait until Klipper is ready, with one FIRMWARE_RESTART if a board needs it."""
        restarted_at = None
        deadline = self.clock.monotonic() + READY_LIMIT_S
        state = None
        while self.clock.monotonic() < deadline:
            state = self.state()
            if state == "ready":
                return
            if state in ("error", "shutdown"):
                message = self.message()
                if restarted_at is None and BOARD_STOPPED in message:
                    self._call("/printer/firmware_restart", post=True)
                    restarted_at = self.clock.monotonic()
                # The old error stays visible for a moment after the restart was asked
                elif restarted_at is None or self.clock.monotonic() > restarted_at + 20:
                    # Its other lines are general advice that doesn't fit here
                    first = message.splitlines()[0].rstrip(".")
                    raise PrinterError(f"Klipper reports: {first}.")
            self.clock.sleep(1)
        raise PrinterError(f"Klipper isn't ready after {READY_LIMIT_S} s (state: {state}).")

    def wait_ace(self, firmware):
        """Wait until Klipper talks to the ACE on firmware. False when it doesn't."""

        def there():
            ace = self.ace()
            return bool(ace and ace.connected and ace.firmware.kind == firmware.kind)

        return self._wait(ACE_LIMIT_S, there)

    def _wait(self, seconds, done):
        deadline = self.clock.monotonic() + seconds
        while not done():
            if self.clock.monotonic() > deadline:
                return False
            self.clock.sleep(0.5)
        return True
