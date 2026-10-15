-- Step 0 driver: replay a frame-stamped input schedule, take snapshots, dump RAM.
--
-- Env:
--   SPIKE_SCHEDULE  schedule file, one event per line ("#" comments allowed):
--                     <frame> press <L|R> <field> <hold_frames>
--                     <frame> snap
--                     <frame> dump
--                     <frame> exit
--   SPIKE_OUT       output file: dumps, plus a RAM hash every SPIKE_HASH_EVERY frames
--   SPIKE_HASH_EVERY  (default 60)
--
-- Field names are MAME's (see probe_api.lua): "Up", "Down-Left", "1".."9", "0",
-- "Clear", "Enter", "Upper", "Lower-Left", "Lower-Right".

local m = manager.machine
local sp = m.devices[":maincpu"].spaces["program"]
local out = io.open(os.getenv("SPIKE_OUT"), "w")
local hash_every = tonumber(os.getenv("SPIKE_HASH_EVERY") or "60")

-- Bind every field of both controllers by side and field name.
local fields = { L = {}, R = {} }
for tag, port in pairs(m.ioport.ports) do
  local side = tag:find("iopt_left_ctrl", 1, true) and "L"
            or tag:find("iopt_right_ctrl", 1, true) and "R"
  if side and tag:find("OPTIONS", 1, true) then
    -- Default is "Analog", which ignores the 16 digital disc fields entirely.
    for _, f in pairs(port.fields) do f.user_value = 0 end
  elseif side and not tag:find("DISC_AN", 1, true) then
    for name, f in pairs(port.fields) do fields[side][name] = f end
  end
end

local events = {}
for line in io.lines(os.getenv("SPIKE_SCHEDULE")) do
  line = line:gsub("#.*", "")
  local w = {}
  for tok in line:gmatch("%S+") do w[#w+1] = tok end
  if #w > 0 then
    local fr = tonumber(w[1])
    events[fr] = events[fr] or {}
    table.insert(events[fr], w)
  end
end

-- RAM we care about: STIC regs, 8-bit scratchpad, 16-bit system RAM (incl. BACKTAB).
local function ram_words()
  local t = {}
  for a = 0x0100, 0x01EF do t[#t+1] = sp:read_u16(a) end
  for a = 0x0200, 0x035F do t[#t+1] = sp:read_u16(a) end
  return t
end

local function hash(t)
  local h = 2166136261
  for _, v in ipairs(t) do h = ((h ~ v) * 16777619) & 0xffffffff end
  return h
end

local held = {}  -- { f = field, until_frame = n }
local frame = 0
while true do
  local evs = events[frame]
  if evs then
    for _, w in ipairs(evs) do
      if w[2] == "press" then
        local f = fields[w[3]][w[4]]
        if not f then error("no field " .. w[3] .. " " .. w[4]) end
        held[#held+1] = { f = f, until_frame = frame + tonumber(w[5]) }
      elseif w[2] == "snap" then
        m.video:snapshot()
        out:write(string.format("snap %d\n", frame))
      elseif w[2] == "dump" then
        local t = ram_words()
        out:write(string.format("dump %d", frame))
        for _, v in ipairs(t) do out:write(string.format(" %04x", v)) end
        out:write("\n")
      elseif w[2] == "exit" then
        out:close(); m:exit(); return
      end
    end
  end
  -- Inputs must be re-applied every frame; release any whose hold has expired.
  local keep = {}
  for _, h in ipairs(held) do
    if frame < h.until_frame then h.f:set_value(1); keep[#keep+1] = h
    else h.f:set_value(0) end
  end
  held = keep
  if frame % hash_every == 0 then
    out:write(string.format("hash %d %08x\n", frame, hash(ram_words())))
  end
  emu.wait_next_frame()
  frame = frame + 1
end
