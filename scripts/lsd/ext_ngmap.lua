-- ext_ngmap.lua -- NGMap (extension 0xC3, packetless; specs/ngmap.md): on a
-- map change, a client that takes it is sent the map as an ngmap in place of
-- the zlib VXL, about two thirds of the bytes.
--
-- lsd does not encode anything: put <map>.ngmap beside <map>.vxl (as lsd's
-- own .vxl.zlib), made from that same file with ngmap_cli
-- (github.com/ngspades/server, common/ngmap):
--
--   ngmap_cli encode maps/foo.vxl maps/foo.ngmap
--
-- Make it again whenever the .vxl changes: a client that loads an old one
-- plays on another map than the server's.
--
-- A map goes out as before, to everybody, when it has no .ngmap, when it was
-- not loaded with load_map() or when a script edits it as it loads. So does
-- the first map of every connection, which is on its way before the client's
-- extensions are known.
--
-- Part of AOSF (Ace of Spades Forward), github.com/Detank2002/aosf.
-- SPDX-License-Identifier: MPL-2.0. This Source Code Form is subject to the
-- terms of the Mozilla Public License, v. 2.0. If a copy of the MPL was not
-- distributed with this file, You can obtain one at https://mozilla.org/MPL/2.0/.
local mod = init_mod();
local X = aosext;

X.EXT_NGMAP = 0xC3;

local PACKET_MAP_CHUNK = 19;
local CHUNK = 8192;
local MAGIC = "\40\181\47\253";    -- 28 B5 2F FD, a zstd frame: ngmap version 2

local ngmap;      -- the ngmap of the map being loaded, while it is unedited
local reads = 0;  -- VXLs read into the map since load_map() began
local takers;     -- while the map goes out: pid -> true, sent the ngmap instead
local started;    -- pid -> true, once it has been

local function read_ngmap(name)
	name = string.gsub(name, "%.vxl$", "", 1);
	for _, path in ipairs({name..".ngmap", "maps/"..name..".ngmap"}) do
		local file = io.open(path, "rb");
		if (file ~= nil) then
			local data = file:read("*a");
			file:close();
			if (data ~= nil and string.sub(data, 1, 4) == MAGIC) then
				return data;
			end
			X.log("%s not used: not an ngmap of version 2", path);
			return nil;
		end
	end
	return nil;
end

function mod.before.load_map(name)
	reads = 0;
	ngmap = read_ngmap(name);
end

-- Loaded and sent. From here on the map is played on and changes.
function mod.after.load_map()
	ngmap = nil;
end

-- An edit as the map loads (a game mode's platforms, say): the .ngmap no
-- longer is this map.
local function edited()
	ngmap = nil;
end
mod.before.block_action = edited;
mod.before.block_action_rm = edited;
mod.before.block_line = edited;

function mod.before.load_vxl_from_mem()
	reads = reads + 1;
	if (reads > 1) then
		ngmap = nil;
	end
end

function mod.send_map(pid)
	if (ngmap ~= nil) then
		for i in piditer(pid) do
			if (X.has(i, X.EXT_NGMAP)) then
				takers = takers or {};
				takers[i] = true;
			end
		end
	end
	if (takers == nil) then
		return mod.next.send_map(pid);
	end
	started = {};
	local ok, err = pcall(mod.next.send_map, pid);
	takers, started = nil, nil;
	if (not ok) then
		error(err, 0);
	end
end

-- lsd sends Map Start, the chunks and the state itself: only the chunks are
-- put in the ngmap's place, all of it where the first one was.
function mod.send_packet(pid, data)
	if (takers == nil or string.byte(data, 1) ~= PACKET_MAP_CHUNK) then
		return mod.next.send_packet(pid, data);
	end
	for i in piditer(pid) do
		if (not takers[i]) then
			mod.next.send_packet(i, data);
		elseif (not started[i]) then
			started[i] = true;
			for at = 1, #ngmap, CHUNK do
				mod.next.send_packet(i, string.char(PACKET_MAP_CHUNK)..string.sub(ngmap, at, at + CHUNK - 1));
			end
		end
	end
	return 0;
end

X.add(X.EXT_NGMAP, 1);

return mod;
