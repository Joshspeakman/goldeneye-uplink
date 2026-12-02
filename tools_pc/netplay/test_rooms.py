"""ge7server's room list and room passwords, against a real server on a loopback port.
Run: python3 -m unittest test_rooms (from this folder)."""
import hashlib
import json
import socket
import unittest

import ge7server as S


def pw(p):
    return hashlib.sha256(("room:" + p).encode()).hexdigest()[:16]


class Lobby:
    def __init__(self, port, first):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.f = self.s.makefile("rb")
        self.s.sendall(S.LOBBY_HELLO + (json.dumps(first) + "\n").encode())

    def read(self):
        while True:
            line = self.f.readline()
            if not line:
                return None
            m = json.loads(line)
            if m.get("t") != "ping":
                return m

    def close(self):
        self.s.close()


class RoomsTest(unittest.TestCase):
    def setUp(self):
        self.port, self.stop = S.run_in_thread(0, "127.0.0.1", single=False)
        self.open = []

    def tearDown(self):
        for c in self.open:
            c.close()
        self.stop()

    def lobby(self, first):
        c = Lobby(self.port, first); self.open.append(c); return c

    def host(self, **kw):
        c = self.lobby({"t": "host", "name": "Bond", "build": "b1", "rom": "r1", **kw})
        m = c.read(); self.assertEqual(m["t"], "lobby", m); return c, m["code"]

    def rooms(self, build="b1", rom="r1"):
        c = self.lobby({"t": "list", "build": build, "rom": rom})
        m = c.read(); self.assertEqual(m["t"], "rooms"); self.assertIsNone(c.read())   # then the connection closes
        return m["rooms"]

    def test_public_rooms_are_listed_and_private_ones_not(self):
        self.host(public=True, rname="Facility Fun")
        self.host(public=True, rname="Locked", **{"pass": pw("hunter2")})
        self.host(rname="Hidden")
        rooms = sorted(self.rooms(), key=lambda r: r["name"])
        self.assertEqual([(r["name"], r["players"], r["max"], r["locked"]) for r in rooms],
                         [("Facility Fun", 1, 4, False), ("Locked", 1, 4, True)])
        self.assertEqual(self.rooms(build="other"), [])
        self.assertEqual(self.rooms(rom="other"), [])

    def test_a_password_is_needed_to_join(self):
        _, code = self.host(public=True, rname="Locked", **{"pass": pw("hunter2")})
        for extra in ({}, {"pass": pw("nope")}, {"pass": "not a hash"}):
            m = self.lobby({"t": "join", "code": code, "name": "Alec", "build": "b1", "rom": "r1", **extra}).read()
            self.assertEqual(m["t"], "error", m); self.assertIn("password", m["msg"])
        m = self.lobby({"t": "join", "code": code, "name": "Alec", "build": "b1", "rom": "r1", "pass": pw("hunter2")}).read()
        self.assertEqual(m["t"], "lobby", m)


if __name__ == "__main__":
    unittest.main()
