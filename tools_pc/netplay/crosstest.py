"""Cross-machine netplay check: one game on this machine, in a room on a match server, with no hands needed.

Run it on each machine (Windows, macOS, Linux; Python 3 standard library). One hosts, the others join the same
room code; every game plays generated input and writes a state trace. At the end each side prints the server's
verdict (how many state checks disagreed) and a short digest of its own trace every 600 ticks, so two machines
can be compared by pasting a few lines.

    python crosstest.py host --game <folder with the game and data/> --exe <game program> --code ABCDEF
                             [--server <host:port>] [--players 2] [--seconds 120] [--stage 1]
    python crosstest.py join --game <folder> --exe <game program> --code ABCDEF [--server ...] [--seconds 120]
    python crosstest.py digest <trace file>

--build is what the room compares between players (the launcher sends a hash of the game program, which differs
between platforms): give every machine the same word here. The game file (ROM) is still compared by its hash.

Exit code 0 = the server saw no disagreement. Same picture shape and field of view for everyone come from the
room; everything else is the machine's own.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ge7server  # noqa: E402
import nettest    # noqa: E402


def digest(trace_path: Path, step=600):
    ticks = nettest.load_trace(trace_path)
    if not ticks:
        print("no match ticks in the trace")
        return
    last = max(ticks)
    h = hashlib.sha1()
    for t in range(0, last + 1):
        state = ticks.get(t)
        if state is None:
            continue
        h.update((str(t) + "|" + "|".join(f"{k}={state[k]}" for k in sorted(state) if k != "ck")).encode())
        if t % step == 0 or t == last - 8:
            print(f"  tick {t:6d}  {h.hexdigest()[:16]}")
    print(f"  {len(ticks)} ticks traced, last {last} (the final few belong to the teardown; compare up to the last shared line)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("role", choices=("host", "join", "digest"))
    ap.add_argument("trace", nargs="?")
    ap.add_argument("--game", help="the folder the game runs in (its data/ holds the game file)")
    ap.add_argument("--exe", help="the game program")
    ap.add_argument("--server", default=os.environ.get("GE007_DEFAULT_SERVER", ""),
                    help="the match server (default: GE007_DEFAULT_SERVER)")
    ap.add_argument("--code", default="")
    ap.add_argument("--players", type=int, default=2, help="host: start when this many are in the room")
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--stage", type=int, default=1)
    ap.add_argument("--weapons", type=int, default=11)
    ap.add_argument("--aspect", default="16:9")
    ap.add_argument("--build", default="crosstest")
    ap.add_argument("--name", default="")
    ap.add_argument("--mission", type=int, default=0, help="host: a co-op story mission instead of a match (33 Dam, 34 Facility...)")
    ap.add_argument("--difficulty", type=int, default=0)
    ap.add_argument("--seed", type=int, default=0, help="host: the match seed, so a run can be played again (default: random)")
    ap.add_argument("--delay", type=int, default=0, help="host: a fixed input delay in ticks (default: measured by the server)")
    ap.add_argument("--chain", type=int, default=0,
                    help="co-op: end every mission at this game tick, count it completed and go on by itself: a whole "
                         "campaign in one session. EVERY machine must pass the same value")
    ap.add_argument("--fuzz", type=int, default=0, help="input generator seed (default: by seat)")
    ap.add_argument("--wait", type=int, default=900, help="how long to wait in the room for the others, seconds")
    ap.add_argument("--hidden", action="store_true", help="keep the game window hidden (GE_HIDDEN)")
    ap.add_argument("--dump", default="", help="game ticks FIRST-LAST: also dump whole player structs to crosstest.trace.dump (GE_NETDUMP)")
    ap.add_argument("--env", action="append", default=[],
                    help="KEY=VALUE for the game's environment (repeatable), e.g. GE_PACELOG=1; GE_ settings are otherwise not passed on")
    args = ap.parse_args()
    if args.role in ("host", "join") and not args.server:
        ap.error("name the match server: --server host:port (or set GE007_DEFAULT_SERVER)")

    if args.role == "digest":
        digest(Path(args.trace))
        return 0

    game, exe = Path(args.game).resolve(), Path(args.exe).resolve()
    rom = next(iter(sorted((game / "data").glob("*.z64"))))
    host, _, port = args.server.rpartition(":")
    lobby = nettest.Lobby(int(port), host)
    name = args.name or f"{args.role}-{sys.platform}"
    if args.role == "host":
        lobby.send(t="host", name=name, build=args.build, rom=nettest.sha16(rom), code=args.code)
    else:
        lobby.send(t="join", code=args.code, name=name, build=args.build, rom=nettest.sha16(rom))
    state = lobby.wait("lobby", 20)
    print(f"in room {ge7server.show_code(state['code'])} as player {state['you'] + 1}", flush=True)
    start = None
    if args.role == "host":
        config = {"stage": args.stage, "weapons": args.weapons, "aspect": args.aspect}
        if args.mission:
            config.update(coop=1, mission=args.mission, difficulty=args.difficulty)
        if args.seed:
            config["seed"] = args.seed
        if args.delay:
            config["delay"] = args.delay
        lobby.send(t="config", config=config)
        end = time.time() + args.wait
        while time.time() < end:
            state = lobby.wait("lobby", 30)
            if len(state["players"]) >= args.players:
                break
        else:
            print("nobody else joined")
            return 2
        time.sleep(3)                                     # a ping round for everyone
        lobby.pump()
        lobby.send(t="start")
    start = lobby.wait("start", args.wait)
    cfg = start["config"]
    print(f"match: {start['players']} players, this machine is player {start['seat'] + 1}, stage {cfg['stage']}, seed {start['seed']}", flush=True)

    trace = game / "crosstest.trace"
    status = game / "crosstest-status.txt"
    for f in (trace, status):
        f.unlink(missing_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GE_")}
    env.update({
        "GE_NETJOIN": args.server,
        "GE_NETTOKEN": start["token"],
        "GE_NETSTATUS": str(status),
        "GE_NETOPTS": (f"seat={start['seat']},seed={start['seed']},len={cfg['length']},weap={cfg['weapons']},aim={cfg['aim']},"
                       f"aspect={cfg['aspect']},fov={cfg['fov']},chars={'.'.join(map(str, start['chars']))},"
                       f"hcap={'.'.join(map(str, start['handicaps']))}"),
        "GE_STARTMP": f"{start['players']},{cfg['stage']},{cfg['scenario']}",
        "GE_MPVIRT": "3",
        "GE_NETPROBE": str(trace),
        "GE_NETFUZZ": str(args.fuzz or 100 + 77 * start["seat"]),
        "GE_STARTWEAPON": "25",
        "GE_QUITFRAME": str(args.seconds * 60 + 600),     # the game closes itself (loading frames included)
    })
    if args.hidden:
        env["GE_HIDDEN"] = "1"
    if args.dump:
        env["GE_NETDUMP"] = args.dump
    for kv in args.env:
        k, _, v = kv.partition("=")
        env[k] = v
    game_args = []
    if cfg.get("coop"):
        # a co-op mission: the solo stage on the command line, players topped up so generated input survives
        for key in ("GE_STARTMP", "GE_STARTWEAPON"):
            env.pop(key, None)
        env["GE_COOP"] = str(start["players"])      # the stage loads with the room's players
        env["GE_NETOPTS"] += ",coop=1,god=1"
        if args.chain:
            env["GE_NETOPTS"] += ",auto=1"
            env["GE_COOP_END"] = str(args.chain)
            env["GE_COOP_WIN"] = "1"
        game_args = [f"-level_{cfg['mission']:02d}"] + ([f"-hard{cfg['difficulty']}"] if cfg.get("difficulty") else [])
        print(f"co-op mission {cfg['mission']}, difficulty {cfg.get('difficulty', 0)}", flush=True)
    log = open(game / "crosstest.log", "w")
    proc = subprocess.Popen([str(exe)] + game_args, cwd=str(game), env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    end = time.time() + args.seconds + 240
    result = None
    while time.time() < end:
        lobby.pump()
        if lobby.last and lobby.last.get("result") and lobby.last.get("state") == "lobby":
            result = lobby.last["result"]
            break
        if proc.poll() is not None and time.time() > end - args.seconds - 180:
            pass
        time.sleep(0.5)
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()
    log.close()
    lobby.send(t="leave")
    text = (game / "crosstest.log").read_text(errors="replace")
    for line in text.splitlines():
        if "netplay: match started" in line or "netplay: stopped" in line or "netplay: match ended" in line or "DESYNC" in line \
                or "netplay: mission" in line or "the last mission" in line:
            print("  game:", line.strip()[:170])
    print("server:", result)
    digest(trace)
    ok = bool(result) and result.get("desyncs") == 0 and result.get("ticks", 0) > 600
    print("RESULT:", "IN STEP" if ok else "NOT CONFIRMED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
