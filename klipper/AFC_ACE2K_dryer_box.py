# ACE_DRYER of an AFC_ACE2K unit: the boxes to dry now, or while printing.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from extras.AFC_respond import AFCprompt
from klippy.gcode import CommandError

from .ace2k_dryer import TARGET_MIN_C, format_minutes
from .ace2k_dryer_mode import LIMIT_DEFAULT

if TYPE_CHECKING:
    from klippy.configfile import ConfigWrapper
    from klippy.gcode import GCodeCommand

    from .AFC_ACE2K import afcACE2K

COMMAND = "_ACE_DRYER"
MACRO = "gcode_macro ACE_DRYER"  # Fluidd lists only macros
SAVED_HUMIDITY = "ace_dryer_humidity"  # in Klipper's [save_variables]
LOWEST, HIGHEST = 5, 95  # percent, that the ACE takes
ALWAYS = 0  # instead of a humidity: every print dries
CLOSE = ("Close", "RESPOND TYPE=command MSG=action:prompt_end", "info")
BACK = ("Back", COMMAND, "info")


class DryerBox:
    def __init__(self, unit: afcACE2K, config: ConfigWrapper) -> None:
        self.unit = unit
        self.dryer = unit.dryer
        self.mode = unit.ace.dryer_mode
        # ace2k sends its limit at every connect, and whenever it changes
        self.saves = config.has_section("save_variables")
        if self.saves:
            saved = unit.printer.load_object(config, "save_variables")
            value = saved.allVariables.get(SAVED_HUMIDITY, self.mode.limit)
            if type(value) is int and self._valid(value):
                self._use_humidity(value)
            else:
                logging.warning(
                    f"{unit.name}: {SAVED_HUMIDITY} = {value!r} in "
                    f"{saved.filename} isn't a whole number from {LOWEST} to "
                    f"{HIGHEST}, so {self.mode.limit} is used"
                )
        unit.gcode.register_command(COMMAND, self.cmd)
        self._add_macro(config)

    def _add_macro(self, config: ConfigWrapper) -> None:
        """Not in ace2k.cfg: an update never changes that file. The user's own
        ACE_DRYER stays. AFC adds its macros in the same way."""
        names = [x.get_name() for x in config.get_prefix_sections("gcode_")]
        if MACRO.lower() in map(str.lower, names):
            return
        options = {
            "description": "Dry the spools in the ACE, now or while printing",
            "gcode": f"\n{COMMAND} {{rawparams}}",
        }
        config.fileconfig.add_section(MACRO)
        for option, value in options.items():
            config.fileconfig.set(MACRO, option, value)
        self.unit.printer.load_object(config, MACRO)

    def _valid(self, humidity: int) -> bool:
        return humidity == ALWAYS or LOWEST <= humidity <= HIGHEST

    def _use_humidity(self, humidity: int) -> None:
        self.dryer.always = humidity == ALWAYS
        if humidity != ALWAYS:
            self.mode.limit = humidity

    def cmd(self, gcmd: GCodeCommand) -> None:
        box = AFCprompt(gcmd, self.unit.logger)
        try:
            with self.dryer.plain_errors():
                self._run(gcmd, box)
        except CommandError as e:
            box.create_custom_p("ACE dryer", str(e), footer_buttons=[CLOSE])
            raise

    def _run(self, gcmd: GCodeCommand, box: AFCprompt) -> None:
        self.unit.ace.link.check()
        if gcmd.get_int("STOP", 0):
            self.dryer.stop(gcmd)
            box.p_end()
            return
        faulted = self.unit.ace.dryer.status()["state"] == "fault"
        if gcmd.get_int("CLEAR", 0) and faulted:
            self.unit.ace.dryer.clear()
            box.p_end()
            gcmd.respond_info(
                f"{self.unit.name}: fault cleared. In a few seconds you can "
                "dry again."
            )
            return
        if self.mode.status()["mode"] is None:
            raise RuntimeError(
                "the ACE has only just been connected. Try again in a few "
                "seconds"
            )
        hours = gcmd.get_int("HOURS", None, minval=1, maxval=24)
        while_printing = gcmd.get_int(
            "WHILE_PRINTING", None, minval=0, maxval=1
        )
        humidity = gcmd.get_int("HUMIDITY", None)
        if humidity is not None and not self._valid(humidity):
            raise RuntimeError(
                f"HUMIDITY goes from {LOWEST} to {HIGHEST}, or {ALWAYS} to "
                "always dry during a print"
            )
        safe = self.dryer.safe_temp()[0]
        temp = gcmd.get_int(
            "TEMP", safe, minval=TARGET_MIN_C, maxval=self.mode.max_temp
        )
        if gcmd.get_int("SAFE", 0):  # a spool can go in while a box is open
            temp = min(temp, safe)
        choose = gcmd.get("CHOOSE", None)
        if humidity is not None:
            self._set_humidity(humidity, gcmd)
        if while_printing is not None:
            self.dryer.dry_while_printing(bool(while_printing))
        if hours:
            self.dryer.start(temp, hours * 60, gcmd)
            box.p_end()
        elif choose == "TEMP":
            self._choose_temp(box)
        elif choose == "HUMIDITY":
            self._choose_humidity(box)
        else:
            self._overview(box, temp)

    def _set_humidity(self, humidity: int, gcmd: GCodeCommand) -> None:
        text = f"while printing, it dries from {humidity}% humidity"
        if humidity == ALWAYS:
            text = "while printing, it always dries"
        if self.saves:
            self.unit.gcode.run_script_from_command(
                f"SAVE_VARIABLE VARIABLE={SAVED_HUMIDITY} VALUE={humidity}"
            )
        else:
            text += ", until Klipper restarts"
        self._use_humidity(humidity)
        self.dryer.humidity_chosen()
        gcmd.respond_info(f"{self.unit.name}: {text}.")

    def _overview(self, box: AFCprompt, dry_at: int) -> None:
        now = self.dryer.read()
        target, minutes = now["dryer"].values()
        state = self.unit.ace.dryer.status()["state"]
        temp = self.dryer.safe_temp()[0]
        rh = now["humidity"]
        on = self.dryer.while_printing
        buttons, groups = [], []
        if target and self.dryer.cycle.of_print:
            text = f"Drying at {target} C until the print ends."
            if target < temp:
                text += " It doesn't go up again in this print."
            for lane in self.dryer.waits_for():
                text += (
                    f"\nLane {lane} has a new spool. If its material isn't "
                    f"known within 2 minutes, it drops to {temp} C."
                )
            buttons.append(
                ("Stop for this print", f"{COMMAND} STOP=1", "warning")
            )
        elif target:
            text = f"Drying at {target} C, {format_minutes(minutes)} left."
            buttons.append(("Stop drying", f"{COMMAND} STOP=1", "warning"))
        elif state == "fault":
            text = f"Not drying: {self.dryer.fault(where='')}."
            buttons.append(("Clear the fault", f"{COMMAND} CLEAR=1", "primary"))
        else:
            text = self._why_not() if on else "Not drying."
            if state == "cooldown":
                text = "Not drying: the heater is cooling down."
            groups.append(
                [
                    (
                        f"{hours} hours",
                        f"{COMMAND} HOURS={hours} TEMP={dry_at} SAFE=1",
                        "primary",
                    )
                    for hours in (2, 4, 6)
                ]
            )
            buttons.append(
                ("Change temperature", f"{COMMAND} CHOOSE=TEMP", "secondary")
            )
        text += " " if text == "Not drying." else "\n"
        text += "Humidity not known." if rh is None else f"Humidity {rh:.0f}%."
        text += "\nDry while printing: "
        if not on:
            text += "OFF."
        elif self.dryer.always:
            text += "ON, always."
        else:
            text += f"ON, from {self.mode.limit}% humidity."
        if groups:
            text += f"\nDry now at {dry_at} C:"
        buttons.append(
            (
                "Don't dry while printing" if on else "Dry while printing",
                COMMAND + (" WHILE_PRINTING=0" if on else " CHOOSE=HUMIDITY"),
                "secondary",
            )
        )
        box.create_custom_p(
            "ACE dryer", text, buttons, groups=groups, footer_buttons=[CLOSE]
        )

    def _why_not(self) -> str:
        """Why it doesn't dry, with drying while printing turned on."""
        watch, mode = self.mode.print_watch, self.mode.status()
        if not watch.in_print:
            return "Not drying."
        if watch.blocked:
            return (
                "Not drying: it was stopped for this print. The next one can "
                "dry."
            )
        if self.unit.reactor.monotonic() < watch.settled:
            return "Drying for this print is starting."  # not in a report yet
        if self.dryer.always and not watch.refused:
            return "Not drying yet: it starts in a few seconds."
        if not self.dryer.always and not mode["cold"]:
            return (
                "Not drying yet: the ACE is still measuring its humidity. That "
                "takes at least 30 minutes."
            )
        if not self.dryer.always and mode["rh"] < self.mode.limit:
            return f"Not drying: the humidity is below {self.mode.limit}%."
        if watch.refused:
            return (
                f"Not drying: {self.dryer.why_refused()}. It tries again by "
                "itself."
            )
        return (
            "Not drying yet: it starts once it has been this humid for 30 "
            "minutes."
        )

    # Fluidd's box is narrow: a group is one row there, if its labels are short

    def _choose_temp(self, box: AFCprompt) -> None:
        safe, why = self.dryer.safe_temp()
        temps = {*range(40, safe, 5), safe}
        choices = [
            (f"{temp} C", f"{COMMAND} TEMP={temp} SAFE=1", "primary")
            for temp in sorted(temps)[-4:]
        ]
        box.create_custom_p(
            "Dry at:",
            f"{safe} C is the highest that is safe, because {why}.",
            groups=[choices],
            footer_buttons=[BACK],
        )

    def _choose_humidity(self, box: AFCprompt) -> None:
        """Turns drying while printing on."""
        choices = [
            (
                f"{humidity}%",
                f"{COMMAND} HUMIDITY={humidity} WHILE_PRINTING=1",
                "primary",
            )
            for humidity in (15, 20, 30, 40)
        ]
        box.create_custom_p(
            "Dry while printing from:",
            "A print then starts the dryer by itself at this humidity or "
            f"above. {LIMIT_DEFAULT}% is normal."
            + " Your choice lasts until Klipper restarts." * (not self.saves),
            [
                (
                    "Always dry during a print",
                    f"{COMMAND} HUMIDITY={ALWAYS} WHILE_PRINTING=1",
                    "secondary",
                )
            ],
            groups=[choices],
            footer_buttons=[BACK],
        )
