# The dryer of an AFC_ACE2K unit: start and stop, how hot it may get, what the
# user should hear about it, and its row in Fluidd.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
from __future__ import annotations

import math
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Iterator, NamedTuple

from klippy.gcode import CommandError

from .ace2k_dryer import (
    ACTIVE,
    MODE_CODES,
    REPORT_S,
    DryerRefused,
    format_minutes,
)
from .ace2k_dryer_mode import PROFILES, family_temp
from .ace2k_link import OFFLINE, NoAnswerError, UnitOffline
from .AFC_ACE2K_moves import slot_of

if TYPE_CHECKING:
    from extras.AFC_lane import AFCLane
    from klippy.configfile import ConfigWrapper
    from klippy.gcode import GCodeCommand

    from .AFC_ACE2K import afcACE2K


# Kalico needs up to 5 s to notice that a link is dead. Until then ace2k still
# shows the last report from before
LINK_LOSS_S = 7.0
# So long after that, the ACE ends the cycle of a print by itself
PRINT_CYCLE_ENDS_S = 300.0
# So long a new spool may take to get its material, from its tag or the user,
# before it lowers the cycle of a print
TAG_WAIT_S = 120.0
# Empty for less than this is a sensor that flickers, not a new spool
SWAP_S = 3.0

REFUSED = {
    "busy": "its heater is still cooling down, or its fans were switched on by "
    "hand. Try again in a few minutes",
    "not_cool": "it is still too hot. Try again in a few minutes",
    "sensors": "a temperature sensor in the ACE gives no good reading",
    "no_mains": "the ACE gets no proper mains power",
    "measuring": "the ACE has only just got its mains power back, and checks "
    "it for a few seconds",
    "cutout": "its safety cutout has tripped. Switch the ACE off and on at its "
    "power",
    "shutdown": "Klipper was shut down. Run FIRMWARE_RESTART first",
}


class Cycle(NamedTuple):
    """A drying cycle. It runs to its end, with or without the printer. That
    of a print ends with the print instead."""

    target: int
    end: float
    of_print: bool = False


class Filament(NamedTuple):
    """What a lane has in the ACE, and how hot that may get."""

    temp: int
    slot: int
    material: str

    @property
    def lane(self) -> str:
        material = self.material or "an unknown material"
        return f"lane {self.slot + 1} holds {material}"

    @property
    def limit(self) -> str:
        known = tuple(name for name, _ in PROFILES)
        if self.material.strip().upper().startswith(known):
            return f"which can soften above {self.temp} C"
        return f"which is only known to be safe up to {self.temp} C"


class Dryer:
    """Starts and stops the ACE's dryer, and knows what it does.

    In Fluidd it is a "temperature_fan", which offers a target and shows
    temperature and humidity.

    The ACE's dryer heats with mains power, so this never says "off" on a
    guess. None in a field means "not known"."""

    def __init__(self, unit: afcACE2K, config: ConfigWrapper) -> None:
        self.unit = unit
        self.name = unit.name
        self.ace = unit.ace
        self.settings = unit.settings
        self.logger = unit.logger
        self.reactor = unit.reactor
        # ace2k dries at what the most delicate filament in the ACE stands
        self.mode = unit.ace.dryer_mode
        self.mode.set_material_source(self._material)
        self.mode.max_temp = self.settings.max_dryer_temperature
        self.always = False  # a print dries whatever the humidity
        # The cycle that runs as far as we know. ace2k forgets it when the
        # link drops, but the ACE goes on.
        self.cycle: Cycle | None = None
        self._trust_report_at = 0.0
        self._empty_since: dict[int, float] = {}  # slot: when that began
        self._empty_at: dict[int, float] = {}  # slot: when it was last empty
        # What the user has been told
        self._told_target = 0
        self._told_hot: set[int] = set()  # slots
        self._told_fault: str | None = None
        self._told_refused: Exception | None = None
        self.object_name = f"temperature_fan {self.name}"
        unit.printer.add_object(self.object_name, self)
        # Fluidd takes a target only within the limits of a config section
        limits = {
            "min_temp": 0.0,
            "max_temp": float(self.settings.max_dryer_temperature),
        }
        for option, value in limits.items():
            section = self.object_name.lower()
            config.access_tracking[(section, option)] = value
        unit.gcode.register_mux_command(
            "SET_TEMPERATURE_FAN_TARGET",
            "TEMPERATURE_FAN",
            self.name,
            self.cmd_SET_TARGET,
            desc=self.cmd_SET_TARGET_help,
        )

    def read(self) -> dict[str, Any]:
        """What is known now. Without a cycle, target and minutes are 0."""
        ace = self.ace.get_status(0.0)
        report = ace["dryer"]
        now = self.reactor.monotonic()
        for slot, lane in enumerate(ace["lanes"]):
            if lane["insert"]:
                self._empty_since.pop(slot, None)
            elif lane["insert"] is False:
                since = self._empty_since.setdefault(slot, now)
                if now - since >= SWAP_S:
                    self._empty_at[slot] = now
        if report["state"] is not None and now >= self._trust_report_at:
            self.cycle = None
            if report["state"] in ACTIVE:
                # The ACE counts whole minutes, without the one that runs
                minutes = report["remaining"] + 1
                self.cycle = Cycle(
                    report["target"],
                    now + minutes * 60.0,
                    bool(report["bound"]),
                )
        elif self.cycle and now >= self.cycle.end:
            self.cycle = None

        if self.cycle:
            target = self.cycle.target
            # Rounded first, or a sum that isn't exact adds a minute
            minutes = math.ceil(round((self.cycle.end - now) / 60.0, 3))
        else:
            target = minutes = None if report["state"] is None else 0
        valid = "chamber" in ace["env_valid"]
        return {
            "temperature": ace["chamber"] if valid else None,
            "humidity": ace["humidity"],
            "dryer": {"target": target, "minutes_left": minutes},
        }

    def get_status(self, eventtime: float | None = None) -> dict[str, Any]:
        now = self.read()
        target = now["dryer"]["target"]
        fans = self.ace.get_status(0.0)["dryer"]["fans"] or {}
        # The fans also run without a cycle, until the heater is cool
        running = bool(target) or any(fans.values())
        return {
            "temperature": now["temperature"],
            "humidity": now["humidity"],
            "target": target,
            "speed": None if target is None else float(running),
        }

    # How hot it may get

    def _lane(self, slot: int) -> AFCLane | None:
        lanes = self.unit.lanes.values()
        return next((x for x in lanes if slot_of(x) == slot), None)

    def _material(self, slot: int) -> str:
        """For ace2k. A new spool doesn't lower the cycle of a print before its
        tag had time to be read: it counts as the most delicate other one."""
        if self.cycle and self.cycle.of_print and self._is_new(slot):
            others = [x for x in self._filaments() if not self._is_new(x.slot)]
            return min(others).material if others else ""
        return self._known(slot)

    def _is_new(self, slot: int) -> bool:
        """Whether its material isn't known yet, but may be in a moment."""
        empty_at = self._empty_at.get(slot)
        if empty_at is None or self._known(slot):
            return False
        return self.reactor.monotonic() < empty_at + TAG_WAIT_S

    def _known(self, slot: int) -> str:
        """What AFC knows of the filament in a slot. "" is "not known", where
        None would make ace2k go by a tag from before."""
        lane = self._lane(slot)
        if lane is None or lane.name in self.unit.old_piece:
            return ""  # AFC still has the old filament, in the head
        return lane.material or ""

    def _filaments(self) -> list[Filament]:
        lanes = self.ace.get_status(0.0)["lanes"]
        held = [
            (slot, self._known(slot))
            for slot, lane in enumerate(lanes)
            if lane["insert"]
        ]
        return [Filament(family_temp(name), slot, name) for slot, name in held]

    def safe_temp(self) -> tuple[int, str]:
        """The highest temperature for all that is in the ACE, and why. A new
        spool counts at once here."""
        temps = [x.temp for x in self._filaments()]
        temp = min(temps, default=family_temp(None))
        temp = min(temp, self.mode.max_temp)
        return temp, self._why(temp)

    def _why(self, temp: int) -> str:
        filaments = self._filaments()
        if not filaments:
            return "no lane has filament"
        for filament in filaments:
            if filament.temp == temp:
                return filament.lane
        if temp == self.mode.max_temp:
            return "ace2k.cfg sets this limit (max_dryer_temperature)"
        return "a lane held a more delicate material"

    def waits_for(self) -> list[int]:
        """The lanes whose new spool doesn't count yet for this cycle."""
        if not self.cycle or self.cycle.target <= self.safe_temp()[0]:
            return []
        return [x.slot + 1 for x in self._filaments() if self._is_new(x.slot)]

    # What the user should hear

    def check(self) -> None:
        """Once a second, after a read(): tell what nobody has asked for."""
        fault = self.ace.dryer.status()["fault"]
        if fault and fault != self._told_fault:
            self.logger.warning(f"{self.name}: {self.fault()}.")
        self._told_fault = fault
        watch = self.mode.print_watch
        if self.always and watch.in_print:
            watch.restart_due = True  # ace2k starts it without the humidity
        if watch.refused and watch.refused is not self._told_refused:
            self.logger.warning(
                f"{self.name}: it doesn't dry in this print yet, because "
                f"{self.why_refused()}. It tries again in 30 minutes."
            )
        self._told_refused = watch.refused
        if self.cycle is None:
            self._told_target = 0
            self._told_hot = set()
        elif not self.cycle.of_print:
            self._warn_too_hot(self.cycle.target)
        elif watch.in_print and self.cycle.target != self._told_target:
            target = self.cycle.target
            why = self._why(target)
            if self._told_target:  # it only ever drops
                text = (
                    f"now drying at {target} C, because {why}. It stays there "
                    "for this print."
                )
            elif self.always:
                text = (
                    f"drying at {target} C until the print ends, because "
                    f"{why}. To stop it, run ACE_DRYER."
                )
            else:
                text = (
                    f"drying at {target} C while it prints: the humidity is "
                    f"{self.mode.status()['rh']}%, and {why}. To stop it, run "
                    "ACE_DRYER."
                )
            self._told_target = target
            self.logger.info(f"{self.name}: {text}")

    def _warn_too_hot(self, target: int) -> None:
        """The user chose this target, so it stays."""
        if not self.unit.afc.prep_done:
            return  # AFC doesn't know its materials yet
        hot = set()
        for filament in self._filaments():
            lane = self._lane(filament.slot)
            if lane and lane.name in self.unit.inserts.running:
                continue  # its tag isn't read yet
            if filament.temp < target:
                hot.add(filament.slot)
                if filament.slot not in self._told_hot:
                    self.logger.warning(
                        f"{self.name}: {filament.lane}, {filament.limit}. The "
                        f"dryer stays at {target} C."
                    )
        self._told_hot = hot

    def link_lost(self) -> None:
        dryer = self.read()["dryer"]
        if not dryer["target"]:
            return
        text = f"{self.name}: the ACE was drying at {dryer['target']} C. "
        if self.cycle.of_print:
            text += "It stops by itself after 5 minutes without the printer."
            end = self.reactor.monotonic() + PRINT_CYCLE_ENDS_S
            self.cycle = self.cycle._replace(end=end)
        else:
            text += (
                "If it still has power, it goes on without the printer, for "
                f"up to {dryer['minutes_left']} more minutes. The printer "
                "can't see whether it does. To be sure that it stops, switch "
                "the ACE off at its power."
            )
        self.logger.warning(text)

    # Start and stop

    cmd_SET_TARGET_help = "Dry at TARGET degrees C. 0 stops the drying"

    def cmd_SET_TARGET(self, gcmd: GCodeCommand) -> None:
        target = round(gcmd.get_float("TARGET", 0.0, minval=0.0))
        limit = self.settings.max_dryer_temperature
        if target > limit:
            raise gcmd.error(f"{self.name}: dries at {limit} C at most")
        with self.plain_errors():
            if target:
                self.start(target, self.settings.dryer_duration, gcmd)
            else:
                self.stop(gcmd)

    @contextmanager
    def plain_errors(self) -> Iterator[None]:
        try:
            yield
        except (DryerRefused, ValueError, RuntimeError) as e:
            raise CommandError(f"{self.name}: {self._plain(e)}.") from None

    def _plain(self, e: Exception) -> str:
        """Why the ACE didn't do something, for the user."""
        if isinstance(e, DryerRefused):
            if e.reason == "faulted":
                return self.fault()
            return REFUSED.get(e.reason, e.reason)
        if isinstance(e, UnitOffline):
            return (
                f"{OFFLINE}. If you started the drying yourself, it goes on: "
                "only switching the ACE off at its power stops it"
            )
        if isinstance(e, NoAnswerError):
            return (
                "there was no answer from the ACE, so it may have done it or "
                "not. Look again in a few seconds"
            )
        return str(e)

    def fault(self, where: str = " in ACE_DRYER") -> str:
        fault = self.ace.dryer.status()["fault"]
        text = "the dryer has stopped because of a fault"
        if fault:
            text += f" ({fault.replace('_', ' ')})"
        if fault == "lid":
            text += ". Check that the lid of the ACE is closed"
        return f"{text}. When it is cool, select Clear the fault{where}"

    def why_refused(self) -> str:
        """Why ace2k couldn't start the cycle of this print."""
        refused = self.mode.print_watch.refused
        if isinstance(refused, DryerRefused):
            return self._plain(refused)
        return "the ACE didn't answer"

    def start(self, target: int, minutes: int, gcmd: GCodeCommand) -> None:
        """Start a cycle, or give the one that runs this target and time."""
        self.ace.link.check()
        self._told_hot = set()
        try:
            self.ace.dryer.start(target, minutes)
        except RuntimeError:  # no answer: it may have started
            self._expect(target, minutes)
            raise
        self._expect(target, minutes)
        watch = self.mode.print_watch
        if watch.ours:  # it was the print's. ace2k itself sees that 10 s late
            watch.ours, watch.blocked = False, True
        gcmd.respond_info(
            f"{self.name}: drying at {target} C for {format_minutes(minutes)}. "
            "It goes on to the end even without USB or with the printer off, "
            "so don't leave it alone."
        )

    def stop(self, gcmd: GCodeCommand) -> None:
        dried = self.read()["dryer"]["target"] != 0  # or it isn't known
        self._not_in_this_print()
        self.ace.dryer.stop()
        if dried:
            self._expect(0, 0)
        would = self.unit.function.in_print() and self.while_printing
        if dried:
            text = "drying stopped" + " for this print" * would
            text += ". The fans run until the heater is cool."
        else:
            text = "it wasn't drying" + ", and it won't in this print" * would
            text += "."
        gcmd.respond_info(f"{self.name}: {text}")

    def humidity_chosen(self) -> None:
        """In a print, "always" starts at once, even after a stop."""
        watch = self.mode.print_watch
        watch.restart_due = False
        if self.always:
            watch.blocked = False
            watch.next_try = 0.0

    def _not_in_this_print(self) -> None:
        """ace2k starts no cycle until the print ends. By itself it does so only
        for a stop of its own cycle, and it sees a print up to 5 s late."""
        watch = self.mode.print_watch
        watch.in_print = watch.in_print or self.unit.function.in_print()
        watch.blocked = True

    @property
    def while_printing(self) -> bool:
        return self.mode.status()["mode"] == "print"

    def dry_while_printing(self, on: bool) -> None:
        name = "print" if on else "manual"
        self.mode.set_mode(name)
        # The ACE has taken it, but its next report is up to 5 s away. Until
        # then ace2k would start a cycle by the old mode, and the box show it
        if self.mode.state:
            self.mode.state = dict(self.mode.state, mode=MODE_CODES[name])
        if not on and self.cycle and self.cycle.of_print:
            self._not_in_this_print()  # the ACE has ended it
            self._expect(0, 0)

    def _expect(self, target: int, minutes: int) -> None:
        """Go by what was asked for until a report can show it."""
        now = self.reactor.monotonic()
        self.cycle = Cycle(target, now + minutes * 60.0) if target else None
        self._trust_report_at = now + REPORT_S + LINK_LOSS_S
