-- Step 0 probe: list devices with address spaces, and every ioport field.
local m = manager.machine
local out = io.open(os.getenv("SPIKE_OUT"), "w")
local function p(...) out:write(string.format(...), "\n") end
p("mame %s", emu.app_version())
for tag, dev in pairs(m.devices) do
  local names = {}
  for n, sp in pairs(dev.spaces) do
    names[#names+1] = string.format("%s(data_width=%s addr_width=%s shift=%s)", n,
      tostring(sp.data_width), tostring(sp.address_width), tostring(sp.shift))
  end
  if #names > 0 then p("device %s [%s]: %s", tag, dev.shortname, table.concat(names, ", ")) end
end
local tags = {}
for tag in pairs(m.ioport.ports) do tags[#tags+1] = tag end
table.sort(tags)
for _, tag in ipairs(tags) do
  local port = m.ioport.ports[tag]
  for name, f in pairs(port.fields) do
    p("port %s | field %q mask=0x%x defvalue=0x%x type=%s player=%s", tag, name, f.mask, f.defvalue, tostring(f.type), tostring(f.player))
  end
end
out:close()
m:exit()
