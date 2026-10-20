-- bridge.lua -- the MAME-side half of the agentic-utopia bridge.
--
-- Ported from agentic-pac-man's bridge.lua; read that file's header for the full
-- story of why the loop is shaped like this. The short version:
--
--   * An -autoboot_script runs in a coroutine, so a straight-line loop around
--     emu.wait_next_frame() is safe. Pausing from a frame notifier is NOT (the
--     notifier keeps firing while paused).
--   * MAME is single-threaded, so a non-yielding wait freezes emulation exactly.
--
-- What is different for Utopia:
--
--   * Two controllers. Each side (L = left/player 1, R = right/player 2) has a
--     held disc direction and at most one pulsed key at a time.
--   * The CP1610 is word-addressed: space:read_u16(addr) takes the CP1610 word
--     address directly (verified in step 0, PLAN.md section 7.1).
--   * The disc defaults to "Analog" emulation, which ignores the 16 digital disc
--     fields. It is switched to "Digital" before anything else.
--   * Frames are stamped from the screen's own frame counter, not a Lua counter.
--     In `realtime` the loop yields while waiting, frames keep passing, and a Lua
--     counter would fall behind. Every input change is reported with that frame
--     number, because replay (and so MP4 rendering) needs exact frames: a one-frame
--     shift of an early input changes the whole game (step 0).
--
-- Lua does I/O only. Python decodes everything.

local HOST        = os.getenv("UTOPIA_BRIDGE_HOST") or "127.0.0.1"
local PORT        = tonumber(os.getenv("UTOPIA_BRIDGE_PORT") or "8901")
local MECHANISM   = os.getenv("UTOPIA_BRIDGE_MECHANISM") or "realtime"
local FRAME_SKIP  = math.max(1, tonumber(os.getenv("UTOPIA_BRIDGE_FRAME_SKIP") or "1"))
local PROTOCOL    = 1

-- Frames to hold a pulsed key. The game reads input on its 20 Hz tick (every 3
-- frames), so a pulse must span at least one tick. 6 worked throughout step 0.
local PRESS_FRAMES = tonumber(os.getenv("UTOPIA_BRIDGE_PRESS_FRAMES") or "6")

-- See agentic-pac-man: pause only after a slow wait, never per frame.
local PAUSE_AFTER_S = tonumber(os.getenv("UTOPIA_BRIDGE_PAUSE_AFTER") or "0.1")

-- Guard against a dead peer wedging MAME. Generous, because an LLM strategist can
-- legitimately take tens of seconds in lockstep. Lockstep gets 30 minutes: in a
-- 30-round game the planner's two-level plans (twice over, with a Haiku seat) on a
-- loaded machine passed 300 s, and so did one slow API call, ending two games.
local WAIT_TIMEOUT_S = tonumber(os.getenv("UTOPIA_BRIDGE_WAIT_TIMEOUT")
                                or (MECHANISM == "realtime" and "300" or "1800"))

-- ---------------------------------------------------------------------------
-- Minimal JSON (same subset and reasons as agentic-pac-man)
-- ---------------------------------------------------------------------------

local function esc(s)
  s = s:gsub('[%c"\\]', function(c)
    if     c == '"'  then return '\\"'
    elseif c == '\\' then return '\\\\'
    elseif c == '\n' then return '\\n'
    elseif c == '\r' then return '\\r'
    elseif c == '\t' then return '\\t'
    else return string.format('\\u%04x', c:byte()) end
  end)
  return s
end

local encode

local function encode_value(v)
  local t = type(v)
  if t == "nil"     then return "null"
  elseif t == "boolean" then return v and "true" or "false"
  elseif t == "number"  then
    if v == math.floor(v) and math.abs(v) < 2^53 then return string.format("%d", v) end
    return string.format("%.17g", v)
  elseif t == "string"  then return '"' .. esc(v) .. '"'
  elseif t == "table"   then return encode(v)
  else error("cannot encode a " .. t) end
end

encode = function(t)
  if #t > 0 or next(t) == nil then
    local parts = {}
    for i = 1, #t do parts[i] = encode_value(t[i]) end
    return "[" .. table.concat(parts, ",") .. "]"
  end
  local parts, n = {}, 0
  for k, v in pairs(t) do
    n = n + 1
    parts[n] = '"' .. esc(tostring(k)) .. '":' .. encode_value(v)
  end
  return "{" .. table.concat(parts, ",") .. "}"
end

--- Decode one flat JSON object of string/number/bool/null values. Python only
--- ever sends flat objects, which is why actions use l_disc / r_press style keys.
local function decode_flat(s)
  local obj = {}
  for key, raw in s:gmatch('"([^"]+)"%s*:%s*([^,{}%[%]]+)') do
    raw = raw:gsub("^%s+", ""):gsub("%s+$", "")
    if raw:sub(1, 1) == '"' then
      obj[key] = raw:sub(2, -2)
    elseif raw == "true" then obj[key] = true
    elseif raw == "false" then obj[key] = false
    elseif raw == "null" then obj[key] = nil
    else obj[key] = tonumber(raw) or raw end
  end
  return obj
end

-- ---------------------------------------------------------------------------
-- MAME API (0.289). Feature-detected so a different MAME fails loudly.
-- ---------------------------------------------------------------------------

local api = {}

local machine = manager.machine
if not machine then error("bridge.lua: manager.machine missing; MAME 0.289 or newer is required") end
api.machine = "manager.machine"

if not emu.wait_next_frame then error("bridge.lua: emu.wait_next_frame missing; MAME 0.289 or newer is required") end
local next_frame = emu.wait_next_frame
api.wait_frame = "emu.wait_next_frame"

local next_update
if emu.wait_next_update then
  next_update = emu.wait_next_update; api.wait_update = "emu.wait_next_update"
elseif emu.wait then
  next_update = function() emu.wait(0) end; api.wait_update = "emu.wait(0)"
else
  error("bridge.lua: this MAME has no emu.wait_next_update() or emu.wait()")
end

local pause_emu, unpause_emu
if type(emu.pause) == "function" and type(emu.unpause) == "function" then
  pause_emu, unpause_emu = emu.pause, emu.unpause; api.pause = "emu.pause/emu.unpause"
else
  api.pause = "none"
end

local screen = machine.screens[":screen"]
if not screen then error("bridge.lua: no :screen; is this really intv?") end
local function frame_now() return screen:frame_number() end
api.frame = "screen:frame_number"

local cpu = machine.devices[":maincpu"]
if not cpu then error("bridge.lua: no :maincpu device; is this really intv?") end
local space = cpu.spaces["program"]
if not space then error("bridge.lua: :maincpu has no program space") end

local function read_u16(addr)
  local ok, v = pcall(function() return space:read_u16(addr) end)
  return ok and v or 0
end

-- ---------------------------------------------------------------------------
-- Input binding: every field of both hand controllers, by side and MAME name.
-- ---------------------------------------------------------------------------

local SIDE_TAGS = { L = "iopt_left_ctrl", R = "iopt_right_ctrl" }
local fields = { L = {}, R = {} }        -- side -> MAME field name -> ioport_field
local disc_names = {}                    -- MAME names of the 16 disc directions
local disc_mode = { L = "unbound", R = "unbound" }

for tag, port in pairs(machine.ioport.ports) do
  for side, needle in pairs(SIDE_TAGS) do
    if tag:find(needle, 1, true) then
      if tag:find("OPTIONS", 1, true) then
        for _, f in pairs(port.fields) do
          f.user_value = 0   -- 0 = Digital, 1 = Analog (the default)
          disc_mode[side] = (f.user_value == 0) and "digital" or "analog"
        end
      elseif tag:find("DISC_DG", 1, true) then
        for name, f in pairs(port.fields) do
          fields[side][name] = f
          if side == "L" then disc_names[#disc_names + 1] = name end
        end
      elseif tag:find("KEYPAD", 1, true) then
        for name, f in pairs(port.fields) do fields[side][name] = f end
      end
      -- DISC_AN_X / DISC_AN_Y are the analog disc; unused once Digital is set.
    end
  end
end

local is_disc = {}
for _, name in ipairs(disc_names) do is_disc[name] = true end

local function bound_names(side)
  local names = {}
  for name in pairs(fields[side]) do names[#names + 1] = name end
  table.sort(names)
  return names
end

-- ---------------------------------------------------------------------------
-- Watched words. Python supplies them ("name:hexaddr,..."); none are known yet,
-- which is step 3's job. Read and shipped raw.
-- ---------------------------------------------------------------------------

local WATCH = {}
local watch_env = os.getenv("UTOPIA_BRIDGE_WATCH")
if watch_env and #watch_env > 0 then
  for name, addr in watch_env:gmatch("([%w_]+):([%x]+)") do WATCH[name] = tonumber(addr, 16) end
end

local function read_watch()
  local raw = {}
  for name, addr in pairs(WATCH) do raw[name] = read_u16(addr) end
  return raw
end

-- Whole RAM ranges shipped with every state packet ("lo-hi,lo-hi" in hex), as 4
-- hex digits per word. The full game state needs ~600 words (step 3), far too many
-- for named watches.
local RANGES = {}
local ranges_env = os.getenv("UTOPIA_BRIDGE_RANGES")
if ranges_env and #ranges_env > 0 then
  for lo, hi in ranges_env:gmatch("(%x+)-(%x+)") do
    RANGES[#RANGES + 1] = { tonumber(lo, 16), tonumber(hi, 16) }
  end
end

local function read_ranges()
  local out = {}
  for _, rg in ipairs(RANGES) do
    local words = {}
    for addr = rg[1], rg[2] do words[#words + 1] = string.format("%04x", read_u16(addr)) end
    out[string.format("%04x", rg[1])] = table.concat(words)
  end
  return out
end

-- ---------------------------------------------------------------------------
-- Socket
-- ---------------------------------------------------------------------------

local sock = emu.file("rw")
local rx = ""

do
  local target = string.format("socket.%s:%d", HOST, PORT)
  local err = sock:open(target)
  if err ~= nil and err ~= 0 then
    error(string.format("bridge.lua: cannot connect to %s (%s)", target, tostring(err)))
  end
end

--- Failures swallowed deliberately; see agentic-pac-man (the farewell races a
--- closed socket, and an error here would take MAME down).
local function send(tbl)
  pcall(function() sock:write(encode(tbl) .. "\n") end)
end

-- A gap this long between two passes of the wait loop is a suspension (see await_action).
local SUSPEND_GAP_S = 5

-- Spins of a non-yielding wait between full garbage collections (see await_action).
local GC_EVERY_SPINS = 100000

local function log(level, msg)
  send({ type = "log", level = level, msg = msg })
end

local function try_read_line()
  local nl = rx:find("\n", 1, true)
  if not nl then
    local chunk = sock:read(4096)
    if chunk and #chunk > 0 then rx = rx .. chunk end
    nl = rx:find("\n", 1, true)
    if not nl then return nil end
  end
  local line = rx:sub(1, nl - 1)
  rx = rx:sub(nl + 1)
  return line
end

-- ---------------------------------------------------------------------------
-- Input application and the input-event log
-- ---------------------------------------------------------------------------

local disc = { L = "NONE", R = "NONE" }  -- held until changed
local press = { L = nil, R = nil }       -- { key = "6", until_frame = n }
local applied = { L = {}, R = {} }       -- field name -> 0/1 as last applied
local events = {}                        -- "frame side field value", since last state

-- Replay mode (step 7): UTOPIA_BRIDGE_REPLAY names a match's inputs.jsonl. Every
-- input field is then set from that log, on exactly the frame it was logged, and
-- Python's actions are ignored (reads, snapshots and quit still work). A logged
-- event at frame F was applied when frame_now() == F, which is when this applies it.
local REPLAY_PATH = os.getenv("UTOPIA_BRIDGE_REPLAY")
local replay = nil         -- list of { frame, side, name, on }, in order
local replay_next = 1
local replay_state = { L = {}, R = {} }
if REPLAY_PATH and #REPLAY_PATH > 0 then
  replay = {}
  for line in io.lines(REPLAY_PATH) do
    local f = tonumber(line:match('"frame"%s*:%s*(%d+)'))
    local side = line:match('"side"%s*:%s*"(%a)"')
    local name = line:match('"input"%s*:%s*"([^"]+)"')
    local on = line:match('"on"%s*:%s*(%a+)') == "true"
    if f and side and name then replay[#replay + 1] = { f, side, name, on and 1 or 0 } end
  end
  table.sort(replay, function(a, b) return a[1] < b[1] end)
end

-- In realtime, inputs applied while waiting run on MAME's UI update tick, where
-- the screen's frame counter already reads one more than the frame boundary the
-- input really lands on (measured in step 7: a realtime log replayed identically
-- only with every stamp shifted back by one). So stamp those one frame earlier.
-- Lockstep stamps (applied right after wait_next_frame) need no correction.
local in_update_tick = false
local function input_frame()
  return frame_now() - (in_update_tick and 1 or 0)
end

local function apply_inputs()
  local now = input_frame()
  if replay then
    while replay_next <= #replay and replay[replay_next][1] <= now do
      local e = replay[replay_next]
      replay_state[e[2]][e[3]] = e[4]
      replay_next = replay_next + 1
    end
  end
  for side, side_fields in pairs(fields) do
    local p = press[side]
    if p and now >= p.until_frame then press[side] = nil; p = nil end
    for name, f in pairs(side_fields) do
      local on
      if replay then on = replay_state[side][name] or 0
      elseif is_disc[name] then on = (name == disc[side]) and 1 or 0
      else on = (p ~= nil and p.key == name) and 1 or 0 end
      -- Re-applied every frame (agentic-pac-man found inputs must be), but only
      -- a change is logged.
      f:set_value(on)
      if (applied[side][name] or 0) ~= on then
        events[#events + 1] = string.format("%d %s %s %d", now, side, name, on)
        applied[side][name] = on
      end
    end
  end
end

--- Act on one decoded packet. Returns (keep_running, still_owed_an_action).
local function apply_action(act)
  local kind = act.type
  if kind == "quit" then
    send({ type = "bye", reason = "quit requested" })
    return false, false
  elseif kind == "read" then
    -- Range read as a hex blob, 4 hex digits per 16-bit word.
    local lo, hi = act.lo or 0, act.hi or -1
    local words = {}
    for addr = lo, hi do words[#words + 1] = string.format("%04x", read_u16(addr)) end
    send({ type = "peek", frame = frame_now(), base = lo, hex = table.concat(words) })
    return true, true
  elseif kind == "snap" then
    machine.video:snapshot()
    send({ type = "log", level = "info", msg = string.format("snapshot at frame %d", frame_now()) })
    return true, true
  elseif kind == "action" then
    if replay then return true, false end  -- inputs come from the log
    for side, prefix in pairs({ L = "l_", R = "r_" }) do
      local d = act[prefix .. "disc"]
      if d ~= nil then
        if d == "NONE" or is_disc[d] then disc[side] = d
        else log("warn", "unknown disc direction " .. tostring(d)) end
      end
      local k = act[prefix .. "press"]
      if k ~= nil and k ~= "" then
        if fields[side][k] and not is_disc[k] then
          local n = tonumber(act[prefix .. "press_frames"]) or PRESS_FRAMES
          press[side] = { key = k, until_frame = input_frame() + n }
        else
          log("warn", "unknown key " .. tostring(k))
        end
      end
    end
    -- Apply now, not after the next frame: in realtime the action may land
    -- mid-wait, and the frame it takes effect on is the one logged.
    apply_inputs()
    return true, false
  end
  log("warn", "ignoring unknown packet type: " .. tostring(kind))
  return true, false
end

-- ---------------------------------------------------------------------------
-- Handshake
-- ---------------------------------------------------------------------------

if MECHANISM == "pause" and pause_emu == nil then MECHANISM = "block" end

send({
  type         = "hello",
  protocol     = PROTOCOL,
  mame_version = emu.app_version(),
  game         = machine.system and machine.system.name or "unknown",
  mechanism    = MECHANISM,
  press_frames = PRESS_FRAMES,
  replay       = replay and #replay or nil,
  disc_mode    = disc_mode,
  inputs       = { L = bound_names("L"), R = bound_names("R") },
  api          = api,
})

if MECHANISM == "realtime" then
  log("info", "realtime mechanism: emulation keeps advancing while Python decides")
end

-- ---------------------------------------------------------------------------
-- Main loop
-- ---------------------------------------------------------------------------

local stopped = false

local function send_state()
  local ev = events
  events = {}
  send({
    type   = "state",
    frame  = frame_now(),
    raw    = read_watch(),
    ram    = (#RANGES > 0) and read_ranges() or nil,
    disc   = { L = disc.L, R = disc.R },
    events = ev,
    paused = machine.paused and true or false,
  })
end

local function await_action()
  -- os.time(), not os.clock(): see agentic-pac-man (CPU time runs ahead of wall
  -- clock in a tight spin).
  local started = os.time()
  local last = started
  local paused = false
  local spins = 0
  while not stopped do
    local line = try_read_line()
    if line then
      local ok, keep_waiting = apply_action(decode_flat(line))
      if not ok then stopped = true; break end
      if not keep_waiting then break end
    else
      -- The loop comes round at least every frame, so a longer gap means the
      -- machine slept or MAME was frozen. That time isn't Python being slow, and
      -- counting it would end the game on wake, so leave it out of the wait.
      local now = os.time()
      if now - last > SUSPEND_GAP_S then started = started + (now - last) end
      last = now
      local waited = now - started
      if waited > WAIT_TIMEOUT_S then
        log("error", string.format("no action from Python within %.0fs; shutting down", WAIT_TIMEOUT_S))
        stopped = true
        break
      end
      if MECHANISM == "realtime" then
        -- Emulation keeps running. Keep applying inputs so a pulse is released
        -- on time and its release is logged on the right frame.
        next_update()
        in_update_tick = true
        apply_inputs()
      elseif MECHANISM == "pause" and waited > PAUSE_AFTER_S then
        if not paused then pause_emu(); paused = true end
        next_update()
      else
        -- block: tight loop, no yield, emulation frozen. It spins millions of times
        -- a second, and the garbage from each empty read outruns Lua's incremental
        -- collector (about 85 MB a second of MAME's memory): long lockstep waits in
        -- 16 games at once grew the MAMEs to 508 GB and panicked the machine. So
        -- collect as we go; the heap then stays under 30 MB.
        spins = spins + 1
        if spins % GC_EVERY_SPINS == 0 then collectgarbage("collect") end
      end
    end
  end
  if paused then unpause_emu() end
end

-- Segmented video (step 7): with UTOPIA_BRIDGE_SEGMENT_FRAMES = N, record from the
-- first frame into <prefix>NNNN.avi in the snapshot directory, starting a new file
-- every N frames. Python converts each finished segment while emulation goes on and
-- deletes it, so the uncompressed video never piles up (a pipe can't be used: MAME's
-- AVI writer patches its header at the end).
local SEG_FRAMES = tonumber(os.getenv("UTOPIA_BRIDGE_SEGMENT_FRAMES") or "0")
local SEG_PREFIX = os.getenv("UTOPIA_BRIDGE_SEGMENT_PREFIX") or "segment"
local seg_index, seg_start = -1, 0
local function segment_name(i) return string.format("%s%04d.avi", SEG_PREFIX, i) end
local function roll_segment(now)
  if SEG_FRAMES <= 0 then return end
  if seg_index < 0 or now - seg_start >= SEG_FRAMES then
    if seg_index >= 0 then machine.video:end_recording() end
    seg_index, seg_start = seg_index + 1, now
    machine.video:begin_recording(segment_name(seg_index), "avi")
  end
end

local last_exchange = -FRAME_SKIP
while not stopped do
  next_frame()
  in_update_tick = false
  local now = frame_now()
  roll_segment(now)
  if now - last_exchange >= FRAME_SKIP then
    last_exchange = now
    send_state()
    await_action()
  end
  apply_inputs()
end

if seg_index >= 0 then pcall(function() machine.video:end_recording() end) end
pcall(function() sock:close() end)
machine:exit()
