"""ACE_DRYER: dry now, dry while printing, and the warnings about heat.

On the real ace2k modules. The ACE behind them is that of the modules' tests.
"""

from __future__ import annotations

import logging
import pathlib
import tempfile
import unittest

import test_AFC_ACE2K as base  # first: it finds and prepares Kalico
from fake_ace2k import FakeAce2k
from klippy.plugins.ace2k_driver.ace2k_dryer import FAULT_NAMES
from klippy.plugins.ace2k_driver.ace2k_dryer_print import HOLD_S
from test_AFC_ACE2K import SET_TARGET, saved_lane
from test_AFC_ACE2K_modules import DRYER_STATES, Machine

REPORTED = 11.0  # by then every report has come, and led to what it should
CAN_SOFTEN = "which can soften above"
FAULTS = {name: number for number, name in FAULT_NAMES.items()}


CONFIG = base.CONFIG + "".join(base.LANES) + "[respond]\n"
SAVED = CONFIG + "[save_variables]\nfilename: {vars}.saved\n"


ALWAYS = "Always dry during a print"
DRY_NOW = ("2 hours", "4 hours", "6 hours", "Change temperature")


class DryerTest(base.Ace2kTest):
    machine = Machine

    def begin(self, *materials: str | None, setup=lambda mcu: None, **kwargs):
        """Start with these materials in the slots. None: the slot is empty."""

        def fill(mcu) -> None:
            for lane, material in zip(mcu.lanes, materials, strict=False):
                if material is not None:
                    lane.spool_in()
                    lane.tip_mm = base.PARK_MM
            setup(mcu)

        lanes = {
            f"lane{n}": saved_lane(material=material)
            for n, material in enumerate(materials, 1)
            if material is not None
        }
        kwargs.setdefault("config", SAVED)
        m = self.start(lanes, fill, **kwargs)
        self.assertEqual(m.state_message, base.READY)
        self.ace = m.mcu
        self.run_for(REPORTED)
        return m

    def dryer(self, command: str = "", seconds: float = 1.0, **kwargs) -> None:
        self.m.console.clear()
        self.do(f"ACE_DRYER {command}", seconds, **kwargs)

    def begin_print(self, humidity: float = 52.0) -> None:
        self.ace.humidity = humidity
        self.run_for(REPORTED)
        self.m.print_state = "printing"
        self.run_for(REPORTED)

    def box(self) -> tuple[list[str], dict[str, str]]:
        """The text and the buttons of the last box, if one is open."""
        lines = [x[10:] for x in self.m.console if x.startswith("// action:")]
        text, buttons = [], {}
        for line in lines:
            kind, _, rest = line.partition(" ")
            if kind in ("prompt_begin", "prompt_end"):
                text, buttons = [rest] if rest else [], {}
            elif kind == "prompt_text":
                text.append(rest)
            elif kind.endswith("button"):
                label, command = rest.split("|")[:2]
                buttons[label] = command
        return text, buttons

    def press(self, button: str, **kwargs) -> None:
        command = self.box()[1][button]
        self.m.console.clear()
        self.do(command, 1.0, **kwargs)

    def assertText(self, *parts: str) -> None:
        text = "\n".join(self.box()[0])
        for part in parts:
            self.assertIn(part, text)

    def assertButtons(self, *labels: str) -> None:
        self.assertEqual(list(self.box()[1]), list(labels))

    def assertDries(self, target: int | None, bound: bool = False) -> None:
        """What the ACE really does."""
        dries = self.ace.dryer["target_c"] if self.ace.dries else None
        self.assertEqual((dries, bool(self.ace.bound)), (target, bound))

    # The macro

    def test_the_macro_is_there_without_a_line_in_the_config(self):
        m = self.begin("PLA")
        self.assertIn("gcode_macro ACE_DRYER", m.objects)

    def test_your_own_macro_stays(self):
        for name in ("ACE_DRYER", "ace_dryer"):
            with self.subTest(name):
                own = f"[gcode_macro {name}]\ngcode:\n  _ACE_DRYER HOURS=2\n"
                self.begin("PLA", config=SAVED + own)
                self.dryer()
                self.assertDries(45)

    # The boxes

    def test_every_box(self):
        self.begin("PETG", "PLA")
        self.dryer()
        self.assertText(
            "ACE dryer\nNot drying. Humidity 20%.\n"
            "Dry while printing: OFF.\n"
            "Dry now at 45 C:",
        )
        self.assertButtons(*DRY_NOW, "Dry while printing", "Close")
        self.press("Change temperature")
        self.assertText(
            "Dry at:", "45 C is the highest that is safe, because lane 2 holds PLA."
        )
        self.assertButtons("40 C", "45 C", "Back")
        self.press("40 C")
        self.assertText("Dry now at 40 C")
        self.assertButtons(*DRY_NOW, "Dry while printing", "Close")
        self.assertDries(None)
        self.press("Dry while printing")
        self.assertText("Dry while printing from:", "40% is normal.")
        self.assertButtons("15%", "20%", "30%", "40%", ALWAYS, "Back")
        self.press("Back")
        self.assertText("Dry while printing: OFF.")
        self.press("Dry while printing")
        self.press("15%")
        self.assertText("Dry while printing: ON, from 15% humidity.")
        self.assertButtons(*DRY_NOW, "Don't dry while printing", "Close")
        self.run_for(REPORTED)
        self.assertEqual((self.ace.auto["mode"], self.ace.auto["limit"]), (2, 15))
        self.press("Don't dry while printing")
        self.assertText("Dry while printing: OFF.")
        self.press("4 hours")
        self.assertEqual(self.box(), ([], {}))  # it is closed
        self.assertSaid("drying at 45 C for 4 h")
        self.assertDries(45)
        self.dryer()
        self.assertText("Drying at 45 C, 4 h left.")
        self.assertButtons("Stop drying", "Dry while printing", "Close")
        self.press("Stop drying")
        self.assertDries(None)
        self.assertSaid("The fans run until the heater is cool")
        self.run_for(REPORTED + 5.0)
        self.dryer()
        self.assertText("cooling down")
        self.press("2 hours", error="its heater is still cooling down")
        self.assertText("its heater is still cooling down")
        self.assertDries(None)
        self.run_for(60.0)
        self.dryer()
        self.assertIn("2 hours", self.box()[1])

    def test_the_temperatures_to_choose_from(self):
        for material, config, temps in (
            ("PLA", "", (40, 45)),
            ("PETG", "", (45, 50, 55, 60)),
            ("ABS", "", (50, 55, 60, 65)),
            ("ABS", "max_dryer_temperature: 52", (40, 45, 50, 52)),
            ("ABS", "max_dryer_temperature: 35", (35,)),
        ):
            with self.subTest(f"{material} {config}"):
                self.begin(material, unit=config)
                self.dryer()
                self.assertText(f"Dry now at {temps[-1]} C")
                self.press("Change temperature")
                self.assertButtons(*(f"{temp} C" for temp in temps), "Back")
                self.press(f"{temps[0]} C")
                self.assertDries(None)
                self.press("2 hours")
                self.assertDries(temps[0])
                self.assertSaid(f"drying at {temps[0]} C for 2 h")

    def test_a_spool_that_goes_in_while_the_box_is_open(self):
        for chosen in (None, "55 C"):
            with self.subTest(chosen=chosen):
                self.begin("PETG", None)
                self.dryer()
                if chosen:
                    self.press("Change temperature")
                    self.press(chosen)
                button = self.box()[1]["4 hours"]
                self.put_in(2, tag=None)
                self.run_for(REPORTED)
                self.material(2, "PLA")
                self.m.console.clear()
                self.do(button, 1.0)
                self.assertDries(45)
                self.assertSaid("drying at 45 C for 4 h")

    def test_a_temperature_in_the_console(self):
        self.begin("PLA")
        for temp in (10, 66):
            self.dryer(f"HOURS=2 TEMP={temp}", error="TEMP")
        self.assertDries(None)
        self.dryer("HOURS=2 TEMP=55")  # as on the ACE_1 row: it only warns
        self.run_for(5.0)
        self.assertDries(55)
        self.assertSaid(f"lane 1 holds PLA, {CAN_SOFTEN} 45 C")

    def test_no_reading_of_the_humidity(self):
        m = self.begin("PLA")
        with base.patch(type(m.ace), "get_status", self._no_humidity(m.ace)):
            self.dryer()
        self.assertText("Humidity not known.")

    def _no_humidity(self, ace):
        real = type(ace).get_status
        return lambda self, now: dict(real(self, now), humidity=None)

    # The highest safe temperature

    def test_the_most_delicate_material_counts(self):
        for materials, temp, why in (
            (("PETG", "PETG"), 60, "lane 1 holds PETG"),
            (("ABS", "PETG", "PLA+"), 45, "lane 3 holds PLA+"),
            (("ABS",), 65, "lane 1 holds ABS"),
            (("PETG", "PA-CF"), 45, "lane 2 holds PA-CF"),
            (("PETG", ""), 45, "lane 2 holds an unknown material"),
            ((), 45, "no lane has filament"),
        ):
            with self.subTest(materials):
                self.begin(*materials)
                self.dryer()
                self.assertText(f"Dry now at {temp} C:")
                self.press("Change temperature")
                self.assertText(
                    f"{temp} C is the highest that is safe, because {why}."
                )
                self.dryer("HOURS=2")
                self.assertDries(temp)
                self.assertEqual(self.ace.auto["profile_c"], temp)
                self.assertSaid(CAN_SOFTEN, 0)

    def test_max_dryer_temperature_counts_too(self):
        """For both ways to dry."""
        self.begin("PETG", unit="max_dryer_temperature: 50")
        self.dryer("CHOOSE=TEMP")
        self.assertText(
            "50 C is the highest that is safe, because ace2k.cfg sets this "
            "limit (max_dryer_temperature)."
        )
        self.dryer("HOURS=2")
        self.assertDries(50)
        self.dryer("STOP=1")
        self.run_for(70.0)
        self.dryer("WHILE_PRINTING=1")
        self.begin_print()
        self.assertDries(50, bound=True)

    def test_the_old_filament_in_the_head_says_nothing_of_the_new_spool(self):
        self.begin("PETG")
        self.unit.old_piece.add("lane1")
        self.assertEqual(self.m.ace.dryer_mode.material(0), "")

    def test_a_tag_from_before_does_not_count(self):
        """Without a material in AFC it is not known."""
        m = self.begin("PETG")
        lanes = m.ace.rfid.lanes
        lanes[0]["record"] = dict(FakeAce2k(m).fake_lanes[0].record)
        lanes[0]["record"]["material"] = "ABS"
        self.lane().material = None
        self.assertEqual(m.ace.dryer_mode.profile_temp(), 45)

    # Dry now

    def test_a_new_time_over_a_running_cycle(self):
        self.begin("PETG")
        self.dryer("HOURS=2")
        self.dryer("HOURS=6")
        self.assertDries(60)
        self.run_for(REPORTED)
        self.dryer()
        self.assertText("Drying at 60 C, 6 h left.")

    def test_a_print_leaves_dry_now_alone(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.dryer("HOURS=6")
        self.begin_print()
        self.assertDries(45)
        for state in ("paused", "printing", "complete"):
            self.m.print_state = state
            self.run_for(REPORTED)
            self.assertDries(45)

    def test_refusals_are_plain(self):
        self.begin("PLA")
        for reason, text in (
            ("busy", "still cooling down"),
            ("faulted", "select Clear the fault"),
            ("sensors", "temperature sensor"),
            ("no_mains", "no proper mains power"),
            ("cutout", "off and on at its power"),
            ("not_cool", "still too hot"),
            ("shutdown", "FIRMWARE_RESTART"),
            ("measuring", "for a few seconds"),
        ):
            with self.subTest(reason):
                self.ace.dryer_answers["start"] = reason
                self.dryer("HOURS=2", error=text)
                self.assertText(text)  # in the box too
                self.assertButtons("Close")
                self.assertDries(None)

    def test_values_that_do_not_fit(self):
        self.begin("PLA")
        for values in ("HOURS=0", "HOURS=25", "HUMIDITY=4", "HUMIDITY=96"):
            with self.subTest(values):
                name = values.partition("=")[0]
                self.dryer(values, error=name)
                self.assertText(name)
        self.assertDries(None)

    def test_dry_now_while_it_cools(self):
        self.begin("PLA")
        self.dryer("HOURS=2")
        self.dryer("STOP=1")
        self.dryer("HOURS=2", error="still cooling down")
        self.run_for(60.0)
        self.dryer("HOURS=2")
        self.assertDries(45)

    def test_a_fault(self):
        self.begin("PLA")
        self.dryer("HOURS=2")
        self.run_for(REPORTED)
        self.ace.dryer_faults(FAULTS["lid"])
        self.run_for(30.0)
        self.assertSaid("stopped because of a fault (lid). Check that the lid")
        self.dryer()
        self.assertText("Not drying: the dryer has stopped", "a fault (lid)")
        self.assertButtons("Clear the fault", "Dry while printing", "Close")
        self.dryer("HOURS=2", error="because of a fault")
        self.dryer("STOP=1", error="because of a fault")

    def test_clear_the_fault(self):
        self.begin("PLA")
        self.ace.dryer_faults(FAULTS["lid"])
        self.run_for(REPORTED)
        self.dryer()
        self.press("Clear the fault", error="still too hot")
        self.assertText("still too hot")
        self.run_for(60.0)
        self.dryer()
        self.press("Clear the fault")
        self.assertSaid("fault cleared")
        self.assertEqual(self.box(), ([], {}))
        self.run_for(REPORTED)
        self.dryer()
        self.press("2 hours")
        self.assertDries(45)

    def test_an_old_button_to_clear_a_fault(self):
        """The fault is gone and it dries: there is nothing to clear."""
        self.begin("PLA")
        self.dryer("HOURS=2")
        self.run_for(REPORTED)
        self.dryer("CLEAR=1")
        self.assertSaid("fault cleared", 0)
        self.assertText("Drying at 45 C, 2 h left.")
        self.assertDries(45)

    def test_a_fault_that_only_a_power_cycle_clears(self):
        self.begin("PLA")
        self.ace.dryer_faults(FAULTS["cutout"])
        self.run_for(90.0)
        self.dryer()
        self.assertNotIn("lid", "".join(self.box()[0]))
        self.press("Clear the fault", error="off and on at its power")

    def test_the_answer_to_a_clear_gets_lost(self):
        self.begin("PLA")
        self.ace.dryer_faults(FAULTS["fans"])
        self.run_for(70.0)
        self.ace.dryer_answers["clear"] = "unheard"
        self.dryer("CLEAR=1", error="no answer")
        self.run_for(REPORTED)
        self.dryer()
        self.assertIn("Clear the fault", self.box()[1])

    def test_the_answer_gets_lost(self):
        """It may have started, or not. The next report knows."""
        for answer, target in (("lost", 45), ("unheard", None)):
            with self.subTest(answer):
                self.begin("PLA")
                self.ace.dryer_answers["start"] = answer
                self.dryer("HOURS=2", error="no answer")
                self.assertEqual(self.row()["target"], 45)
                self.run_for(REPORTED + 5.0)
                self.assertEqual(self.row()["target"], target or 0)
                self.assertDries(target)

    def test_the_answer_to_a_stop_gets_lost(self):
        self.begin("PLA")
        self.dryer("HOURS=2")
        self.run_for(REPORTED + 5.0)
        self.ace.dryer_answers["stop"] = "unheard"
        self.dryer("STOP=1", error="no answer")
        self.assertEqual(self.row()["target"], 45)  # never "off" on a guess

    # Without the ACE

    def test_not_connected(self):
        def away(mcu) -> None:
            mcu.non_critical_disconnected = True

        self.begin("PLA", setup=away)
        for values in ("", "HOURS=2", "STOP=1", "WHILE_PRINTING=1"):
            with self.subTest(values):
                self.dryer(values, error="the ACE is not connected")
                self.assertText("the ACE is not connected")
                self.assertButtons("Close")
        # Connected later its lanes stay away, so their materials aren't known
        self.ace.plug_in(switched_off=True)
        for _ in range(300):
            if self.m.ace.link.online:
                break
            self.run_for(0.1)
        self.m.ace.dryer_mode.state = None  # its report isn't there yet
        self.dryer("", error="only just been connected")
        self.run_for(REPORTED)
        self.dryer("HOURS=2")
        self.assertDries(45)

    def test_pulled_cable_in_dry_now(self):
        self.begin("PLA")
        self.dryer("HOURS=2")
        self.run_for(REPORTED)
        self.ace.unplug()
        self.run_for(400.0)
        self.assertSaid("it goes on without the printer")
        self.assertDries(45)
        self.dryer("STOP=1", error="off at its power")

    def test_pulled_cable_in_a_print(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.begin_print()
        self.ace.unplug()
        self.run_for(5.0)
        self.assertSaid("It stops by itself after 5 minutes")
        self.assertEqual(self.row()["target"], 45)
        self.run_for(300.0)
        self.assertIsNone(self.row()["target"])  # not seen, so not known
        self.assertDries(None)
        self.ace.plug_in()
        self.run_for(HOLD_S)  # and not again in this print
        self.assertEqual(self.row()["target"], 0)
        self.assertDries(None)

    def test_a_short_drop_in_a_print(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.begin_print()
        self.ace.unplug()
        self.run_for(20.0)
        self.ace.plug_in()
        self.run_for(REPORTED)
        self.assertDries(45, bound=True)
        self.assertSaid("while it prints", 1)
        self.m.print_state = "complete"
        self.run_for(REPORTED)
        self.assertDries(None)

    # Dry while printing

    def test_a_print(self):
        for end in ("complete", "cancelled", "error"):
            with self.subTest(end):
                self.begin("PETG", "PLA")
                self.dryer("WHILE_PRINTING=1")
                self.begin_print()
                self.assertDries(45, bound=True)
                self.assertSaid(
                    "drying at 45 C while it prints: the humidity is 52%, and "
                    "lane 2 holds PLA"
                )
                self.dryer()
                self.assertText("Drying at 45 C until the print ends.")
                self.m.print_state = "paused"
                self.run_for(600.0)
                self.assertDries(45, bound=True)
                self.m.print_state = end
                self.run_for(REPORTED)
                self.assertDries(None)

    def test_dry_enough_or_off(self):
        self.begin("PLA")
        self.begin_print()
        self.assertDries(None)  # off is the default
        self.m.print_state = "complete"
        self.dryer("WHILE_PRINTING=1")
        self.begin_print(39.0)
        self.assertDries(None)

    def test_the_humidity_rises_in_a_print(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.begin_print(30.0)
        self.ace.humidity, self.ace.above_s = 45.0, HOLD_S
        self.run_for(REPORTED)
        self.assertDries(45, bound=True)
        self.assertSaid("the humidity is 45%")

    def test_a_stop_by_hand_holds_for_the_print(self):
        for command in ("ACE_DRYER STOP=1", f"{SET_TARGET}0"):
            with self.subTest(command):
                self.begin("PLA")
                self.dryer("WHILE_PRINTING=1")
                self.begin_print()
                self.do(command, 1.0)
                self.ace.above_s = 2 * HOLD_S
                self.run_for(2 * HOLD_S)
                self.assertDries(None)
                self.m.print_state = "complete"
                self.run_for(REPORTED)
                self.begin_print()  # the next one dries again
                self.assertDries(45, bound=True)

    def test_a_stop_of_dry_now_holds_for_the_print_too(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.dryer("HOURS=6")
        self.begin_print()
        self.dryer("STOP=1")
        self.ace.above_s = 2 * HOLD_S
        self.run_for(2 * HOLD_S)
        self.assertDries(None)

    def test_dry_now_over_the_cycle_of_a_print(self):
        """It is the user's then, and runs its full time."""
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.begin_print()
        self.dryer("HOURS=4")
        self.assertSaid("drying at 45 C for 4 h")
        self.run_for(60.0)
        self.assertDries(45)
        self.m.print_state = "complete"
        self.run_for(60.0)
        self.assertDries(45)

    def test_a_button_in_the_moment_that_a_print_starts_to_dry(self):
        """The start waits for its answer when the button is pressed."""
        for command, target in (
            ("HOURS=2", 45),
            ("STOP=1", None),
            ("WHILE_PRINTING=0", None),
        ):
            with self.subTest(command):
                m = self.begin("PLA")
                self.dryer("WHILE_PRINTING=1")
                self.ace.humidity = 52.0
                self.run_for(REPORTED)
                m.print_state = "printing"
                for _ in range(5000):
                    if m.ace.dryer_mode.print_watch.busy:
                        break
                    self.run_for(0.002)
                self.dryer(command)
                self.ace.above_s = 2 * HOLD_S
                self.run_for(HOLD_S / 2)
                self.assertDries(target)
                self.assertEqual(self.row()["target"], target or 0)

    def test_a_stop_before_ace2k_has_seen_the_print(self):
        """It looks at the print every five seconds."""
        for before, said in ((), "it wasn't drying"), (("HOURS=6",), "stopped"):
            with self.subTest(before):
                m = self.begin("PLA")
                for command in ("WHILE_PRINTING=1", *before):
                    self.dryer(command)
                self.ace.humidity = 52.0
                self.run_for(REPORTED)
                m.print_state = "printing"
                self.dryer("STOP=1", 0.1)
                self.assertSaid(said)
                self.assertSaid("this print")
                self.ace.above_s = 2 * HOLD_S
                self.run_for(HOLD_S)
                self.assertDries(None)
                m.print_state = "complete"
                self.run_for(REPORTED)
                self.begin_print()
                self.assertDries(45, bound=True)

    def test_the_box_while_the_cycle_of_a_print_starts(self):
        """The next report is up to 5 s away. A stop before the print, with
        nothing to stop, doesn't make it later."""
        for before in ((), ("STOP=1",)):
            with self.subTest(before):
                m = self.begin("PLA")
                self.dryer("WHILE_PRINTING=1")
                self.ace.humidity = 52.0
                self.run_for(REPORTED)
                for command in before:
                    self.dryer(command)
                m.print_state = "printing"
                for _ in range(100):
                    if self.ace.bound:
                        break
                    self.run_for(0.1)
                self.dryer(seconds=0.1)
                self.assertText("ACE dryer\nDrying for this print is starting.")
                self.run_for(6.0)
                self.dryer(seconds=0.1)
                self.assertText("Drying at 45 C until the print ends.")
                self.assertEqual(self.row()["target"], 45)

    def test_what_a_stop_says(self):
        self.begin("PLA")
        self.dryer("STOP=1")
        self.assertSaid("ACE_1: it wasn't drying.")
        self.dryer("HOURS=2")
        self.dryer("STOP=1")
        self.assertSaid("ACE_1: drying stopped. The fans run")
        self.run_for(70.0)
        self.dryer("WHILE_PRINTING=1")
        self.begin_print()
        self.dryer()
        self.assertButtons(
            "Stop for this print",
            "Don't dry while printing",
            "Close",
        )
        self.press("Stop for this print")
        self.assertSaid("ACE_1: drying stopped for this print. The fans run")
        self.dryer("STOP=1")
        self.assertSaid("ACE_1: it wasn't drying, and it won't in this print.")

    def test_why_it_does_not_dry_in_a_print(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.assertText("ACE dryer\nNot drying. Humidity 20%.\n")
        self.ace.cold = 0
        self.begin_print()
        for change, why in (
            ({}, "Not drying yet: the ACE is still measuring its humidity."),
            (
                {"cold": 1, "humidity": 39.0},
                "Not drying: the humidity is below 40%.",
            ),
            (
                {"humidity": 41.0},
                "Not drying yet: it starts once it has been this humid for 30",
            ),
        ):
            with self.subTest(why):
                vars(self.ace).update(change)
                self.run_for(REPORTED)
                self.dryer()
                self.assertText(f"ACE dryer\n{why}")
        self.dryer("STOP=1")
        self.dryer()
        self.assertText("Not drying: it was stopped for this print. The next")

    def test_turned_off_in_a_print_with_a_lost_message(self):
        for lost, how, error in (
            ("stop", "unheard", None),  # it doesn't depend on a stop
            ("mode", "lost", "no answer"),
        ):
            with self.subTest(lost):
                self.begin("PLA")
                self.dryer("WHILE_PRINTING=1")
                self.begin_print()
                self.ace.dryer_answers[lost] = how
                self.dryer("WHILE_PRINTING=0", error=error)
                self.run_for(REPORTED)
                self.assertDries(None)
                self.assertEqual(self.ace.auto["mode"], 0)
                self.dryer()
                self.assertText("Dry while printing: OFF.")

    def test_turned_off_in_a_print(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.begin_print()
        self.dryer("WHILE_PRINTING=0")
        self.assertDries(None)
        self.assertText("Dry while printing: OFF.")
        self.assertNotIn("Drying at", "".join(self.box()[0]))
        self.run_for(60.0)
        self.assertEqual(self.ace.auto["mode"], 0)

    def test_the_mode_did_not_arrive(self):
        self.begin("PLA")
        self.ace.dryer_answers["mode"] = "unheard"
        self.dryer("WHILE_PRINTING=1", error="no answer")
        self.run_for(REPORTED)
        self.dryer()
        self.assertText("Dry while printing: OFF.")

    def test_a_start_that_is_refused_is_said_once(self):
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.ace.dryer_answers["start_bound"] = "no_mains"
        self.begin_print()
        self.run_for(600.0)
        self.assertDries(None)
        self.assertSaid("doesn't dry in this print yet, because the ACE gets")
        self.dryer()
        self.assertText(
            "Not drying: the ACE gets no proper mains power. It tries again"
        )
        self.ace.humidity = 20.0  # that is why it doesn't dry now
        self.run_for(REPORTED)
        self.dryer()
        self.assertText("Not drying: the humidity is below 40%.")
        self.ace.humidity = 52.0
        self.ace.above_s = HOLD_S
        self.run_for(HOLD_S)
        self.assertDries(45, bound=True)

    def test_a_lost_answer_at_the_start_of_a_print(self):
        """It runs all the same, so it is shown and ends with the print."""
        self.begin("PLA")
        self.dryer("WHILE_PRINTING=1")
        self.ace.dryer_answers["start_bound"] = "lost"
        self.begin_print()
        self.assertSaid("while it prints")
        self.assertDries(45, bound=True)
        self.m.print_state = "complete"
        self.run_for(REPORTED)
        self.assertDries(None)

    def test_a_cycle_left_over_from_before_a_klipper_restart(self):
        """The print is gone. The driver finds the cycle, and it ends."""

        def setup(mcu) -> None:
            mcu.auto["mode"], mcu.bound = 2, 1
            mcu.dryer.update(state=DRYER_STATES["heating"], target_c=45)

        self.begin("PLA", setup=setup)
        self.assertDries(None)
        self.assertSaid("while it prints", 0)

    # A more delicate spool goes in

    def begin_print_at_60(self, *materials: str | None) -> None:
        self.begin(*materials)
        self.dryer("WHILE_PRINTING=1")
        self.begin_print()
        self.assertDries(60, bound=True)

    def material(self, n: int, material: str) -> None:
        self.do(f"SET_MATERIAL LANE=lane{n} MATERIAL={material}", 1.0)

    def test_a_new_spool_that_stays_unknown_lowers_the_cycle_of_a_print(self):
        self.begin_print_at_60("PETG", None)
        self.put_in(2, tag=None)
        self.run_for(119.0)
        self.assertDries(60, bound=True)
        self.dryer()
        self.assertText(
            "Drying at 60 C until the print ends.",
            "Lane 2 has a new spool. If its material isn't known within 2 "
            "minutes, it drops to 45 C.",
        )
        self.run_for(REPORTED)
        self.assertDries(45, bound=True)  # and it never stopped
        self.assertNotIn("ace2k_dryer_stop_bound", self.ace.sent)
        self.run_for(REPORTED)
        self.assertSaid(
            "now drying at 45 C, because lane 2 holds an unknown material. It "
            "stays there for this print"
        )
        self.assertSaid("is only known to be safe", 0)
        self.material(2, "PETG")
        self.run_for(60.0)
        self.assertDries(45, bound=True)  # never up again
        self.dryer()
        self.assertText(
            "Drying at 45 C until the print ends. It doesn't go up again in "
            "this print.",
        )
        self.ace.lanes[1].spool_out()
        self.run_for(60.0)
        self.assertDries(45, bound=True)

    def test_a_new_spool_whose_tag_is_read(self):
        """At different moments between ace2k's looks at the slots."""
        for later in range(6):
            with self.subTest(later):
                self.begin_print_at_60("PETG", None)
                self.run_for(float(later))
                self.put_in(2)  # its tag says PETG
                self.run_for(600.0)
                self.assertEqual(self.lane(2).material, "PETG")
                self.assertDries(60, bound=True)
                self.assertSaid("now drying", 0)

    def test_a_known_material_counts_at_once(self):
        self.begin_print_at_60("PETG", None)
        self.put_in(2, tag=None)
        self.run_for(20.0)
        self.assertDries(60, bound=True)
        self.material(2, "PLA")
        self.run_for(6.0)
        self.assertDries(45, bound=True)
        self.run_for(REPORTED)
        self.assertSaid("now drying at 45 C, because lane 2 holds PLA")

    def test_another_new_spool_within_the_wait(self):
        """Each has its own two minutes."""
        self.begin_print_at_60("PETG", None)
        self.put_in(2, tag=None)
        self.run_for(80.0)
        self.ace.spool_out(1)
        self.run_for(5.0)
        self.put_in(2, tag=None)
        self.run_for(80.0)
        self.assertDries(60, bound=True)
        self.run_for(60.0)
        self.assertDries(45, bound=True)

    def test_a_sensor_that_flickers_does_not_renew_the_wait(self):
        self.begin_print_at_60("PETG", None)
        self.put_in(2, tag=None)
        for _ in range(3):
            self.run_for(50.0)
            self.ace.spool_out(1)
            self.run_for(1.2)
            self.put_in(2, tag=None)
        self.assertDries(45, bound=True)

    def test_two_new_spools_at_once(self):
        self.begin_print_at_60("PETG", None, None)
        self.put_in(2, tag=None)
        self.put_in(3, tag=None)
        self.run_for(60.0)
        self.assertDries(60, bound=True)
        self.material(3, "PETG")
        self.run_for(90.0)
        self.assertDries(45, bound=True)  # for lane 2

    def test_a_new_spool_and_no_other(self):
        """Nothing says that it stands more than PLA."""
        self.begin_print_at_60("PETG", None)
        self.put_in(2, tag=None)
        self.run_for(REPORTED)
        self.assertDries(60, bound=True)
        self.ace.spool_out(0)
        self.run_for(REPORTED)
        self.assertDries(45, bound=True)

    def test_a_print_that_starts_within_the_wait(self):
        """A cycle starts at what is safe for sure."""
        self.begin("PETG", None)
        self.dryer("WHILE_PRINTING=1")
        self.ace.humidity = 52.0
        self.run_for(REPORTED)
        self.put_in(2, tag=None)
        self.m.print_state = "printing"
        self.run_for(REPORTED)
        self.assertDries(45, bound=True)
        self.assertSaid(
            "drying at 45 C while it prints: the humidity is 52%, and lane 2 "
            "holds an unknown material"
        )
        self.dryer()
        self.assertNotIn("new spool", str(self.box()))
        self.run_for(300.0)
        self.assertDries(45, bound=True)
        self.assertSaid("now drying", 0)

    def test_the_reason_is_gone_before_it_is_told(self):
        """The material comes just after the cycle has started."""
        self.begin("PETG", None)
        self.dryer("WHILE_PRINTING=1")
        self.ace.humidity = 52.0
        self.run_for(REPORTED)
        self.put_in(2, tag=None)
        self.run_for(REPORTED)
        self.m.print_state = "printing"
        for _ in range(200):
            if self.ace.bound:
                break
            self.run_for(0.1)
        self.material(2, "PETG")
        self.run_for(REPORTED)
        self.assertDries(45, bound=True)
        self.assertSaid("52%, and a lane held a more delicate material")

    def test_a_klipper_restart_within_the_wait(self):
        """Nobody knows then that the spool is new. Its print is gone too."""

        def setup(mcu) -> None:
            mcu.auto.update(mode=2, profile_c=60)
            mcu.bound = 1
            mcu.dryer.update(state=DRYER_STATES["heating"], target_c=60)

        self.begin("PETG", "", setup=setup)
        self.assertDries(None)
        self.assertEqual(self.ace.auto["profile_c"], 45)
        self.run_for(70.0)
        self.begin_print()
        self.assertDries(45, bound=True)

    def test_dry_now_never_waits(self):
        """Not at its start, and not over the cycle of a print."""
        self.begin("PETG", None)
        self.put_in(2, tag=None)
        self.run_for(3.0)
        self.dryer("HOURS=2")
        self.assertDries(45)
        self.run_for(REPORTED)
        self.assertEqual(self.ace.auto["profile_c"], 45)
        self.begin_print_at_60("PETG", None)
        self.put_in(2, tag=None)
        self.run_for(REPORTED)
        self.assertDries(60, bound=True)
        self.dryer("CHOOSE=TEMP")
        self.assertText(
            "Dry at:",
            "45 C is the highest that is safe, because lane 2 holds an unknown material.",
        )
        self.dryer("HOURS=2")
        self.assertDries(45)

    def test_the_drop_gets_lost(self):
        for answer in ("lost", "unheard"):
            with self.subTest(answer):
                self.begin("PETG")
                self.dryer("WHILE_PRINTING=1")
                self.begin_print()
                self.ace.dryer_answers["profile"] = answer
                self.lane().material = "PLA"
                self.run_for(2 * REPORTED)
                self.assertDries(45, bound=True)

    def test_dry_now_only_warns(self):
        self.begin("PETG", None)
        self.dryer("HOURS=6")
        self.assertDries(60)
        self.put_in(2, tag=None)
        self.run_for(300.0)
        self.assertSaid("only known to be safe up to 45 C")
        self.do("SET_MATERIAL LANE=lane1 MATERIAL=PLA", 10.0)
        self.assertSaid(f"lane 1 holds PLA, {CAN_SOFTEN} 45 C")
        self.assertDries(60)

    def test_no_warning_before_the_tag_is_read(self):
        self.begin("PETG", None)
        self.dryer("HOURS=6")
        self.put_in(2)  # its tag says PETG, some seconds later
        self.run_for(300.0)
        self.assertEqual(self.lane(2).material, "PETG")
        self.assertSaid("lane 2 holds", 0)

    # The target typed on the ACE_1 row

    def test_a_typed_target_only_warns(self):
        self.begin("PLA", "PETG")
        self.dry(45)
        self.run_for(5.0)
        self.assertSaid(CAN_SOFTEN, 0)
        self.dry(65)
        self.assertDries(65)
        self.run_for(60.0)
        self.assertSaid(f"lane 1 holds PLA, {CAN_SOFTEN} 45 C")
        self.assertSaid(f"lane 2 holds PETG, {CAN_SOFTEN} 60 C")
        self.assertDries(65)
        self.dry(0)
        self.run_for(75.0)
        self.dry(65)
        self.run_for(5.0)
        self.assertSaid("lane 1 holds PLA", 2)  # a new cycle, a new warning

    def test_a_higher_target_warns_again(self):
        self.begin("PLA")
        self.dry(50)
        self.run_for(20.0)
        self.assertSaid("The dryer stays at 50 C")
        self.dry(60)
        self.run_for(20.0)
        self.assertSaid("The dryer stays at 60 C")

    def test_only_for_known_materials_it_says_that_they_soften(self):
        self.begin("ASA", "", "pla-cf")
        self.dry(60)
        self.run_for(5.0)
        safe = "is only known to be safe up to 45 C"
        self.assertSaid(f"lane 1 holds ASA, which {safe}")
        self.assertSaid(f"lane 2 holds an unknown material, which {safe}")
        self.assertSaid(f"lane 3 holds pla-cf, {CAN_SOFTEN} 45 C")

    def test_the_time_left_right_after_the_start(self):
        """Never a minute more than asked for. After so many seconds since
        power on, the sums aren't exact."""
        self.begin("PLA", uptime=20000.0)
        self.dryer("HOURS=4")
        self.run_for(20.0)
        for _ in range(300):
            self.run_for(0.37)
            minutes = self.unit.get_status()["dryer"]["minutes_left"]
            self.assertLessEqual(minutes, 240)

    # The humidity

    def test_the_humidity_applies_at_once_and_stays(self):
        m = self.begin("PLA")
        self.dryer("HUMIDITY=35")
        self.run_for(REPORTED)
        self.assertEqual(self.ace.auto["limit"], 35)
        m.objects["save_variables"]._writer.close()
        saved = m.vars.with_name(m.vars.name + ".saved").read_text()
        self.assertIn("ace_dryer_humidity = 35", saved)
        # The ACE was reset meanwhile
        self.ace.unplug()
        self.run_for(10.0)
        self.ace.auto["limit"] = 40
        self.ace.plug_in(switched_off=True)
        self.run_for(REPORTED)
        self.assertEqual(self.ace.auto["limit"], 35)

        # A Klipper restart
        config = SAVED.replace("{vars}.saved", str(self._keep(saved)))
        self.begin("PLA", config=config)
        self.assertEqual(self.ace.auto["limit"], 35)
        self.dryer("WHILE_PRINTING=1")
        self.assertText("from 35% humidity")
        self.begin_print(36.0)
        self.assertDries(45, bound=True)
        self.dryer("HUMIDITY=60")  # it doesn't stop a cycle
        self.run_for(60.0)
        self.assertDries(45, bound=True)

    def _keep(self, saved: str) -> pathlib.Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = pathlib.Path(folder.name) / "saved.cfg"
        path.write_text(saved)
        return path

    def test_the_new_humidity_did_not_arrive(self):
        self.begin("PLA")
        self.ace.dryer_answers["limits"] = "unheard"
        self.dryer("HUMIDITY=35")
        self.run_for(REPORTED)
        self.run_for(REPORTED)
        self.assertEqual(self.ace.auto["limit"], 35)

    def test_a_saved_humidity_that_makes_no_sense(self):
        """A hand edit must not stop Klipper."""
        for value in ("35.5", "'abc'", "[1]", "True", "200", "3"):
            with self.subTest(value):
                file = self._keep(
                    f"[Variables]\nace_dryer_humidity = {value}\n"
                )
                config = SAVED.replace("{vars}.saved", str(file))
                with self.assertLogs(level="WARNING") as log:
                    m = self.begin("PLA", config=config)
                self.assertIn("ace_dryer_humidity", "".join(log.output))
                self.dryer("WHILE_PRINTING=1")
                self.assertText("from 40% humidity")
                self.begin_print(39.0)
                self.assertDries(None)
                self.assertEqual(m.state_message, base.READY)

    def test_without_a_place_to_save_the_humidity(self):
        self.begin("PLA", config=CONFIG)
        self.dryer("HUMIDITY=35")
        self.assertSaid("Unknown command", 0)
        self.assertSaid("from 35% humidity, until Klipper restarts")
        self.run_for(REPORTED)
        self.assertEqual(self.ace.auto["limit"], 35)
        self.dryer()
        self.press("Dry while printing")
        self.assertText("Your choice lasts until Klipper restarts.")

    def test_always_dries_the_whole_print(self):
        self.begin("PLA")
        self.dryer()
        self.press("Dry while printing")
        self.press(ALWAYS)
        self.assertText("Dry while printing: ON, always.")
        self.run_for(2 * HOLD_S)
        self.assertDries(None)  # only in a print
        for _ in range(2):
            self.m.console.clear()
            self.begin_print(10.0)
            self.run_for(REPORTED)
            self.assertDries(45, bound=True)
            self.assertSaid("drying at 45 C until the print ends")
            self.m.print_state = "complete"
            self.run_for(REPORTED)
            self.assertDries(None)
            self.run_for(HOLD_S)

    def test_always_starts_at_once_in_a_print(self):
        """Also after a stop: the user has just asked for it."""
        self.begin("PLA")
        self.begin_print(10.0)
        self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
        self.run_for(2 * REPORTED)
        self.assertDries(45, bound=True)
        self.dryer("STOP=1")
        self.run_for(HOLD_S)
        self.assertDries(None)
        self.dryer()
        self.assertText("it was stopped for this print")
        self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
        self.run_for(2 * REPORTED)
        self.assertDries(45, bound=True)

    def test_always_right_after_a_cycle_by_hand(self):
        """ace2k takes 10 s to see that the cycle is no longer the print's."""
        self.begin("PLA")
        self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
        self.begin_print(10.0)
        self.run_for(REPORTED)
        self.assertDries(45, bound=True)
        self.dryer("HOURS=1", 3.0)
        self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
        self.run_for(60.0)
        self.assertDries(45)
        self.ace._dryer_ends("done")
        self.run_for(HOLD_S)
        self.assertDries(45, bound=True)

    def test_always_again_does_not_undo_a_fault(self):
        """Chosen while the cycle of the print has only just started."""
        for wait in (0.5, 2.0, 4.0, 6.0, 8.0):
            with self.subTest(wait):
                self.begin("PLA")
                self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
                self.ace.humidity = 10.0
                self.m.print_state = "printing"
                while not self.ace.dries:
                    self.run_for(0.5)
                self.run_for(wait)
                self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
                self.run_for(REPORTED)
                self.assertDries(45, bound=True)
                self.ace.dryer_faults(FAULTS["lid"])
                self.run_for(120.0)
                self.dryer("CLEAR=1")
                self.run_for(HOLD_S)
                self.assertDries(None)

    def test_from_always_back_to_a_humidity(self):
        self.begin("PLA")
        self.ace.dryer_answers["start_bound"] = "no_mains"
        self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
        self.begin_print(10.0)
        self.dryer("HUMIDITY=40")
        self.ace.dryer_answers.clear()
        self.run_for(2 * HOLD_S)
        self.assertDries(None)

    def test_always_stays_after_a_restart(self):
        self.begin("PLA")
        self.dryer("HUMIDITY=0 WHILE_PRINTING=1")
        self.m.objects["save_variables"]._writer.close()
        file = self.m.vars.with_name(self.m.vars.name + ".saved")
        saved = file.read_text()
        self.assertIn("ace_dryer_humidity = 0", saved)
        config = SAVED.replace("{vars}.saved", str(self._keep(saved)))
        self.begin("PLA", config=config)
        self.dryer("WHILE_PRINTING=1")
        self.assertText("ON, always.")

    def test_a_humidity_that_the_ace_does_not_take(self):
        self.begin("PLA")
        self.dryer("HUMIDITY=3 WHILE_PRINTING=1", error="from 5 to 95")
        self.run_for(REPORTED)
        self.assertEqual(self.ace.auto["mode"], 0)

    def test_the_users_choice_of_humidity_mode_stays_out(self):
        """Nothing here turns on what heats without the printer."""
        self.begin("PLA")
        self.assertFalse(self.m.ace.dryer_mode.allowed)
        self.dryer("WHILE_PRINTING=1")
        self.assertEqual(self.ace.auto["mode"], 2)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    unittest.main(warnings="ignore")
