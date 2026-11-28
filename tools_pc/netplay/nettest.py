"""End-to-end netplay test: a real lobby, a real server and 2-4 copies of the game on this PC.

Each copy runs in its own sandbox folder (its own ini, save, log and state trace), joins the room through the
same lobby messages the launcher sends, and plays a match. Afterwards the copies' per-tick state traces are
compared; they must be identical, and the server must report no desync.

    python nettest.py --exe <ge007.x86_64.exe> --data <folder with the ROM, ini, save> --work <scratch folder>
        [--players 2] [--seconds 60] [--stage 1] [--tag run] [--delay 0]
        [--input fuzz|script|idle]      fuzz: the generator in netplay.c (after input.c)
                                        script: scripted raw pad and mouse input ahead of input.c
        [--ini b:Input.PadLookInvertY=1 ...]   change one copy's ini (name:Key=Value)
        [--env b:NAME=value ...]               set one copy's environment variable
        [--lag a:80 ...]                       delay one copy's connection by that many ms each way

Exit code 0 = the copies stayed in step.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ge7server  # noqa: E402

NAMES = "abcd"
DLLS = ("SDL2.dll", "zlib1.dll", "libgcc_s_seh-1.dll", "libstdc++-6.dll", "libwinpthread-1.dll")

# Raw input ahead of input.c, per copy: mouse look, the stick, C-buttons, fire, aim, crouch, weapon change.
SCRIPTS = {
    "a": "300:CUPHOLD;900:MDX6;1500:MDX-4,ZHOLD;2300:MDY2;3000:CNONE,ZREL;3300:CRIGHTHOLD,MDX10;4200:CNONE,RHOLD;"
         "4700:MDX2,MDY-1;5400:RREL,MDX0,MDY0;5800:CUPHOLD,CHOLD;6600:CREL,MDX-8;7400:A;7600:ZHOLD,MDX3;8600:ZREL,CNONE;"
         "9000:CDOWNHOLD,MDX-1;9900:CNONE,MDX0;10300:CUPHOLD,MDX5,MDY1;11500:MDY-1,ZHOLD;12500:ZREL,MDX-7;13500:CLEFTHOLD",
    "b": "300:CUPHOLD,SRIGHT;1100:SNONE;1500:SLEFT,ZHOLD;2500:SNONE,ZREL;2900:CLEFTHOLD,SUP;3600:SNONE,CNONE;"
         "4000:CUPHOLD,SRIGHT;4900:SDOWN;5300:SNONE,RHOLD;5900:SLEFT;6400:RREL,SNONE;6800:CHOLD;7500:CREL,A;"
         "7900:SRIGHT,ZHOLD;8900:SNONE,ZREL;9300:CDOWNHOLD;9900:CUPHOLD,SLEFT;10900:SNONE;11300:SRIGHT,ZHOLD;12600:ZREL,SNONE",
    "c": "400:CUPHOLD;1000:MDX-5;2000:MDX5,ZHOLD;3000:ZREL,MDX0;3400:CLEFTHOLD;4400:CUPHOLD,MDX3;5600:MDX-3,RHOLD;"
         "6300:RREL;6700:ZHOLD,MDX1;7700:ZREL,CHOLD;8300:CREL,MDX-6;9300:MDX0,A;9700:CUPHOLD,MDX3,ZHOLD;11000:ZREL,MDX-3",
    "d": "350:CUPHOLD,SLEFT;1250:SNONE;1650:SRIGHT,ZHOLD;2650:ZREL;3050:CRIGHTHOLD,SNONE;3950:CUPHOLD,SLEFT;5000:SNONE,RHOLD;"
         "5600:RREL,SRIGHT;6500:SNONE,CHOLD;7100:CREL;7500:ZHOLD,SLEFT;8600:ZREL,SNONE;9000:A;9400:CUPHOLD,SRIGHT,ZHOLD;10800:ZREL",
}


def sha16(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


class Lobby:
    """A launcher's lobby connection, blocking, for tests."""

    def __init__(self, port, host="127.0.0.1"):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.sock.sendall(ge7server.LOBBY_HELLO)
        self.buf = b""
        self.last = None

    def send(self, **msg):
        self.sock.sendall((json.dumps(msg) + "\n").encode())

    def wait(self, kind, timeout=10.0):
        end = time.time() + timeout
        while time.time() < end:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                msg = json.loads(line)
                if msg["t"] == "ping":
                    self.send(t="pong", id=msg["id"])
                elif msg["t"] == "lobby":
                    self.last = msg
                    if kind == "lobby":
                        return msg
                elif msg["t"] == "error":
                    raise RuntimeError(msg["msg"])
                elif msg["t"] == kind:
                    return msg
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                continue
            if not data:
                raise RuntimeError("lobby connection closed")
            self.buf += data
        raise TimeoutError(kind)

    def pump(self):
        try:
            self.wait("never", 0.05)
        except TimeoutError:
            pass


def lag_proxy(target_port: int, ms: float) -> int:
    """A local TCP proxy that delays every byte by `ms` each way; returns its port."""
    ready = threading.Event()
    box = {}

    async def pipe(reader, writer):
        loop = asyncio.get_running_loop()
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                loop.call_later(ms / 1000.0, writer.write, data)
        except ConnectionError:
            pass
        finally:
            loop.call_later(ms / 1000.0 + 0.05, writer.close)

    async def handle(reader, writer):
        up_r, up_w = await asyncio.open_connection("127.0.0.1", target_port)
        for w in (writer, up_w):
            s = w.get_extra_info("socket")
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))

    def main():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        server = loop.run_until_complete(asyncio.start_server(handle, "127.0.0.1", 0))
        box["port"] = server.sockets[0].getsockname()[1]
        ready.set()
        loop.run_forever()

    threading.Thread(target=main, daemon=True).start()
    ready.wait()
    return box["port"]


def fault_proxy(target_port: int, mode: str, after: float) -> int:
    """A local TCP proxy that breaks the FIRST connection through it `after` seconds in: "down" stops passing the
    server's data to the game, "up" the game's to the server (both leave the connection open, as a stalled one
    looks), "cut" closes it. Later connections (a reconnect) pass normally. Returns its port."""
    ready = threading.Event()
    box = {"count": 0}

    async def pipe(reader, writer, state, direction):
        n, end = 0, "eof"
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                if state["broken"] and mode == direction:
                    continue                      # swallowed: the stall
                writer.write(data)
                n += len(data)
        except (ConnectionError, OSError) as err:
            end = type(err).__name__
        finally:
            if os.environ.get("FAULT_PROXY_DEBUG"):
                print(f"fault proxy: connection {state['id']} {direction} ended ({end}) after {n} bytes", flush=True)
            try:
                writer.close()
            except Exception:
                pass

    async def handle(reader, writer):
        box["count"] += 1
        first = box["count"] == 1
        state = {"broken": False, "id": box["count"]}
        up_r, up_w = await asyncio.open_connection("127.0.0.1", target_port)
        for w in (writer, up_w):
            w.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if first:
            def fault():
                state["broken"] = True
                print(f"fault proxy: {mode} on the first connection", flush=True)
                if mode == "cut":
                    writer.close()
                    up_w.close()
            asyncio.get_running_loop().call_later(after, fault)
        await asyncio.gather(pipe(reader, up_w, state, "up"), pipe(up_r, writer, state, "down"))

    def main():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        server = loop.run_until_complete(asyncio.start_server(handle, "127.0.0.1", 0))
        box["port"] = server.sockets[0].getsockname()[1]
        ready.set()
        loop.run_forever()

    threading.Thread(target=main, daemon=True).start()
    ready.wait()
    return box["port"]


def make_sandbox(work: Path, name: str, exe: Path, data: Path, ini_edits: list[str]) -> Path:
    box = work / name
    (box / "data").mkdir(parents=True, exist_ok=True)
    if not any((box / "data").glob("*.z64")):
        shutil.copytree(data, box / "data", dirs_exist_ok=True)
    for dll in DLLS:
        src = data.parent / dll
        if src.exists():
            shutil.copy2(src, box / dll)
    shutil.copy2(exe, box / exe.name)
    ini = box / "data" / "ge007.ini"
    clean = box / "data" / "ge007.ini.clean"
    if not clean.exists():
        shutil.copy2(ini, clean)
    lines = clean.read_text(encoding="utf-8", errors="replace").splitlines()
    for edit in ini_edits:
        key, _, value = edit.partition("=")
        section, _, option = key.rpartition(".")          # the section may have a dot of its own (Input.Bind)
        out, in_section, done = [], False, False
        for line in lines:
            s = line.strip()
            if s.startswith("["):
                if in_section and not done:
                    out.append(f"{option} = {value}")
                    done = True
                in_section = s.strip("[]").lower() == section.lower()
            elif in_section and s.split("=")[0].strip().lower() == option.lower():
                line = f"{option} = {value}"
                done = True
            out.append(line)
        if not done:
            if not in_section:
                out.append(f"[{section}]")
            out.append(f"{option} = {value}")
        lines = out
    ini.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return box


def fields(line):
    head, *players = line.rstrip("\n").split(" | ")
    out = {}
    for tok in head.split()[1:]:
        k, _, v = tok.partition("=")
        out[k] = v
    for i, p in enumerate(players):
        for tok in p.split():
            k, _, v = tok.partition("=")
            out[f"p{i + 1}.{k}"] = v
    return out


def load_trace(path: Path):
    """match tick -> state (the last line logged for a tick wins); lines outside the match are skipped."""
    ticks = {}
    if not path.exists():
        return ticks
    for line in path.read_text().splitlines():
        f = fields(line)
        nt = int(f.get("nt", "-1"))
        if nt >= 0:
            f.pop("gt", None)
            ticks[nt] = f
    return ticks


def compare(traces: dict[str, dict]) -> bool:
    names = sorted(traces)
    ok = True
    base = traces[names[0]]
    for other in names[1:]:
        t = traces[other]
        if not base or not t:
            print(f"  {names[0]} vs {other}: no match ticks traced ({len(base)} / {len(t)})")
            ok = False
            continue
        last = min(max(base), max(t)) - 8      # the last few ticks belong to the teardown (connections closing)
        common = [k for k in sorted(base) if k in t and k <= last]
        first = next((k for k in common if base[k] != t[k]), None)
        if first is None:
            print(f"  {names[0]} vs {other}: IDENTICAL for {len(common)} ticks (to tick {last})")
        else:
            ok = False
            diff = [k for k in base[first] if base[first].get(k) != t[first].get(k)]
            print(f"  {names[0]} vs {other}: FIRST DIFFERENCE at tick {first} of {last}: {diff[:8]}")
            for k in diff[:4]:
                print(f"      {k}: {base[first].get(k)} vs {t[first].get(k)}")
    return ok


def summary(trace: dict, players: int):
    if not trace:
        return
    ticks = sorted(trace)
    for p in range(1, players + 1):
        pos = {(trace[t].get(f"p{p}.pos")) for t in ticks}
        th = {trace[t].get(f"p{p}.th") for t in ticks}
        va = {trace[t].get(f"p{p}.va") for t in ticks}
        cr = {trace[t].get(f"p{p}.cr") for t in ticks}
        cx = {trace[t].get(f"p{p}.cx") for t in ticks}
        hp = {trace[t].get(f"p{p}.hp") for t in ticks}
        deaths = sum(1 for a, b in zip(ticks, ticks[1:])
                     if trace[a].get(f"p{p}.dead") == "0" and trace[b].get(f"p{p}.dead") != "0")
        st = {trace[t].get(f"p{p}.st") for t in ticks}
        print(f"    player {p}: {len(pos)} positions, {len(th)} headings, {len(va)} pitches, {len(cx)} crosshair x, "
              f"stances {sorted(cr, key=str)}, styles {sorted(st, key=str)}, {len(hp)} health values, {deaths} deaths")



def game_running(name):
    """A copy of the game already running (its trace and save would collide)."""
    if os.name == "nt":
        return subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + name], capture_output=True, text=True).stdout.count(name) > 0
    return subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0


def close_games(procs):
    """Asks every copy to quit as a player would. Windows: the window's close button; elsewhere SIGTERM,
    which SDL turns into a quit event, so the exit path still flushes the trace."""
    if os.name == "nt":
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-Process ge007* -ErrorAction SilentlyContinue | ForEach-Object { [void]$_.CloseMainWindow() }"],
                       capture_output=True)
        return
    for p in procs:
        if p.poll() is None:
            p.terminate()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--players", type=int, default=2)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--stage", type=int, default=1)
    ap.add_argument("--scenario", type=int, default=0)
    ap.add_argument("--weapons", type=int, default=5)
    ap.add_argument("--length", type=int, default=2)
    ap.add_argument("--mission", default="", help="co-op: the solo level number, as in -level_XX (33 Dam, 34 Facility...)")
    ap.add_argument("--difficulty", type=int, default=0, help="co-op: 0 Agent, 1 Secret Agent, 2 00 Agent")
    ap.add_argument("--god", action="store_true", help="players are topped up every tick (generated input survives)")
    ap.add_argument("--end-at", type=int, default=0, help="co-op: every mission is ended at this game tick (GE_COOP_END)")
    ap.add_argument("--win", action="store_true", help="co-op: an ended mission counts as completed, so the next one loads")
    ap.add_argument("--auto", action="store_true", help="co-op: the mission report continues by itself")
    ap.add_argument("--fixseed", action="store_true", help="co-op: every load of a stage gets the same seed")
    ap.add_argument("--seed", type=int, default=0, help="the match seed (default: the server's)")
    ap.add_argument("--aspect", default="16:9")
    ap.add_argument("--fov", type=int, default=100)
    ap.add_argument("--delay", type=int, default=0)
    ap.add_argument("--tag", default="run")
    ap.add_argument("--input", choices=("fuzz", "script", "idle"), default="fuzz")
    ap.add_argument("--ini", action="append", default=[])
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--lag", action="append", default=[])
    ap.add_argument("--fault", action="append", default=[],
                    help="<copy>:<down|up|cut>@<seconds>: break that copy's first connection to the server then (tests reconnect)")
    ap.add_argument("--show", action="store_true", help="leave the game windows visible")
    ap.add_argument("--server", default="", help="use a running match server (address:port) instead of starting one here")
    args = ap.parse_args()
    if args.seed:
        ge7server.secrets.randbits = lambda bits: args.seed          # the same match seed run after run

    exe, data, work = Path(args.exe), Path(args.data), Path(args.work)
    names = NAMES[:args.players]
    per_ini = {n: [e.split(":", 1)[1] for e in args.ini if e.split(":", 1)[0] in (n, "*")] for n in names}
    per_env = {n: dict(e.split(":", 1)[1].split("=", 1) for e in args.env if e.split(":", 1)[0] in (n, "*")) for n in names}
    lag = {e.split(":")[0]: float(e.split(":")[1]) for e in args.lag}
    fault = {e.split(":")[0]: (e.split(":")[1].split("@")[0], float(e.split("@")[1])) for e in args.fault}

    if game_running(exe.name):
        print("a copy of the game is already running")
        return 2

    if args.server:
        server_host, _, server_port = args.server.rpartition(":")
        port, stop = int(server_port), (lambda: None)
    else:
        server_host = "127.0.0.1"
        port, stop = ge7server.run_in_thread(0, "127.0.0.1")
    build, rom = sha16(exe), sha16(next(data.glob("*.z64")))
    lobbies = []
    host = Lobby(port, server_host)
    host.send(t="host", name="tester-a", build=build, rom=rom)
    code = host.wait("lobby")["code"]
    lobbies.append(host)
    for n in names[1:]:
        lb = Lobby(port, server_host)
        lb.send(t="join", code=code, name="tester-" + n, build=build, rom=rom)
        lb.wait("lobby")
        lobbies.append(lb)
    host.send(t="config", config={"coop": 1 if args.mission else 0, "mission": int(args.mission or 33), "difficulty": args.difficulty,
                                  "stage": args.stage, "scenario": args.scenario, "weapons": args.weapons, "length": args.length,
                                  "aspect": args.aspect, "fov": args.fov, "delay": args.delay})
    end = time.time() + (4.5 if not args.delay else 0.3)      # two ping rounds, so the delay is measured
    while time.time() < end:
        for lb in lobbies:
            lb.pump()
    host.send(t="start")
    starts = [lb.wait("start") for lb in lobbies]
    print(f"room {code}: {args.players} players, delay {starts[0]['delay']} ticks, input {args.input}")

    procs = []
    for i, n in enumerate(names):
        st = starts[i]
        cfg = st["config"]
        box = make_sandbox(work, n, exe, data, per_ini[n])
        trace, logf, status = work / f"{args.tag}-{n}.trace", work / f"{args.tag}-{n}.log", work / f"{args.tag}-{n}.status"
        for f in (trace, logf, status):
            f.unlink(missing_ok=True)
        env = dict(os.environ)
        for k in list(env):
            if k.startswith("GE_"):
                del env[k]
        game_port = lag_proxy(port, lag[n]) if n in lag else fault_proxy(port, *fault[n]) if n in fault else port
        env.update({
            "GE_NETJOIN": f"{server_host if n not in lag and n not in fault else '127.0.0.1'}:{game_port}",
            "GE_NETTOKEN": st["token"],
            "GE_NETSTATUS": str(status),
            "GE_NETOPTS": "seat={seat},seed={seed},len={length},weap={weapons},aim={aim},aspect={aspect},fov={fov}".format(seat=st["seat"], seed=st["seed"], **{k: v for k, v in cfg.items() if k != "seed"})
                          + ",chars=" + ".".join(map(str, st["chars"])) + ",hcap=" + ".".join(map(str, st["handicaps"])),
            "GE_STARTMP": f"{st['players']},{cfg['stage']},{cfg['scenario']}",
            "GE_MPVIRT": "3",
            "GE_NETPROBE": str(trace),
        })
        game_args = []
        if args.mission:
            del env["GE_STARTMP"]
            env["GE_COOP"] = str(st["players"])      # the stage loads with the room's players
            env["GE_NETOPTS"] += ",coop=1" + (",god=1" if args.god else "") + (",auto=1" if args.auto else "")                 + (",fixseed=1" if args.fixseed else "")
            if args.end_at:
                env["GE_COOP_END"] = str(args.end_at)
            if args.win:
                env["GE_COOP_WIN"] = "1"
            game_args = [f"-level_{args.mission}"] + ([f"-hard{args.difficulty}"] if args.difficulty else [])
        if args.input == "fuzz":
            env["GE_NETFUZZ"] = str(100 + i * 77)
        elif args.input == "script":
            env["GE_INPUTSCRIPT"] = SCRIPTS[n]
            env["GE_INPUTSCRIPT_MS"] = "1"
        env.update(per_env[n])
        out = open(logf, "w")
        procs.append((n, subprocess.Popen([str(box / exe.name)] + game_args, cwd=box, env=env, stdout=out, stderr=subprocess.STDOUT,
                                          creationflags=(0 if args.show else 0x08000000) if os.name == "nt" else 0), out))
        time.sleep(0.3)

    end = time.time() + args.seconds
    while time.time() < end and any(p.poll() is None for _, p, _ in procs):
        for lb in lobbies:
            lb.pump()
        time.sleep(0.2)
    # close the windows the way a player would (the exit path flushes the trace)
    close_games([p for _, p, _ in procs])
    for n, p, out in procs:
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()
        out.close()
    time.sleep(0.5)
    result = None
    try:
        result = host.wait("lobby", 3).get("result")
        for _ in range(10):
            if result:
                break
            result = host.wait("lobby", 3).get("result")
    except Exception:
        pass
    stop()

    traces = {n: load_trace(work / f"{args.tag}-{n}.trace") for n in names}
    ok = compare(traces)
    summary(traces[names[0]], args.players)
    for n in names:
        text = (work / f"{args.tag}-{n}.log").read_text(errors="replace")
        bad = [ln for ln in text.splitlines() if "DESYNC" in ln or "netplay: lost" in ln or "will not stay in step" in ln]
        if bad:
            ok = False
            print(f"  {n} log: " + " | ".join(bad[:3]))
    print(f"server: {result}")
    if not result or result.get("desyncs"):
        ok = False
    print("RESULT:", "IN STEP" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
