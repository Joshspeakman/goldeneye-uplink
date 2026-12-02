"""GoldenEye 007 PC port: the netplay match server.

Python 3 standard library only. One TCP port carries two kinds of connection:

* a launcher's (first bytes ``GE7L\\n``, then one JSON object per line): the
  lobby. A host opens a room and gets a room code; others join it by code; the
  host sets the match options and starts the match. A host's room is private
  (its code only) unless it says ``"public": true``: then a launcher's
  ``{"t": "list", "build", "rom"}`` (its first line) is answered with the public
  rooms of the same build and ROM that haven't started, ``{"t": "rooms",
  "rooms": [{"code", "name", "players", "max", "locked"}]}``, and the
  connection closes. A room may have a password: the host sends its hash
  (``"pass"``: 16 hex digits of SHA-256 of ``room:`` and the password, never
  the password), and a joiner the hash of the one it typed.
* a game's (binary, first byte 1 then ``GE7N``): the match. Each game sends its
  own player's record for a tick; when every player's record for a tick is
  here the server sends the joined frame to all of them. It also compares the
  state hashes the games send and reports a mismatch.

The host's launcher runs this in-process for a game on the local network
(``--single``-style: an empty room code joins the only room); the same file
runs on the internet for room codes (``python ge7server.py --port 2360``).

On SIGTERM (a stop, a deploy, or Edgegap's time limit) every room is told the
server is closing and it exits 0. On Edgegap (ARBITRIUM_DELETE_URL set) it also
stops its own deployment after EDGEGAP_IDLE_MINUTES (10) with nobody connected.

The game side is port/src/netplay.c; keep the message sizes in step with it.
"""
from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import math
import os
import secrets
import signal
import struct
import time
import urllib.request

PROTO = 4                  # 4: the server says whom it waits for; a game can reconnect and resume; loading notices
PROTOS = (3, 4)            # 3 = the 2026-11-27 beta, still served (it gets none of the 4 messages)
MAGIC = b"GE7N"
LOBBY_HELLO = b"GE7L\n"
REC = 33
EMPTY_REC = bytes(REC)
MAX_PLAYERS = 4
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"    # no I, O, 0, 1
CODE_LEN = 6
TICK_MS = 1000.0 / 60.0

HELLO, WELCOME, READY, GO, INPUT, FRAME, CHECK, DESYNC, DROP, REFUSE, PING, PONG = range(1, 13)
WAIT, LOADING, RESUME, BYE = 13, 14, 15, 16   # protocol 4: WAIT tick+missing-seat mask (to games); LOADING, RESUME
                                               # last frame, BYE (from games: leaving on purpose)
SIZE = {HELLO: 23, READY: 1, INPUT: 5 + REC, CHECK: 9, PONG: 5, LOADING: 1, RESUME: 5, BYE: 1}   # what a game may send
HISTORY = 1200             # frames kept for a game that reconnects (20 s)
QUIET_PLAY = 12            # seconds a game may send nothing before it is dropped (protocol 4: co-op too, outside loads)
QUIET_LOAD = 90            # protocol 4: a game that said it is loading the next mission may be silent this long

DEFAULT_CONFIG = {
    "stage": 1,          # multi_stage_setups index: 1 Temple .. 11 Egyptian
    "scenario": 0,       # MPSCENARIOS
    "length": 2,         # game_length: 0 unlimited, 1-3 minutes, 4-6 points
    "weapons": 4,        # weapon set (4 = Power Weapons)
    "aim": 3,            # sight / auto-aim
    "aspect": "16:9",
    "fov": 100,
    "delay": 0,          # input delay in ticks; 0 = from the measured round trip
    "coop": 0,           # 1 = a co-op story mission (two to four players) instead of a multiplayer match
    "mission": 33,       # co-op: the solo level number, as in -level_XX (33 = Dam)
    "difficulty": 0,     # co-op: 0 Agent, 1 Secret Agent, 2 00 Agent
    "seed": 0,           # tests: the match seed, so a run can be played again; 0 = a fresh random one
}
CONFIG_RANGE = {"stage": (1, 11), "scenario": (0, 7), "length": (0, 6), "weapons": (0, 13), "aim": (0, 3),
                "fov": (50, 150), "delay": (0, 15), "coop": (0, 1), "difficulty": (0, 2), "seed": (0, 2 ** 62)}
MISSIONS = (33, 34, 35, 36, 9, 20, 26, 43, 27, 22, 24, 29, 30, 25, 37, 23, 39, 41, 28, 32)   # Dam .. Egyptian
ASPECTS = ("4:3", "16:10", "16:9", "21:9")
STAGE_MAX_PLAYERS = {8: 3, 9: 3, 10: 3, 11: 2}       # Bunker, Archives, Caverns: 3; Egyptian: 2
SCENARIO_PLAYERS = {5: (4, 4), 6: (4, 4), 7: (3, 3)}  # 2v2, 3v1, 2v1


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def delay_for(rtt_lists):
    """Protocol 4: the input delay from each game's round trips, measured before the start. A game needs the frame
    for tick T+delay by the time it gets there: its input's way up and the frame's way down, at most the worst
    round trip. Each game's line counts as its median sample plus three times the spread of its middle half
    (75th percentile minus 25th: one stray sample out of ten does not move it), so a steady line gets the
    shortest safe delay and a jittery one more; then 4 ms for the games running out of phase. Measured between a
    Mac and two PCs through Fly at a 70 ms round trip (2026-11-28): 5 ticks played as cleanly as 7 (the old
    rule's choice); at 4, most ticks waited a few ms for their frame."""
    worst = 0.0
    for samples in rtt_lists:
        v = sorted(samples)
        n = len(v)
        med, q1, q3 = v[n // 2], v[n // 4], v[min(n - 1, (3 * n) // 4)]
        worst = max(worst, med + 3.0 * (q3 - q1))
    return max(2, min(20, math.ceil((worst + 4.0) / TICK_MS)))


def clean_code(text: str) -> str:
    return "".join(c for c in str(text).upper() if c in CODE_ALPHABET)


def room_hash(value) -> str:
    """A room password's hash as sent (16 lowercase hex digits), or "" for none or anything else."""
    v = str(value or "").strip().lower()
    return v if len(v) == 16 and all(c in "0123456789abcdef" for c in v) else ""


def show_code(code: str) -> str:
    return code[:3] + "-" + code[3:]


class Member:
    def __init__(self, writer, name, build, rom):
        self.writer = writer
        self.name = name
        self.build = build
        self.rom = rom
        self.char = -1
        self.handicap = 5
        self.rtt = None           # milliseconds, smoothed
        self.ping_sent = {}
        self.token = None

    def send(self, obj):
        try:
            self.writer.write((json.dumps(obj, separators=(",", ":")) + "\n").encode())
        except Exception:
            pass


class Match:
    def __init__(self, room, n, delay, seed):
        self.room = room
        self.n = n
        self.delay = delay
        self.seed = seed
        self.conn = [None] * n        # game writers by seat
        self.ready = [False] * n
        self.ready_at = [None] * n    # when each game said its stage is loaded
        self.rtt = [[] for _ in range(n)]   # each game's round trips measured since then, ms
        self.pings = {}               # id -> (seat, sent)
        self.fixed_delay = False
        self.alive = [True] * n       # False once a seat's game is gone for good
        self.go = False
        self.tick = 0                 # the next frame to send
        self.inputs = {}              # tick -> {seat: record}
        self.hashes = {}              # tick -> {seat: hash}
        self.started = time.monotonic()
        self.advanced = time.monotonic()
        self.desyncs = 0
        self.over = False
        self.quiet_limit = 12         # seconds a game may send nothing before it is dropped
        self.proto = [PROTO] * n      # each seat's protocol (all the same in a room: one build)
        self.sent = {}                # tick -> the FRAME message, the last HISTORY ticks (protocol 4 resume)
        self.loading_until = [0.0] * n   # protocol 4: a seat loading the next mission may be silent until then
        # Tests only (nettest --server-fault): GE7_TEST_FAULT="<seat 1-4>:<down|up|cut>@<tick>" breaks that seat's
        # first game connection from that tick: stops writing to it, ignores what it sends, or closes it.
        self.fault = None
        f = os.environ.get("GE7_TEST_FAULT", "")
        if f:
            seat_s, rest = f.split(":")
            mode, at = rest.split("@")
            self.fault = {"seat": int(seat_s) - 1, "mode": mode, "at": int(at), "writer": None, "done": False}

    def faulty(self, seat, writer):
        """Tests: is this connection the one the fault has broken?"""
        f = self.fault
        if f is None or seat != f["seat"] or self.tick < f["at"]:
            return False
        if f["writer"] is None:
            return False
        if writer is f["writer"] and f["mode"] == "cut" and not f["done"]:
            f["done"] = True
            log(f"room {self.room.code}: test fault: cutting player {seat + 1}'s connection at tick {self.tick}")
            try:
                writer.close()
            except Exception:
                pass
        return writer is f["writer"]

    def send(self, seat, data):
        w = self.conn[seat]
        if w is not None:
            if self.fault and self.faulty(seat, w) and self.fault["mode"] in ("down", "cut"):
                return                    # tests: the stalled way down
            try:
                w.write(data)
            except Exception:
                pass

    def broadcast(self, data):
        for s in range(self.n):
            self.send(s, data)

    def ping_tick(self):
        """Before the start: time each waiting game's round trip (called every 0.1 s)."""
        if self.go or self.over:
            return
        now = time.monotonic()
        self.pings = {k: v for k, v in self.pings.items() if now - v[1] < 5}
        for s in range(self.n):
            if self.alive[s] and self.ready[s] and self.conn[s] is not None:
                pid = secrets.randbits(32)
                self.pings[pid] = (s, now)
                self.send(s, struct.pack("<BI", PING, pid))
        self.try_go()

    def on_pong(self, seat, pid):
        sent = self.pings.pop(pid, None)
        if sent is not None and sent[0] == seat:
            self.rtt[seat].append((time.monotonic() - sent[1]) * 1000.0)
            self.try_go()

    def try_go(self):
        if self.go or self.over:
            return
        if all(self.ready[s] or not self.alive[s] for s in range(self.n)) and any(self.ready):
            now = time.monotonic()
            live = [s for s in range(self.n) if self.alive[s] and self.ready[s]]
            measured = all(len(self.rtt[s]) >= 10 for s in live)       # a second of samples each
            waited = max(now - self.ready_at[s] for s in live)
            if not measured and waited < 3.0 and not self.fixed_delay:
                return                               # a few more round trips first (ping_tick comes back)
            if not self.fixed_delay:
                if all(self.proto[s] >= 4 for s in live):
                    self.delay = delay_for(self.rtt[s] for s in live if self.rtt[s])
                else:
                    # Protocol 3 (the 2026-11-27 beta), unchanged: the best sample is the line, 10% and 3 ms
                    # on it, a tick for the games running out of phase, one more off a local network.
                    worst = max((min(self.rtt[s]) for s in live if self.rtt[s]), default=0.0)
                    self.delay = max(2, min(20, math.ceil((worst * 1.1 + 3.0) / TICK_MS) + 1 + (1 if worst > 8.0 else 0)))
            self.go = True
            self.advanced = time.monotonic()
            self.broadcast(bytes([GO, self.delay]))
            lines = []
            for s in live:
                v = sorted(self.rtt[s])
                if v:
                    n = len(v)
                    lines.append(f"p{s + 1} {v[n // 2]:.0f} ms (middle half {v[n // 4]:.0f}-{v[min(n - 1, (3 * n) // 4)]:.0f}, n={n})")
            log(f"room {self.room.code}: match running, {sum(self.alive)} of {self.n} players, delay {self.delay}"
                + (f"{' fixed' if self.fixed_delay else ''}; round trips: {', '.join(lines)}" if lines else ""))
            self.room.lobby_update()

    def advance(self):
        """Send every frame whose records are complete."""
        while self.go and not self.over:
            t = self.tick
            got = self.inputs.get(t, {})
            if t >= self.delay and any(self.alive[s] and s not in got for s in range(self.n)):
                return
            recs = b"".join(got.get(s, EMPTY_REC) for s in range(MAX_PLAYERS))
            msg = struct.pack("<BI", FRAME, t) + recs
            self.broadcast(msg)
            self.sent[t] = msg
            self.sent.pop(t - HISTORY, None)
            self.inputs.pop(t, None)
            self.tick = t + 1
            self.advanced = time.monotonic()

    def missing(self):
        """Seats whose input the frame now due still needs."""
        got = self.inputs.get(self.tick, {})
        return [s for s in range(self.n) if self.alive[s] and s not in got]

    def tell_waiting(self, now):
        """Protocol 4: once a frame has waited a second, every second, tell the games whom it waits for, so a
        game knows the server is there and does not give up while one player is slow or reconnecting."""
        if not self.go or self.over or now - self.advanced < 1.0:
            return
        mask = sum(1 << s for s in self.missing())
        if mask:
            msg = struct.pack("<BIB", WAIT, self.tick, mask)
            for s in range(self.n):
                if self.proto[s] >= 4:
                    self.send(s, msg)

    def resume(self, seat, last):
        """Protocol 4: a game reconnected having received frames up to `last`; send it the ones after."""
        for t in range(last + 1, self.tick):
            msg = self.sent.get(t)
            if msg is None:
                return False           # older than the history: it cannot catch up
            self.send(seat, msg)
        log(f"room {self.room.code}: player {seat + 1} reconnected and resumed from tick {last + 1} (now {self.tick})")
        return True

    def drop(self, seat, why):
        if not self.alive[seat]:
            return
        self.alive[seat] = False
        w, self.conn[seat] = self.conn[seat], None
        if w is not None:
            try:
                w.close()
            except Exception:
                pass
        log(f"room {self.room.code}: player {seat + 1} left the match ({why}) at tick {self.tick}")
        self.broadcast(bytes([DROP, seat]))
        if not any(self.alive):
            self.finish()
            return
        self.try_go()
        self.check_hashes()
        self.advance()

    def finish(self):
        if self.over:
            return
        self.over = True
        log(f"room {self.room.code}: match over after {self.tick} ticks, {self.desyncs} mismatches")
        self.room.match_over(self)

    def on_check(self, seat, tick, value):
        self.hashes.setdefault(tick, {})[seat] = value
        self.check_hashes()

    def check_hashes(self):
        for tick in sorted(self.hashes):
            got = self.hashes[tick]
            if any(self.alive[s] and s not in got for s in range(self.n)):
                if tick < self.tick - 2000:      # a seat stopped reporting long ago
                    del self.hashes[tick]
                continue
            values = [got[s] for s in range(self.n) if self.alive[s] and s in got]
            del self.hashes[tick]
            if len(set(values)) > 1:
                self.desyncs += 1
                # the odd one out, or the highest seat when it is a tie
                odd = max((s for s in range(self.n) if self.alive[s] and s in got),
                          key=lambda s: (-values.count(got[s]), s))
                if self.desyncs <= 5:
                    log(f"room {self.room.code}: DESYNC at tick {tick}: " +
                        " ".join(f"p{s + 1}={got[s]:08x}" for s in sorted(got)))
                self.broadcast(struct.pack("<BIB", DESYNC, tick, odd))


class Room:
    def __init__(self, server, code):
        self.server = server
        self.code = code
        self.members = []             # [0] is the host
        self.config = dict(DEFAULT_CONFIG)
        self.match = None
        self.last_result = None
        self.touched = time.monotonic()
        self.public, self.name, self.password = False, "", ""   # the room list's: listed, its name, its password's hash

    def state(self):
        if self.match is None:
            return "lobby"
        return "playing" if self.match.go else "starting"

    def lobby_update(self):
        self.touched = time.monotonic()
        players = [{"name": m.name, "char": m.char, "handicap": m.handicap,
                    "ping": None if m.rtt is None else round(m.rtt)} for m in self.members]
        for i, m in enumerate(self.members):
            m.send({"t": "lobby", "code": self.code, "you": i, "players": players, "config": self.config,
                    "state": self.state(), "result": self.last_result})

    def set_config(self, cfg):
        if not isinstance(cfg, dict):
            return
        for key, (lo, hi) in CONFIG_RANGE.items():
            v = cfg.get(key)
            if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
                self.config[key] = v
        if cfg.get("aspect") in ASPECTS:
            self.config["aspect"] = cfg["aspect"]
        if cfg.get("mission") in MISSIONS:
            self.config["mission"] = cfg["mission"]

    def start_problem(self):
        n = len(self.members)
        if n < 2:
            return "A match needs at least two players."
        if self.config["coop"]:
            return None                     # two to four players (a room holds at most MAX_PLAYERS)
        if n > STAGE_MAX_PLAYERS.get(self.config["stage"], 4):
            return "That stage takes fewer players."
        lo, hi = SCENARIO_PLAYERS.get(self.config["scenario"], (2, 4))
        if not lo <= n <= hi:
            return f"That scenario needs exactly {lo} players."
        return None

    def start(self):
        n = len(self.members)
        delay = self.config["delay"]
        seed = self.config["seed"] or secrets.randbits(64)
        match = Match(self, n, delay if delay > 0 else 2, seed)
        match.quiet_limit = 45 if self.config["coop"] else 12     # a co-op game is silent while it loads the next mission
        match.fixed_delay = delay > 0                # otherwise measured from the games themselves before the start
        self.match = match
        self.last_result = None
        used, chars = set(), []
        for m in self.members:                      # a character each: the chosen one, else the first free
            c = m.char if m.char >= 0 and m.char not in used else next(i for i in range(64) if i not in used)
            used.add(c)
            chars.append(c)
        for seat, m in enumerate(self.members):
            m.token = secrets.token_hex(8)
            self.server.tokens[m.token] = (match, seat)
        for seat, m in enumerate(self.members):
            m.send({"t": "start", "seat": seat, "players": n, "token": m.token, "seed": str(seed), "delay": delay,
                    "config": self.config, "chars": chars, "handicaps": [x.handicap for x in self.members],
                    "names": [x.name for x in self.members]})
        log(f"room {self.code}: starting, {n} players, stage {self.config['stage']}, delay {delay}")
        self.lobby_update()

    def match_over(self, match):
        for token, (m, _seat) in list(self.server.tokens.items()):
            if m is match:
                del self.server.tokens[token]
        if self.match is match:
            self.last_result = {"ticks": match.tick, "desyncs": match.desyncs}
            self.match = None
            self.lobby_update()

    def remove(self, member):
        if member not in self.members:
            return
        host_left = self.members[0] is member
        self.members.remove(member)
        if host_left or not self.members:
            for m in self.members:
                m.send({"t": "closed", "msg": "The host closed the room."})
            self.members.clear()
            self.server.rooms.pop(self.code, None)
            if self.match:
                pass                                 # a running match plays on; its games hold their own connections
            log(f"room {self.code}: closed")
        else:
            self.lobby_update()


class Server:
    def __init__(self, single=False, max_rooms=200):
        self.single = single
        self.max_rooms = max_rooms
        self.rooms = {}
        self.tokens = {}              # token -> (match, seat)
        self._server = None
        self._tasks = []
        self.connections = 0          # open connections, launchers' and games'
        self.last_busy = time.monotonic()
        self.idle_stop = None         # (seconds, function): stop this deployment when nobody was here that long
        self.writers = set()

    # ---- lobby ------------------------------------------------------------

    def new_code(self, wanted=""):
        wanted = clean_code(wanted)
        if len(wanted) == CODE_LEN and wanted not in self.rooms:
            return wanted
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
            if code not in self.rooms:
                return code

    async def lobby(self, reader, writer):
        member = None
        room = None
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                if len(line) > 4096:
                    break
                try:
                    msg = json.loads(line)
                    kind = msg.get("t")
                except Exception:
                    break
                if kind == "list" and member is None:      # the room list: answered, then the connection closes
                    build, rom = str(msg.get("build", ""))[:32], str(msg.get("rom", ""))[:32]
                    rooms = [{"code": show_code(r.code), "name": r.name, "players": len(r.members), "max": MAX_PLAYERS,
                              "locked": bool(r.password)}
                             for r in self.rooms.values() if r.public and r.match is None and r.members
                             and r.members[0].build == build and r.members[0].rom == rom and len(r.members) < MAX_PLAYERS]
                    writer.write((json.dumps({"t": "rooms", "rooms": rooms[:50]}) + "\n").encode())
                    await writer.drain()
                    break
                if kind in ("host", "join") and member is None:
                    name = str(msg.get("name") or "Player")[:16]
                    build, rom = str(msg.get("build", ""))[:32], str(msg.get("rom", ""))[:32]
                    new = Member(writer, name, build, rom)
                    if kind == "host":
                        if len(self.rooms) >= self.max_rooms:
                            new.send({"t": "error", "msg": "The server is full. Try again later."})
                            break
                        room = Room(self, self.new_code(msg.get("code", "")))
                        room.public = msg.get("public") is True
                        room.name = "".join(c for c in str(msg.get("rname") or "") if c.isprintable())[:32].strip() or f"{name}'s room"
                        room.password = room_hash(msg.get("pass"))
                        self.rooms[room.code] = room
                        log(f"room {room.code}: opened by {name}")
                    else:
                        code = clean_code(msg.get("code", ""))
                        if not code and self.single and len(self.rooms) == 1:
                            code = next(iter(self.rooms))
                        room = self.rooms.get(code)
                        problem = None
                        if room is None:
                            problem = "No room has that code."
                        elif room.match is not None:
                            problem = "That room's match has already started."
                        elif len(room.members) >= MAX_PLAYERS:
                            problem = "That room is full."
                        elif room.members[0].build != build:
                            problem = "Your game is a different version from the host's."
                        elif room.members[0].rom != rom:
                            problem = "Your game file (ROM) is different from the host's."
                        elif room.password and not hmac.compare_digest(room_hash(msg.get("pass")), room.password):
                            problem = "That room has a password, and that isn't it." if msg.get("pass") else "That room has a password: type it to join."
                        if problem:
                            new.send({"t": "error", "msg": problem})
                            room = None
                            break
                    member = new
                    room.members.append(member)
                    member.ping_sent[0] = time.monotonic()
                    member.send({"t": "ping", "id": 0})
                    room.lobby_update()
                elif member is None or member not in room.members:
                    break
                elif kind == "pong":
                    sent = member.ping_sent.pop(msg.get("id"), None)
                    if sent is not None:
                        rtt = (time.monotonic() - sent) * 1000.0
                        member.rtt = rtt if member.rtt is None else member.rtt * 0.7 + rtt * 0.3
                elif kind == "me":
                    c, h = msg.get("char"), msg.get("handicap")
                    if isinstance(c, int) and -1 <= c < 64:
                        member.char = c
                    if isinstance(h, int) and 0 <= h <= 10:
                        member.handicap = h
                    if isinstance(msg.get("name"), str) and msg["name"].strip():
                        member.name = msg["name"].strip()[:16]
                    room.lobby_update()
                elif kind == "config" and room.members[0] is member and room.match is None:
                    room.set_config(msg.get("config"))
                    room.lobby_update()
                elif kind == "start" and room.members[0] is member and room.match is None:
                    problem = room.start_problem()
                    if problem:
                        member.send({"t": "error", "msg": problem})
                    else:
                        room.start()
                elif kind == "leave":
                    break
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            pass
        finally:
            if room is not None and member is not None:
                room.remove(member)
            try:
                writer.close()
            except Exception:
                pass

    # ---- match ------------------------------------------------------------

    async def game(self, reader, writer, first):
        match, seat, bye, why = None, -1, False, "connection closed"
        try:
            hello = first + await reader.readexactly(SIZE[HELLO] - len(first))
            if hello[0] != HELLO or hello[1:5] != MAGIC:
                return
            proto = struct.unpack_from("<H", hello, 5)[0]
            if proto not in PROTOS:
                writer.write(bytes([REFUSE, 1]))
                await writer.drain()
                return
            found = self.tokens.get(hello[7:23].decode("ascii", "replace"))
            if found is None or not found[0].alive[found[1]]:
                writer.write(bytes([REFUSE, 2]))
                await writer.drain()
                return
            old = found[0].conn[found[1]]
            if old is not None:
                if proto < 4:              # protocol 3: one connection per seat
                    writer.write(bytes([REFUSE, 2]))
                    await writer.drain()
                    return
                try:                       # protocol 4: a reconnect replaces a connection that stopped working
                    old.close()
                except Exception:
                    pass
            match, seat = found
            if old is not None or match.go:
                peer = writer.get_extra_info("peername")
                log(f"room {match.room.code}: player {seat + 1} connected again from port {peer[1] if peer else '?'}"
                    f"{' (replacing an open connection)' if old is not None else ''} at tick {match.tick}")
            match.conn[seat] = writer
            match.proto[seat] = proto
            if match.fault and match.fault["seat"] == seat and match.fault["writer"] is None:
                match.fault["writer"] = writer          # tests: the first connection is the one that breaks
            writer.write(struct.pack("<BBBBQ", WELCOME, seat, match.n, match.delay, match.seed))
            while True:
                kind = (await reader.readexactly(1))[0]
                if kind not in SIZE or kind == HELLO or (kind in (LOADING, RESUME, BYE) and proto < 4):
                    why = f"unexpected message {kind}"
                    break
                if kind == BYE:
                    bye = True
                    break
                body = await reader.readexactly(SIZE[kind] - 1) if SIZE[kind] > 1 else b""
                if match.conn[seat] is not writer:
                    why = "replaced"
                    break                  # replaced by a newer connection of the same game
                if match.fault and match.faulty(seat, writer) and match.fault["mode"] == "up":
                    continue               # tests: the stalled way up
                if kind == READY:
                    match.ready[seat] = True
                    match.ready_at[seat] = time.monotonic()
                    match.try_go()
                elif kind == PONG:
                    match.on_pong(seat, struct.unpack_from("<I", body)[0])
                elif kind == INPUT:
                    tick = struct.unpack_from("<I", body)[0]
                    match.loading_until[seat] = 0.0
                    if match.tick <= tick < match.tick + 1200:
                        match.inputs.setdefault(tick, {})[seat] = body[4:]
                        match.advance()
                elif kind == CHECK:
                    tick, value = struct.unpack_from("<II", body)
                    match.on_check(seat, tick, value)
                elif kind == LOADING:
                    match.loading_until[seat] = time.monotonic() + QUIET_LOAD
                elif kind == RESUME:
                    if not match.resume(seat, struct.unpack_from("<I", body)[0]):
                        why = "too far behind to resume"
                        bye = True         # cannot catch up: dropped below, not kept
                        break
                if proto < 4:
                    await writer.drain()
                # Protocol 4: no drain here. A drain raises when the game has just closed after its BYE,
                # before the BYE is read; then the seat was kept as if the connection had broken, and
                # everyone waited 12 s for a player who had quit. Frames are small; nothing needs pacing.
        except (ConnectionError, asyncio.IncompleteReadError) as err:
            why = f"connection closed ({type(err).__name__})"
        finally:
            if match is not None and match.conn[seat] is writer:     # not when a reconnect replaced this connection
                others = any(match.alive[s] for s in range(match.n) if s != seat)
                if match.proto[seat] >= 4 and match.go and not match.over and not bye and others:
                    # Protocol 4, during a match: the seat stays for a reconnect (often the old connection is
                    # closed first). A game that does not come back stops sending and is dropped by housekeeping.
                    match.conn[seat] = None
                    peer = writer.get_extra_info("peername")
                    log(f"room {match.room.code}: player {seat + 1}'s connection from port {peer[1] if peer else '?'} ended at tick "
                        f"{match.tick} ({why}); seat kept for a reconnect")
                else:
                    match.drop(seat, "left" if bye and why == "connection closed" else why)
            try:
                writer.close()
            except Exception:
                pass

    # ---- plumbing ---------------------------------------------------------

    def busy(self):
        return self.connections > 0 or bool(self.rooms) or any(not m.over for m, _ in self.tokens.values())

    async def handle(self, reader, writer):
        self.connections += 1
        self.writers.add(writer)
        self.last_busy = time.monotonic()
        try:
            await self._handle(reader, writer)
        finally:
            self.connections -= 1
            self.writers.discard(writer)
            self.last_busy = time.monotonic()

    async def _handle(self, reader, writer):
        try:
            sock = writer.get_extra_info("socket")
            if sock is not None:
                import socket
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            first = await asyncio.wait_for(reader.readexactly(5), 10)
        except Exception:
            writer.close()
            return
        if first == LOBBY_HELLO:
            await self.lobby(reader, writer)
        elif first[0] == HELLO and first[1:5] == MAGIC:
            await self.game(reader, writer, first)
        else:
            writer.close()

    async def housekeeping(self):
        n = 0
        while True:
            await asyncio.sleep(1.0)
            n += 1
            now = time.monotonic()
            if self.busy():
                self.last_busy = now
            elif self.idle_stop and now - self.last_busy > self.idle_stop[0]:
                seconds, stop = self.idle_stop
                self.idle_stop = None
                log(f"nobody here for {seconds / 60:g} minutes: stopping this deployment")
                asyncio.get_running_loop().run_in_executor(None, stop)
            for room in list(self.rooms.values()):
                if n % 2 == 0:
                    for m in room.members:
                        m.ping_sent = {k: v for k, v in m.ping_sent.items() if now - v < 10}
                        m.ping_sent[n] = now
                        m.send({"t": "ping", "id": n})
                    if n % 4 == 0 and room.match is None:
                        room.lobby_update()
                if room.match is None and now - room.touched > 6 * 3600:
                    for m in list(room.members):
                        m.send({"t": "closed", "msg": "The room was idle for too long."})
                    room.members.clear()
                    self.rooms.pop(room.code, None)
            for match in {m for m, _ in self.tokens.values()}:
                if match.over:
                    continue
                if not match.go:
                    if now - match.started > 120:            # games that never arrived
                        for s in range(match.n):
                            if not match.ready[s]:
                                match.drop(s, "did not load in two minutes")
                else:
                    match.tell_waiting(now)
                    v4 = all(p >= 4 for p in match.proto)
                    limit = QUIET_PLAY if v4 else match.quiet_limit
                    if now - match.advanced > limit:              # someone stopped sending
                        for s in match.missing():
                            if v4 and match.loading_until[s] > now:
                                continue                          # loading the next mission: allowed QUIET_LOAD
                            match.drop(s, f"no input for {now - match.advanced:.0f} seconds")

    async def pinger(self):
        while True:
            await asyncio.sleep(0.1)
            for match in {m for m, _ in self.tokens.values()}:
                match.ping_tick()

    async def start(self, host, port):
        self._server = await asyncio.start_server(self.handle, host, port)
        self._tasks.append(asyncio.ensure_future(self.housekeeping()))
        self._tasks.append(asyncio.ensure_future(self.pinger()))
        return self._server.sockets[0].getsockname()[1]

    async def close_all(self, why):
        """Tell every room the server is going, then close every connection (games see the server lost)."""
        for room in list(self.rooms.values()):
            for m in list(room.members):
                m.send({"t": "closed", "msg": why})
        for w in list(self.writers):
            try:
                await asyncio.wait_for(w.drain(), 1)
            except Exception:
                pass
            w.close()
        self.rooms.clear()

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


def run_in_thread(port=0, host="0.0.0.0", single=True):
    """Start a server on a background thread; returns (port, stop)."""
    import threading
    ready = threading.Event()
    box = {}

    def main():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        server = Server(single=single)
        try:
            box["port"] = loop.run_until_complete(server.start(host, port))
        except OSError as e:
            box["error"] = e
            ready.set()
            return
        box["loop"] = loop
        ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(server.stop())
            loop.close()

    thread = threading.Thread(target=main, name="ge7server", daemon=True)
    thread.start()
    ready.wait()
    if "error" in box:
        raise box["error"]

    def stop():
        box["loop"].call_soon_threadsafe(box["loop"].stop)
        thread.join(3)

    return box["port"], stop


def edgegap_self_stop():
    """On Edgegap: a function that stops this deployment (its injected ARBITRIUM_DELETE_URL/TOKEN), else None."""
    url, token = os.environ.get("ARBITRIUM_DELETE_URL", ""), os.environ.get("ARBITRIUM_DELETE_TOKEN", "")
    if not url or not token:
        return None

    def stop():
        try:
            req = urllib.request.Request(url, method="DELETE", headers={"Authorization": token})
            with urllib.request.urlopen(req, timeout=15) as r:
                log(f"self-stop: Edgegap answered {r.status}")
        except Exception as e:                       # Edgegap's own time limit still ends it
            log(f"self-stop failed: {e}")
    return stop


def main():
    ap = argparse.ArgumentParser(description="GoldenEye 007 PC port netplay match server")
    ap.add_argument("--port", type=int, default=2360)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--single", action="store_true", help="an empty room code joins the only room (local network use)")
    args = ap.parse_args()

    async def serve():
        server = Server(single=args.single)
        port = await server.start(args.host, args.port)
        log(f"ge7server: listening on {args.host}:{port}")
        stop = edgegap_self_stop()
        if stop:
            minutes = float(os.environ.get("EDGEGAP_IDLE_MINUTES", "10") or 10)
            server.idle_stop = (minutes * 60, stop)
            log(f"on Edgegap: deployment {os.environ.get('ARBITRIUM_REQUEST_ID', '?')}; it stops itself after "
                f"{minutes:g} minutes with nobody connected")
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, lambda s=sig: (log(f"{signal.Signals(s).name}: closing"), done.set()))
            except (NotImplementedError, RuntimeError):     # Windows: Ctrl+C still raises KeyboardInterrupt
                pass
        await done.wait()
        await server.close_all("The match server is shutting down.")
        await server.stop()
        log("ge7server: closed")

    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
