"""The page on HappyScreen: the real main.lua, with a screen and a printer that only take notes.
Needs lupa (pip install lupa); skipped without it."""
import json
import unittest
from pathlib import Path

try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None

ROOT = Path(__file__).resolve().parents[1]
FAKE = """
local widgets, watches, timers, sent = {}, {}, {}, {}
local function widget(kind, props)
  local w = {kind = kind, p = type(props) == "table" and props or {text = props}}
  function w:set(a, b)
    if type(a) ~= "table" then a = {[a] = b} end
    for k, v in pairs(a) do self.p[k] = v end
    return self
  end
  for _, k in ipairs {"text", "button", "stage", "row", "rect", "circle"} do
    w[k] = function(_, props) return widget(k, props) end
  end
  widgets[#widgets + 1] = w
  return w
end
ui = {page = function(p) return widget("page", p) end, tile = function(p) return widget("tile", p) end}
printer = {}
function printer.watch(object, fields, fn)
  watches[#watches + 1] = {object = object, fn = fn}
  return {stop = function() end}
end
function printer.gcode(text, fn) sent[#sent + 1] = {text = text, fn = fn} end
function after(s, fn)
  local t = {left = s, fn = fn}
  timers[t] = true
  return {stop = function() timers[t] = nil end}
end
fake = {sent = sent, widgets = widgets}
function fake.say(object, values)
  for i = 1, #watches do
    if watches[i].object == object then watches[i].fn(values) end
  end
end
function fake.wait(seconds)
  for _ = 1, seconds do
    local due = {}
    for t in pairs(timers) do
      t.left = t.left - 1
      if t.left <= 0 then due[#due + 1] = t end
    end
    for _, t in ipairs(due) do
      if timers[t] then timers[t] = nil; t.fn() end
    end
  end
end
function fake.find(kind, text)
  for _, w in ipairs(widgets) do
    if w.kind == kind and (not text or w.p.text == text) then return w end
  end
end
"""


@unittest.skipIf(LuaRuntime is None, "needs lupa")
class Page(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime()
        self.lua.execute(FAKE)
        self.lua.execute((ROOT / "happyscreen/main.lua").read_text())
        self.fake = self.lua.globals().fake
        self.lanes = {}
        self.say("AFC", units=["ACE2K ACE_1"])
        self.ace()
        self.lane(1, tool_loaded=True)
        self.lane(2)
        self.lane(3)
        self.lane(4, prep=False, material="")

    def table(self, value):
        if isinstance(value, dict):
            return self.lua.table_from({k: self.table(v) for k, v in value.items()})
        if isinstance(value, list):
            return self.lua.table_from([self.table(v) for v in value])
        return value

    def say(self, name, **values):
        self.fake.say(name, self.table(values))

    def ace(self, **changes):
        self.say("AFC_ACE2K ACE_1", **{"lanes": ["lane1", "lane2", "lane3", "lane4"], "ace_connected": True,
                                       "no_auto_unload": ["TPU"], "pulling_in": [], **changes})

    def lane(self, number, **changes):
        usual = {"tool_loaded": False, "prep": True, "material": "PLA", "color": "#ffffff",
                 "map": [f"T{number - 1}"], "extruder": f"extruder{number - 1}"}
        self.lanes[number] = {**self.lanes.get(number, usual), **changes}
        self.say(f"AFC_lane lane{number}", **self.lanes[number])

    def button(self, text):
        button = self.fake.find("button", text)
        self.assertFalse(button.p.hidden, f"{text} isn't shown")
        return button

    def shown(self, text):
        """How often a text is on the spools."""
        return sum(w.kind == "text" and w.p.text == text and not w.p.hidden for w in self.fake.widgets.values())

    def press(self, text):
        button = self.button(text)
        self.assertFalse(button.p.disabled, f"{text} is grey")
        button.p.on_tap(button)

    def select(self, *numbers, box=None):
        """box: Unload or Eject, for the spools that have both."""
        stage = self.fake.find("stage")
        for number in numbers:
            for down in (True, True, False):  # a finger says so again while it stays
                stage.p.on_touch(stage, (number - 1) * 102 + 40, 130 if box == "Eject" else 105, down)

    def sent(self):
        """Without what goes around each of them."""
        sent = []
        for i in range(len(self.fake.sent)):
            guard, command, *cold = self.fake.sent[i + 1].text.split("\n")
            self.assertEqual(guard, "ACE_HEADS_FREE")
            lane = command[-1]
            off = [f"SET_HEATER_TEMPERATURE HEATER=extruder{int(lane) - 1 or ''} TARGET=0"] if "TOOL_LOAD" in command else []
            self.assertEqual(cold, off)
            sent.append(command)
        return sent

    def answer(self, wrong=None):
        self.fake.sent[len(self.fake.sent)].fn(None, wrong)
        self.fake.wait(2)

    def line(self):
        return next(w for w in [self.fake.find("text")]).p.text

    def start(self, mode, button, *numbers):
        self.press(mode)
        self.select(*numbers, box=button.split()[-1].capitalize())
        self.press(button)

    def test_loads_one_after_the_other(self):
        self.start("Loading Mode", "Load", 2, 3)
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2"])
        self.lane(2, tool_loaded=True)
        self.fake.wait(5)
        self.assertEqual(len(self.sent()), 1)  # the head still purges and docks
        self.answer()
        self.assertEqual(self.sent()[1:], ["TOOL_LOAD LANE=lane3"])
        self.lane(3, tool_loaded=True)
        self.answer()
        self.assertEqual(self.line(), "Done")

    def test_t0(self):
        """Its lane says extruder0, but its heater is called extruder."""
        self.lane(1, tool_loaded=False)
        self.start("Loading Mode", "Load", 1)
        self.assertTrue(self.fake.sent[1].text.endswith("HEATER=extruder TARGET=0"))

    def test_only_what_can_be_loaded(self):
        self.press("Loading Mode")
        self.select(1, 4)  # loaded, and empty
        self.assertTrue(self.button("Load").p.disabled)

    def test_answered_but_not_loaded(self):
        self.start("Loading Mode", "Load", 2, 3)
        self.answer()
        self.fake.wait(20)
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2"])
        self.assertIn("weren't touched", self.line())

    def test_the_lane_says_it_late(self):
        self.start("Loading Mode", "Load", 2, 3)
        self.answer()
        self.fake.wait(4)
        self.lane(2, tool_loaded=True)
        self.fake.wait(1)
        self.assertEqual(len(self.sent()), 2)

    def test_an_error_stops_it_even_if_the_lane_is_loaded(self):
        self.start("Loading Mode", "Load", 2, 3)
        self.lane(2, tool_loaded=True)
        self.answer("the purge failed")
        self.assertEqual(len(self.sent()), 1)
        self.button("OK")

    def test_an_answer_that_never_comes(self):
        self.start("Loading Mode", "Load", 2, 3)
        self.fake.wait(901)
        self.button("OK")
        self.lane(2, tool_loaded=True)
        self.answer()  # much too late: nothing goes on by itself
        self.fake.wait(20)
        self.assertEqual(len(self.sent()), 1)

    def test_out_of_the_head_but_stuck_in_the_tube(self):
        self.start("Unloading Mode", "Unload and eject", 1, 2)
        self.lane(1, tool_loaded=False)
        self.say("AFC_extruder extruder0", tool_start_status=True)
        self.answer()
        self.fake.wait(20)
        self.assertEqual(self.sent(), ["TOOL_UNLOAD LANE=lane1"])

    def test_out_of_the_head_but_not_wound_back(self):
        self.start("Unloading Mode", "Unload", 1)
        self.lane(1, tool_loaded=False)
        self.ace(failed_lane="lane1")
        self.answer()
        self.fake.wait(20)
        self.assertIn("message of the printer", self.line())
        self.press("OK")
        self.start("Unloading Mode", "Eject", 1)  # the old failure doesn't count for it
        self.lane(1, prep=False)
        self.answer()
        self.assertEqual(self.line(), "Done")

    def test_a_load_that_fails_late(self):
        self.start("Loading Mode", "Load", 2, 3)
        self.lane(2, tool_loaded=True)
        self.ace(failed_lane="lane2")
        self.answer()
        self.fake.wait(20)
        self.assertEqual(len(self.sent()), 1)

    def test_a_new_spool_waits_until_it_is_pulled_in(self):
        self.ace(pulling_in=["lane2"])
        self.press("Loading Mode")
        self.select(2)
        self.assertTrue(self.button("Load").p.disabled)
        self.ace()
        self.select(2)
        self.press("Load")
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2"])

    def test_eject_unloads_first(self):
        self.start("Unloading Mode", "Unload and eject", 1, 2)
        self.assertTrue(self.fake.find("text", "Unloading\n+ ejecting"))
        self.lane(1, tool_loaded=False)
        self.answer()
        self.assertEqual(self.sent()[1:], ["LANE_UNLOAD LANE=lane1"])
        self.assertTrue(self.fake.find("text", "Unloading\n+ ejecting"))
        self.lane(1, prep=False)
        self.answer()
        self.assertEqual(self.sent()[2:], ["LANE_UNLOAD LANE=lane2"])

    def test_the_end_of_a_spool_needs_no_eject(self):
        self.lane(1, prep=False)
        self.start("Unloading Mode", "Unload and eject", 1)
        self.lane(1, tool_loaded=False)
        self.answer()
        self.assertEqual(self.sent(), ["TOOL_UNLOAD LANE=lane1"])
        self.assertEqual(self.line(), "Done")

    def test_the_button_says_what_it_does(self):
        self.press("Unloading Mode")
        self.assertTrue(self.button("Unload").p.disabled)
        self.select(1, box="Unload")
        self.button("Unload")
        self.select(2, box="Eject")
        self.button("Unload and eject")
        self.select(1, box="Unload")
        self.press("Eject")
        self.assertEqual(self.sent(), ["LANE_UNLOAD LANE=lane2"])

    def test_not_loaded_is_shown_and_cannot_be_unloaded(self):
        self.press("Unloading Mode")
        self.select(2, 3, box="Unload")
        self.assertTrue(self.button("Unload").p.disabled)
        self.select(2, box="Eject")
        self.button("Eject")
        self.assertEqual([self.shown(text) for text in ("Unload", "Not loaded", "Eject")], [1, 2, 3])
        self.lane(2, tool_loaded=True)  # from Fluidd
        self.button("Unload and eject")

    def test_a_missed_tag_is_read_again_at_once(self):
        self.lane(2, material="")
        self.lane(3, material="")
        self.press("Loading Mode")
        self.assertEqual(self.shown("Read tag"), 2)  # T0 is in its head, and the slot of T3 is empty
        self.select(2, box="Eject")  # there is the button
        self.assertEqual(self.sent(), ["ACE_READ_TAG LANE=lane2"])
        self.assertTrue(self.shown("Reading tag"))
        self.select(3, box="Eject")  # one at a time
        self.select(3)
        self.assertEqual(len(self.sent()), 1)
        self.assertTrue(self.button("Load").p.disabled)
        self.lane(2, material="PETG")
        self.answer()
        self.assertEqual((self.shown("Reading tag"), self.shown("Read tag"), self.line()), (0, 1, "Select the spools"))
        self.select(2)
        self.press("Load")  # both: T2 was selected while it read
        self.assertEqual(self.sent()[1:], ["TOOL_LOAD LANE=lane2"])

    def test_still_no_tag(self):
        self.lane(2, material="")
        for wrong in (None, "its slot is empty"):
            with self.subTest(wrong=wrong):
                self.press("Loading Mode")
                self.select(2, box="Eject")
                self.answer(wrong)
                self.fake.wait(10)
                self.assertEqual(self.line(), "T1 is still not set. The console in Fluidd says why")
                self.select(2)
                self.assertEqual(self.line(), "Select the spools")
                self.assertFalse(self.button("Load").p.disabled)
                self.press("Cancel")

    def test_what_happens_during_a_read(self):
        for what, change in {
            "the page is left": lambda: self.fake.find("page").p.on_close(),
            "cancel": lambda: self.press("Cancel"),
            "a print starts": lambda: self.ace(blocked="Not during a print"),
            "the ACE goes offline": lambda: self.ace(ace_connected=False),
            "the spool is taken out": lambda: self.lane(2, prep=False),
            "it is loaded from Fluidd": lambda: self.lane(2, tool_loaded=True),
            "no answer comes": lambda: self.fake.wait(900),
        }.items():
            for found, wrong in ((True, None), (False, None), (False, "it failed")):
                with self.subTest(what=what, found=found, wrong=wrong):
                    self.setUp()
                    self.lane(2, material="")
                    self.press("Loading Mode")
                    self.select(2, box="Eject")
                    change()
                    if found:
                        self.lane(2, material="PETG")
                    self.answer(wrong)
                    self.fake.wait(10)
                    self.assertEqual(self.sent(), ["ACE_READ_TAG LANE=lane2"])
                    self.assertFalse(self.shown("Reading tag"))
                    # All is as before, and the next load works
                    self.ace()
                    self.lane(2, prep=True, tool_loaded=False)
                    if not self.fake.find("button", "Cancel").p.hidden:
                        self.press("Cancel")
                    self.assertEqual(self.line(), "")
                    self.start("Loading Mode", "Load", 3)
                    self.assertEqual(self.sent()[1:], ["TOOL_LOAD LANE=lane3"])

    def test_a_known_spool_has_no_read_tag(self):
        self.press("Loading Mode")
        self.select(2, box="Eject")  # low on the card: it selects the spool
        self.assertEqual((self.shown("Read tag"), self.sent()), (0, []))
        self.assertFalse(self.button("Load").p.disabled)

    def test_cancel_is_on_the_left(self):
        self.press("Loading Mode")
        buttons = [w.p.text for w in self.fake.widgets.values() if w.kind == "button" and not w.p.hidden]
        self.assertEqual(buttons, ["Cancel", "Load"])

    def test_eject_selects_unload_too(self):
        self.press("Unloading Mode")
        self.select(1, box="Eject")
        self.button("Unload and eject")
        self.select(1, box="Eject")
        self.button("Unload")
        self.select(1, box="Eject")
        self.select(1, box="Unload")
        self.assertTrue(self.button("Unload").p.disabled)

    def test_one_stays_in_the_ace_and_one_comes_out(self):
        self.lane(2, tool_loaded=True)
        self.press("Unloading Mode")
        self.select(1, box="Unload")
        self.select(2, box="Eject")
        self.press("Unload and eject")
        self.lane(1, tool_loaded=False)
        self.answer()
        self.lane(2, tool_loaded=False)
        self.answer()
        self.lane(2, prep=False)
        self.answer()
        self.assertEqual(self.sent(), ["TOOL_UNLOAD LANE=lane1", "TOOL_UNLOAD LANE=lane2", "LANE_UNLOAD LANE=lane2"])
        self.assertEqual(self.line(), "Done")
        self.assertTrue(self.fake.find("text", "Unloaded") and self.fake.find("text", "Ejected"))

    def test_soft_filament_is_left_to_the_user(self):
        self.lane(1, material="tpu 95A")
        self.press("Unloading Mode")
        self.select(1, box="Eject")
        self.assertTrue(self.button("Unload").p.disabled)

    def test_stop_after_this_head(self):
        self.start("Loading Mode", "Load", 2, 3)
        self.press("Stop after this head")
        self.lane(2, tool_loaded=True)
        self.answer()
        self.assertEqual(len(self.sent()), 1)
        self.assertEqual(self.line(), "Stopped")

    def test_a_print_that_starts_in_between(self):
        """Sent during a load, it starts after it, and shows up after the answer."""
        self.start("Loading Mode", "Load", 2, 3)
        self.lane(2, tool_loaded=True)
        self.fake.sent[1].fn(None, None)
        self.fake.wait(1)
        self.ace(blocked="Pause the print first")
        self.fake.wait(20)
        self.assertEqual(len(self.sent()), 1)
        self.assertEqual(self.line(), "Pause the print first. The other spools weren't touched")

    def test_a_load_in_a_pause_brings_the_head_of_the_print_back(self):
        self.say("print_stats", state="paused")
        self.start("Loading Mode", "Load", 2, 3)
        self.lane(2, tool_loaded=True)
        self.answer()
        self.lane(3, tool_loaded=True)
        self.answer()
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2", "TOOL_LOAD LANE=lane3", "ACE_RETURN_HEAD"])
        self.answer()
        self.assertEqual(self.line(), "Done")

    def test_also_after_a_stop(self):
        self.say("print_stats", state="paused")
        self.start("Loading Mode", "Load", 2, 3)
        self.press("Stop after this head")
        self.lane(2, tool_loaded=True)
        self.answer()
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2", "ACE_RETURN_HEAD"])
        self.answer()
        self.assertEqual(self.line(), "Stopped")

    def test_an_unload_in_a_pause_says_what_the_print_needs(self):
        self.say("print_stats", state="paused")
        self.start("Unloading Mode", "Unload", 1)
        self.lane(1, tool_loaded=False)
        self.answer()
        self.answer()
        self.assertIn("before you resume", self.line())

    def test_the_head_does_not_come_back(self):
        self.say("print_stats", state="paused")
        self.start("Loading Mode", "Load", 2)
        self.lane(2, tool_loaded=True)
        self.answer()
        self.assertTrue(self.button("Stop after this head").p.disabled)
        self.answer("T0 stayed in its dock")
        self.assertIn("isn't back", self.line())
        self.fake.wait(1000)
        self.assertEqual(len(self.sent()), 2)  # once is enough

    def test_a_failed_head_change_in_a_pause_is_left_alone(self):
        self.say("print_stats", state="paused")
        self.start("Loading Mode", "Load", 2, 3)
        self.answer("T1 stayed in its dock")
        self.fake.wait(20)
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2"])
        self.assertIn("before you resume", self.line())

    def test_an_answer_that_never_comes_in_a_pause(self):
        self.say("print_stats", state="paused")
        self.start("Loading Mode", "Load", 2, 3)
        self.fake.wait(1000)
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2"])  # nobody knows where the heads are
        self.assertIn("before you resume", self.line())

    def test_a_failed_eject_in_a_pause_brings_it_back(self):
        self.say("print_stats", state="paused")
        self.start("Unloading Mode", "Unload and eject", 1)
        self.lane(1, tool_loaded=False)
        self.answer()
        self.answer("the spool is stuck")
        self.assertEqual(self.sent()[2:], ["ACE_RETURN_HEAD"])

    def test_resumed_just_before_the_head_comes_back(self):
        self.say("print_stats", state="paused")
        self.start("Loading Mode", "Load", 2)
        self.lane(2, tool_loaded=True)
        self.answer()
        self.say("print_stats", state="printing")
        self.answer("Pause the print first")
        self.assertEqual(self.line(), "Done")

    def test_a_failed_load_in_a_pause_brings_it_back_too(self):
        self.say("print_stats", state="paused")
        self.start("Loading Mode", "Load", 2, 3)
        self.answer()
        self.fake.wait(20)
        self.assertEqual(self.sent(), ["TOOL_LOAD LANE=lane2", "ACE_RETURN_HEAD"])
        self.assertIn("Bringing back", self.line())
        self.answer()
        self.assertIn("weren't touched", self.line())

    def test_a_print_or_no_ace_closes_the_modes(self):
        self.press("Loading Mode")
        self.ace(blocked="Pause the print first")
        self.assertTrue(self.button("Loading Mode").p.disabled)
        self.assertEqual(self.line(), "Pause the print first")
        self.ace(ace_connected=False)
        self.assertTrue(self.button("Unloading Mode").p.disabled)

    def test_a_spool_taken_out_is_no_longer_selected(self):
        self.press("Loading Mode")
        self.select(2)
        self.lane(2, prep=False)
        self.assertTrue(self.button("Load").p.disabled)

    def test_leaving_the_page(self):
        page = self.fake.find("page")
        self.start("Loading Mode", "Load", 2)
        page.p.on_close(page)
        self.button("Stop after this head")  # the work goes on
        self.lane(2, tool_loaded=True)
        self.answer()
        page.p.on_close(page)
        self.button("Loading Mode")

    def test_it_says_which_folder_it_is(self):
        folder = json.loads((ROOT / "opencreator-plugin.json").read_text())["happyscreen"]
        self.assertTrue((ROOT / folder / "plugin.json").is_file())


if __name__ == "__main__":
    unittest.main()
