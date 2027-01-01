-- Load, unload or eject several spools of the ACE, one head after the other.
-- It sends the same commands as the buttons in Fluidd. This file only keeps the
-- order, and checks each head before it goes on to the next one. ACE_HEADS_FREE
-- stops a command that comes up when a print has started or gone on meanwhile.

local STEP_S = 900  -- the longest wait for one command, if its answer got lost
local SETTLE_S = 2  -- after an answer, until the status shows a print that waited for it
local LOOKS = 6     -- more seconds until the lane shows what the command has done

local spools = {}  -- by slot: name, ui (its card), and what the printer says
local unit = {}    -- the ACE, as AFC has it
local unit_name
local mode = "spools"  -- or loading, unloading, running, finished
local paused = false
local queue, at, total = {}, 0, 0  -- the spools still to do, and "at" of "total"
local action, stopped, note
local reading  -- the spool whose tag is read again
local leave, touch, read_tag

-- What can be done: done is the text on a spool after it. run comes further down
local LOAD = {doing = "Loading", done = "Loaded"}
local UNLOAD = {doing = "Unloading", done = "Unloaded", empties = true}
local EJECT = {doing = "Ejecting", done = "Ejected", empties = true}  -- and unload it first

-- What can be done with a spool

local function loaded(s) return s.lane.tool_loaded end
local function empty(s) return not s.lane.prep and not loaded(s) end

-- A new spool: the ACE refuses to load it until it's in its place
local function pulling_in(s)
  for _, name in ipairs(unit.pulling_in or {}) do
    if name == s.name then
      return true
    end
  end
  return false
end

-- Filament that is too soft: the driver leaves it to the user
local function by_hand(s)
  for _, name in ipairs(unit.no_auto_unload or {}) do
    if loaded(s) and (s.lane.material or ""):upper():sub(1, #name) == name then
      return true
    end
  end
  return false
end

-- The checkboxes of a spool. s.pick is the one that is selected
local function choices(s)
  if s == reading then
    return {}
  elseif mode == "loading" then
    return s.lane.prep and not loaded(s) and not pulling_in(s) and {LOAD} or {}
  elseif mode ~= "unloading" or empty(s) or by_hand(s) then
    return {}
  end
  return loaded(s) and {UNLOAD, EJECT} or {EJECT}
end

-- Its tag was missed, or it has none
local function unknown(s) return (s.lane.material or "") == "" end
local function can_read(s) return mode == "loading" and unknown(s) and #choices(s) > 0 end

local function has(list, what)
  return list[1] == what or list[2] == what
end

local function why_not()
  if #spools == 0 or not unit_name then
    return "There is no ACE with ace2k"
  elseif unit.ace_connected == false then
    return "The ACE isn't connected"
  end
  return unit.blocked
end

-- The page

local CARD, GAP, HEIGHT = 94, 8, 145
local page = ui.page {title = "Multi Load", on_close = function() leave() end}
local line = page:text {text = "", size = 11, align = "center", colour = "dim"}
local stage = page:stage {
  width = 4 * CARD + 3 * GAP, height = HEIGHT, share = 0.7, colour = "page",
  on_touch = function(_, x, y, down) touch(x, y, down) end,
}
local row = page:row()
local buttons = {}
local function button(name, text, colour, on_tap)
  buttons[name] = row:button {text = text, colour = colour, on_tap = on_tap}
end
local tile = ui.tile {id = "spools", title = "Multi Load", icon = "spool", page = page}

local EJECT_Y = 119  -- its checkbox is below the one for Unload. Read tag is there too

local function checkbox(x, y, size, label)
  local parts = {
    stage:rect {x = x, y = y, w = size, h = size, radius = 5, colour = "text", hidden = true},
    stage:rect {x = x + 2, y = y + 2, w = size - 4, h = size - 4, radius = 4, colour = "surface", hidden = true},
    stage:text {x = x + size + 5, y = y + size / 2 - 6.5, size = 11, text = label or "", colour = "text", hidden = true},
  }
  local tick = stage:text {x = x + size / 2, y = y + size * 0.21, size = size / 2, align = "center", text = "\239\128\140", hidden = true}
  return function(shown, selected, off)  -- off: why it can't be selected
    for _, part in ipairs(parts) do
      part:set("hidden", not shown)
    end
    parts[1]:set("colour", off and "dim" or "text")
    parts[3]:set {text = off or label or "", colour = off and "dim" or "text"}
    parts[2]:set("colour", selected and "accent" or "surface")
    tick:set("hidden", not (shown and selected))
  end
end

local function card(i)
  local x = (i - 1) * (CARD + GAP)
  local middle = x + CARD / 2
  local function text(y, size, colour)
    return stage:text {x = middle, y = y, size = size, align = "center", text = "", colour = colour}
  end
  local function disc(r, colour)
    return stage:circle {x = middle - r, y = 46 - r, r = r, colour = colour}
  end
  local c = {}
  c.edge = stage:rect {x = x, y = 0, w = CARD, h = HEIGHT, radius = 6, colour = "accent", hidden = true}
  stage:rect {x = x + 1.5, y = 1.5, w = CARD - 3, h = HEIGHT - 3, radius = 5, colour = "surface"}
  c.tool = text(4, 11, "dim")
  disc(25, "dim")
  c.disc = disc(23.5, "card")
  disc(9, "surface")
  disc(4, "dim")
  c.material = text(76, 13, "text")
  c.state = text(106, 11, "dim")
  c.load = checkbox(middle - 14, 102, 28)
  c.load_unknown = checkbox(x + 8, EJECT_Y - 24, 20, "Load")  -- with Read tag below it
  c.read = stage:rect {x = x + 8, y = EJECT_Y + 1, w = CARD - 16, h = 20, radius = 5, colour = "accent", hidden = true}
  c.read_text = text(EJECT_Y + 4.5, 11, "text")
  c.unload = checkbox(x + 8, EJECT_Y - 24, 20, "Unload")
  c.eject = checkbox(x + 8, EJECT_Y, 20, "Eject")
  return c
end

local function state_of(s)
  if s == reading then
    return "Reading tag", "accent"
  elseif s.result then
    return s.result, s.colour
  elseif empty(s) then
    return "", "dim"
  elseif loaded(s) then
    if mode == "unloading" and by_hand(s) then
      return "Unload by hand", "dim"
    end
    return "Loaded", "success"
  end
  return pulling_in(s) and "Pulling in" or "Ready", "dim"
end

local function show_card(s)
  local lane, c = s.lane, s.card
  local list = choices(s)
  local state, colour = state_of(s)
  local filament = (lane.color or ""):match("^#?(%x%x%x%x%x%x)$")
  c.tool:set("text", (lane.map or {})[1] or "")
  c.disc:set("colour", empty(s) and "card" or filament and "#" .. filament or "dim")
  c.material:set {
    text = empty(s) and "Empty" or unknown(s) and "Not set" or lane.material:sub(1, 14),
    colour = empty(s) and "dim" or "text",
  }
  c.state:set {text = #list > 0 and "" or state, colour = colour}
  c.load(has(list, LOAD) and not unknown(s), s.pick)
  c.load_unknown(can_read(s), s.pick)
  c.unload(has(list, EJECT), s.pick and loaded(s), not loaded(s) and "Not loaded" or nil)  -- Eject needs it too
  c.eject(has(list, EJECT), s.pick == EJECT)
  c.read:set {hidden = not can_read(s), colour = reading and "card" or "accent"}
  c.read_text:set {text = can_read(s) and "Read tag" or "", colour = reading and "dim" or "text"}
  c.edge:set("hidden", not (s.pick or s.active or s == reading))
end

local TITLES = {loading = "Loading Mode", unloading = "Unloading Mode"}
local SHOWN = {
  spools = {"to_loading", "to_unloading"},
  loading = {"cancel", "go"},
  unloading = {"cancel", "go"},
  running = {"stop"},
  finished = {"ok"},
}

local function line_text()
  if mode == "loading" or mode == "unloading" then
    if note or reading then
      return note or "Reading the tag takes about 30 seconds"
    end
    for _, s in ipairs(spools) do
      if #choices(s) > 0 then
        return "Select the spools"
      end
    end
    return mode == "loading" and "No spool is ready to load" or "There is nothing to unload"
  elseif mode == "running" then
    return note or stopped and "Stops after this head" or ("%d of %d"):format(at, total)
  end
  return note or why_not() or ""
end

-- What the button will do with the selected spools, or nil
local function go_text()
  local load, unload, eject
  for _, s in ipairs(spools) do
    load = load or s.pick == LOAD
    unload = unload or s.pick and loaded(s)
    eject = eject or s.pick == EJECT
  end
  return load and "Load" or unload and eject and "Unload and eject" or unload and "Unload" or eject and "Eject" or nil
end

local function show()
  if (mode == "loading" or mode == "unloading") and why_not() then
    mode, note = "spools", nil
  end
  local count = 0
  for _, s in ipairs(spools) do
    s.pick = has(choices(s), s.pick) and s.pick or nil
    count = count + (loaded(s) and 1 or 0)
    show_card(s)
  end
  page:set("title", TITLES[mode] or "Multi Load")
  line:set("text", line_text())
  local on = {}
  for _, name in ipairs(SHOWN[mode]) do
    on[name] = true
  end
  for name, b in pairs(buttons) do
    b:set("hidden", not on[name])
  end
  local blocked = why_not() ~= nil
  buttons.to_loading:set("disabled", blocked)
  buttons.to_unloading:set("disabled", blocked)
  local go = go_text()
  buttons.go:set {text = go or mode == "loading" and "Load" or "Unload", disabled = not go or reading ~= nil}
  buttons.stop:set("disabled", stopped or note ~= nil)
  tile:set("value", mode == "running" and ("%s %d/%d"):format(action.doing, at, total)
                    or count .. " loaded")
end

local function clear()
  for _, s in ipairs(spools) do
    s.pick, s.result = nil, nil
  end
end

local function enter(next_mode)
  mode, note = next_mode, nil
  clear()
  show()
end

function leave()
  if mode ~= "running" then
    enter("spools")
  end
end

local held = false  -- a finger that stays says so again and again
function touch(x, y, down)
  local s = spools[math.floor(x / (CARD + GAP)) + 1]
  local list = s and choices(s) or {}
  if down and not held and #list > 0 then
    local low = y >= EJECT_Y - 2
    local what = mode == "loading" and LOAD or low and EJECT or UNLOAD
    note = nil
    if low and can_read(s) then
      read_tag(s)
    elseif s.pick == EJECT and loaded(s) then  -- without Unload there is no Eject
      s.pick = what == EJECT and UNLOAD or nil
    elseif has(list, what) then
      s.pick = s.pick ~= what and what or nil
    end
    show()
  end
  held = down
end

-- The work

-- Send a command and call fn(fine, wrong) once it's clear how it went. wrong: it
-- was answered with an error, or not at all
local function run(send, done, fn)
  local over, late = false, nil
  local function close(fine, wrong)
    if not over then
      over = true
      late.stop()
      fn(fine, wrong)
    end
  end
  late = after(STEP_S, function() close(false, true) end)
  send(function(_, wrong)
    -- A load or unload that failed is answered like one that worked. So the
    -- lane has to say it, and that comes a little later
    local looks = 0
    local function look()
      if wrong or looks == LOOKS then
        close(false, wrong)
      elseif done() then
        close(true)
      else
        looks = looks + 1
        after(1, look)
      end
    end
    after(SETTLE_S, look)
  end)
end

-- A tag that was missed when the spool went in. The ACE winds it back and forward
function read_tag(s)
  if reading then return end
  reading = s
  run(function(fn) printer.gcode("ACE_HEADS_FREE\nACE_READ_TAG LANE=" .. s.name, fn) end, function() return not unknown(s) end, function(fine)
    reading = nil
    if not fine and mode == "loading" then
      note = ("%s is still not set. The console in Fluidd says why"):format((s.lane.map or {})[1] or s.name)
    end
    show()
  end)
end

-- RESUME needs the head that the print was paused with. stay: leave the heads alone
local function finish(text, stay)
  for _, s in ipairs(queue) do
    s.result = nil
  end
  queue = {}
  local function over(fine)
    mode, note = "finished", (fine or not paused) and text or "The head of the print isn't back. Look at the message of the printer"
    show()
  end
  if not paused or stay then
    over(true)
    return
  end
  note = "Bringing back the head of the print"
  show()
  run(function(fn) printer.gcode("ACE_HEADS_FREE\nACE_RETURN_HEAD", fn) end, function() return true end, over)
end

local function step(s, doing, send, done, go_on)
  s.result, s.colour = s.both and "Unloading\n+ ejecting" or doing, "accent"
  show()
  run(function(fn) send(s.name, fn) end, function() return done(s) end, function(fine, wrong)
    if fine then
      go_on()
      return
    end
    s.active, s.result, s.colour = false, "Failed", "danger"
    if wrong and paused and doing ~= "Ejecting" then  -- an eject moves no head
      -- It can be the head change, and then the printer has switched all heaters off
      finish("Check the heads and the bed temperature before you resume", true)
      return
    end
    finish(#queue > 0 and "It stopped here. The other spools weren't touched" or "Look at the message of the printer")
  end)
end

-- A load or unload can fail late, with the head already loaded or free
local function failed(s) return unit.failed_lane == s.name end
local function is_in(s) return loaded(s) and not failed(s) end
local function is_out(s) return not loaded(s) and not s.at_head and not failed(s) end

-- In a pause the head would stay hot in its dock. RESUME heats what the print needs
function LOAD.run(s, go_on)
  local heater = s.lane.extruder:gsub("^extruder0$", "extruder")
  step(s, "Loading", function(lane, fn)
    printer.gcode(("ACE_HEADS_FREE\nTOOL_LOAD LANE=%s\nSET_HEATER_TEMPERATURE HEATER=%s TARGET=0"):format(lane, heater), fn)
  end, is_in, go_on)
end
function UNLOAD.run(s, go_on)
  step(s, "Unloading", function(lane, fn) printer.gcode("ACE_HEADS_FREE\nTOOL_UNLOAD LANE=" .. lane, fn) end, is_out, go_on)
end
local function wind_out(s, go_on)
  step(s, "Ejecting", function(lane, fn) printer.gcode("ACE_HEADS_FREE\nLANE_UNLOAD LANE=" .. lane, fn) end, empty, go_on)
end
function EJECT.run(s, go_on)
  if not loaded(s) then
    wind_out(s, go_on)
    return
  end
  UNLOAD.run(s, function()
    if empty(s) then  -- it was the end of a spool
      go_on()
    else
      wind_out(s, go_on)
    end
  end)
end

local function next_head()
  local s = table.remove(queue, 1)
  at, s.active, action = at + 1, true, s.action
  s.both = action == EJECT and loaded(s)
  action.run(s, function()
    s.active, s.result, s.colour = false, action.done, "success"
    if #queue > 0 and not why_not() then
      next_head()
    elseif #queue > 0 then
      finish(why_not() .. ". The other spools weren't touched")
    elseif paused and action.empties then
      finish("Load what the print needs before you resume")
    else
      finish(stopped and "Stopped" or "Done")
    end
  end)
end

local function begin()
  local list = {}
  for _, s in ipairs(spools) do
    if s.pick then
      s.action, s.result, s.colour = s.pick, "Waiting", "dim"
      list[#list + 1] = s
    end
  end
  if #list == 0 then return end
  mode, note = "running", nil
  queue, at, total, stopped = list, 0, #list, false
  next_head()
end

button("to_loading", "Loading Mode", "accent", function() enter("loading") end)
button("to_unloading", "Unloading Mode", "accent", function() enter("unloading") end)
button("cancel", "Cancel", "card", function() enter("spools") end)
button("go", "Load", "accent", begin)
button("stop", "Stop after this head", "card", function()
  for _, s in ipairs(queue) do
    s.result = nil
  end
  queue, stopped = {}, true
  show()
end)
button("ok", "OK", "accent", function() enter("spools") end)

-- What the printer says

local function follow(names)
  for i, name in ipairs(names) do
    if i > 4 then
      break
    end
    local s = {name = name, lane = {}, card = card(i)}
    spools[i] = s
    printer.watch("AFC_lane " .. name, {"tool_loaded", "prep", "material", "color", "map", "extruder"}, function(lane)
      s.lane = lane
      if lane.extruder and not s.head then
        s.head = printer.watch("AFC_extruder " .. lane.extruder, "tool_start_status", function(head)
          s.at_head = head.tool_start_status
        end)
      end
      show()
    end)
  end
end

printer.watch("AFC", "units", function(afc)
  local before = unit_name
  unit_name = nil
  for _, name in ipairs(afc.units or {}) do
    unit_name = unit_name or name:match("^ACE2K (.+)$")
  end
  if unit_name and unit_name ~= before then
    printer.watch("AFC_ACE2K " .. unit_name, {"lanes", "ace_connected", "no_auto_unload", "pulling_in", "failed_lane", "blocked"}, function(now)
      unit = now
      if #spools == 0 then
        follow(now.lanes or {})
      end
      show()
    end)
  end
  show()
end)
printer.watch("print_stats", "state", function(print)
  paused = print.state == "paused"
end)
show()
