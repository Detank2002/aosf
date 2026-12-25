#!/usr/bin/env python3
"""
ngmap.py on a real piqueserver, over map changes, and ext_ngmap.lua on a
stubbed lsd.

    python3 test/test_ngmap.py     (from scripts/piqueserver, with piqueserver
                                    installed; luajit for the lsd part)

Neither script looks into an ngmap past its first bytes, so the ones here are
made up. With AOSF_TEST_MAP=path/foo, foo.vxl and foo.ngmap are used instead,
and what the client was sent is left in path/foo.received.ngmap to decode.

What it holds:
  - the first map is a zlib VXL for everybody;
  - on a map change a client that took NGMap is sent the .ngmap, whole, and a
    client that did not the zlib VXL;
  - a map without a .ngmap, with one that is not version 2, or changed as it
    loaded goes out as a zlib VXL to both;
  - both are in the game after each.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_aosf import LSD, SCRIPTS, FakeClient, free_udp_port  # noqa: E402

EXT_NGMAP = 0xC3
MAGIC = b'\x28\xb5\x2f\xfd'

# Changes the map when a client says so.
CHANGER = '''
def apply_script(protocol, connection, config):
    class ChangerConnection(connection):
        def on_chat(self, value, global_message):
            if value.startswith("goto "):
                from piqueserver.map import RotationInfo
                self.protocol.planned_map = RotationInfo(value[5:])
                self.protocol.advance_rotation()
                return False
            return super().on_chat(value, global_message)
    return protocol, ChangerConnection
'''

EDITED = '''
def on_map_change(protocol, the_map):
    the_map.set_point(10, 10, 20, (255, 1, 2, 3))
'''


class MapClient(FakeClient):
    """Keeps the data of the map it is sent last."""
    def __init__(self, *args):
        super().__init__(*args)
        self.maps = 0
        self.size = None
        self.map = b''

    def handle(self, data):
        super().handle(data)
        if data[0] == 18:
            self.size = int.from_bytes(data[1:5], 'little')
            self.map = b''
        elif data[0] == 19:
            self.map += data[1:]
        elif data[0] == 15:
            self.maps += 1


class PiqueserverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pyspades.vxl import VXLData

        cls.dir = tempfile.mkdtemp(prefix='aosf_ngmap_')
        maps = os.path.join(cls.dir, 'maps')
        os.makedirs(maps)
        os.makedirs(os.path.join(cls.dir, 'scripts'))
        real = os.environ.get('AOSF_TEST_MAP')
        flat = VXLData().generate()
        cls.vxl = {name: flat for name in ('first', 'with', 'without', 'old', 'edited')}
        cls.ngmap = MAGIC + os.urandom(100000)
        if real:
            with open(real + '.vxl', 'rb') as f:
                cls.vxl['with'] = VXLData(f).generate()
            with open(real + '.ngmap', 'rb') as f:
                cls.ngmap = f.read()
        for name, data in cls.vxl.items():
            with open(os.path.join(maps, name + '.vxl'), 'wb') as f:
                f.write(data)
        for name, data in (('first', cls.ngmap), ('with', cls.ngmap), ('edited', cls.ngmap),
                           ('old', zlib.compress(b'version 1'))):
            with open(os.path.join(maps, name + '.ngmap'), 'wb') as f:
                f.write(data)
        with open(os.path.join(maps, 'edited.txt'), 'w') as f:
            f.write(EDITED)
        shutil.copy(os.path.join(SCRIPTS, 'ngmap.py'), os.path.join(cls.dir, 'scripts'))
        with open(os.path.join(cls.dir, 'scripts', 'changer.py'), 'w') as f:
            f.write(CHANGER)
        port = free_udp_port()
        with open(os.path.join(cls.dir, 'config.toml'), 'w') as f:
            f.write(f'''name = "aosf ngmap test"
master = false
port = {port}
max_connections_per_ip = 8
rotation = ["first"]
scripts = ["ngmap", "changer"]
game_mode = "ctf"
''')
        cls.server = subprocess.Popen([sys.executable, '-m', 'piqueserver', '-d', cls.dir],
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        time.sleep(3.0)
        if cls.server.poll() is not None:
            raise RuntimeError(cls.server.stdout.read().decode())
        cls.taker = MapClient(port, 'taker', {EXT_NGMAP})
        cls.stock = MapClient(port, 'stock', set())
        cls.clients = [cls.taker, cls.stock]
        cls.wait(1)
        cls.first = [(c.map, c.size) for c in cls.clients]

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        try:
            out, _ = cls.server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            cls.server.kill()
            out, _ = cls.server.communicate()
        if os.environ.get('AOSF_TEST_SERVER_LOG'):
            print(out.decode(errors='replace'))
        shutil.rmtree(cls.dir, ignore_errors=True)

    @classmethod
    def wait(cls, maps):
        deadline = time.time() + 20
        while any(c.maps < maps for c in cls.clients):
            for c in cls.clients:
                c.pump(0.01)
            if time.time() > deadline:
                raise RuntimeError('clients never received the map')

    def change(self, name):
        """Joins, changes to a map, and returns what each client was sent."""
        for c in self.clients:
            c.packets.clear()
            c.join(0)
        deadline = time.time() + 10
        while not all(any(p[0] == 12 and p[1] == c.player_id for p in c.packets)
                      for c in self.clients):
            for c in self.clients:
                c.pump(0.01)
            self.assertLess(time.time(), deadline, 'the players never spawned')
        self.stock.send(bytes((17, self.stock.player_id, 0)) + b'goto ' + name.encode() + b'\0')
        self.wait(self.stock.maps + 1)
        return self.taker.map, self.stock.map

    def assertVXL(self, data, name):
        self.assertEqual(zlib.decompress(data), self.vxl[name])

    def test_1_offered(self):
        self.assertEqual(self.taker.server_extensions.get(EXT_NGMAP), 1)

    def test_2_first_map_is_zlib(self):
        for data, _ in self.first:
            self.assertVXL(data, 'first')

    def test_3_ngmap_on_a_map_change(self):
        taker, stock = self.change('with')
        self.assertEqual(taker, self.ngmap)
        self.assertEqual(self.taker.size, len(self.ngmap))
        self.assertVXL(stock, 'with')
        if os.environ.get('AOSF_TEST_MAP'):
            with open(os.environ['AOSF_TEST_MAP'] + '.received.ngmap', 'wb') as f:
                f.write(taker)
            print(f'\nzlib VXL {len(stock)} bytes, ngmap {len(taker)} bytes')

    def test_4_zlib_without_a_good_ngmap(self):
        for name in ('without', 'old'):
            for data in self.change(name):
                self.assertVXL(data, name)

    def test_5_zlib_for_an_edited_map(self):
        taker, stock = self.change('edited')
        self.assertEqual(taker, stock)
        self.assertNotEqual(zlib.decompress(taker), self.vxl['edited'])

    def test_6_ngmap_again(self):
        self.assertEqual(self.change('with')[0], self.ngmap)


class LsdTest(unittest.TestCase):
    """ext_ngmap.lua, hooked in as lsd's core.lua does, on a stubbed lsd."""

    LUA = r'''
package.path = "./?.lua;" .. package.path
MAX_PLAYERS, SPECTATOR, PID_BROADCAST = 32, 255, 0x20000000
function get_time() return 1000 end
function init_mod() local m = {} for _, k in ipairs{"impl", "late", "early", "xearly"} do m[k] = {before={}, after={}, next={}} end
  m.before, m.after, m.next = {}, {}, {} return m end
function getcfg(k, v) if _G[k] == nil then _G[k] = v end end
function log() end
function pid_connected_table() return {} end
function piditer(pid)
  local list = pid == PID_BROADCAST and {1, 2} or {pid}
  local at = 0
  return function() at = at + 1 return list[at] end
end
local sent, edit
local function put(pid, what) for i in piditer(pid) do sent[i][#sent[i] + 1] = what end end
function send_packet(pid, d)
  put(pid, string.byte(d, 1) == 19 and "chunk:" .. d:sub(2):gsub(".", function(c) return ("%02x"):format(c:byte()) end) or "other")
  return 0
end
function block_action() end
function block_action_rm() return 0 end
function block_line() end
function load_vxl_from_mem() return 0 end
function send_map(pid)
  put(pid, "start")
  send_packet(pid, "\19\120one") send_packet(pid, "\19two") send_packet(pid, "\15state")
end
function load_map() load_vxl_from_mem() if edit then edit() end send_map(PID_BROADCAST) return 0 end

dofile("ext_core.lua").on_load()
local mod = dofile("ext_ngmap.lua")
-- register(), for one module
for name, fn in pairs(mod) do if type(fn) == "function" then mod.next[name] = _G[name]; _G[name] = fn end end
for name, fn in pairs(mod.before) do local n = _G[name]; _G[name] = function(...) fn(...) return n(...) end end
for name, fn in pairs(mod.after) do local n = _G[name]; _G[name] = function(...) local r = n(...) fn(...) return r end end

aosext.has = function(pid, id) return pid == 1 and id == 0xC3 end
local function run(name, fn)
  sent = {{}, {}}
  fn()
  print(name .. " " .. table.concat(sent[1], ",") .. " " .. table.concat(sent[2], ","))
end
local offer = {} for _, e in ipairs(aosext.offer()) do offer[#offer + 1] = e[1] .. ":" .. e[2] end
print("offer " .. table.concat(offer, ",") .. " -")
run("with", function() load_map(MAPS .. "/with") end)
run("later", function() send_map(1) end)
run("suffix", function() load_map(MAPS .. "/with.vxl") end)
run("without", function() load_map(MAPS .. "/without") end)
run("old", function() load_map(MAPS .. "/old") end)
for _, e in ipairs{"block_action", "block_action_rm", "block_line", "load_vxl_from_mem"} do
  edit = function() _G[e]() end
  run(e, function() load_map(MAPS .. "/with") end)
end
'''

    def test_lsd(self):
        luajit = shutil.which('luajit')
        if luajit is None or not os.path.isdir(LSD):
            self.skipTest('luajit or the lsd scripts not here')
        ngmap = MAGIC + os.urandom(20000)
        with tempfile.TemporaryDirectory() as maps:
            for name, data in (('with', ngmap), ('old', b'\x78\xda')):
                with open(os.path.join(maps, name + '.ngmap'), 'wb') as f:
                    f.write(data)
            out = subprocess.check_output([luajit, '-e', f'MAPS = "{maps}"\n' + self.LUA],
                                          cwd=LSD).decode()
        got = {line.split(' ')[0]: line.split(' ')[1:] for line in out.strip().splitlines()}
        vxl = 'start,chunk:786f6e65,chunk:74776f,other'
        parts = [ngmap[i:i + 8192] for i in range(0, len(ngmap), 8192)]
        want = ','.join(['start'] + ['chunk:' + p.hex() for p in parts] + ['other'])
        self.assertEqual(got['offer'][0], '195:1')
        for name in ('with', 'suffix'):
            self.assertEqual(got[name], [want, vxl], name)
        self.assertEqual(got['later'], [vxl, ''])
        for name in ('without', 'old', 'block_action', 'block_action_rm', 'block_line',
                     'load_vxl_from_mem'):
            self.assertEqual(got[name], [vxl, vxl], name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
