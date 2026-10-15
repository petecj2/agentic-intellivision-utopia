-- Step 0 probe: how do Lua addresses map onto CP1610 word addresses?
-- Read where EXEC ($1000) and the cartridge ($5000) should sit, both ways.
local m = manager.machine
local sp = m.devices[":maincpu"].spaces["program"]
local out = io.open(os.getenv("SPIKE_OUT"), "w")
local function p(...) out:write(string.format(...), "\n") end
local function dump(label, f, base)
  local t = {}
  for i = 0, 7 do t[#t+1] = string.format("%04x", f(base, i)) end
  p("%-28s %s", label, table.concat(t, " "))
end
dump("read_u16(word addr) @1000", function(b,i) return sp:read_u16(b+i) end, 0x1000)
dump("read_u16(word addr*2) @1000", function(b,i) return sp:read_u16((b+i)*2) end, 0x1000)
dump("read_u16(word addr) @5000", function(b,i) return sp:read_u16(b+i) end, 0x5000)
dump("read_u16(word addr*2) @5000", function(b,i) return sp:read_u16((b+i)*2) end, 0x5000)
-- Write test in 16-bit system RAM ($0200-$035F): does write_u16 at a word addr round-trip?
local a = 0x035F
local old = sp:read_u16(a)
sp:write_u16(a, 0xBEEF); local back = sp:read_u16(a); sp:write_u16(a, old)
p("write/read 16-bit RAM @035f: wrote beef, read %04x", back)
-- And 8-bit scratchpad RAM ($0100-$01EF): expect only the low 8 bits to stick.
a = 0x01EF; old = sp:read_u16(a)
sp:write_u16(a, 0xBEEF); back = sp:read_u16(a); sp:write_u16(a, old)
p("write/read 8-bit RAM  @01ef: wrote beef, read %04x", back)
out:close(); m:exit()
