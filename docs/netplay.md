---
title: Network play
---

# Network play (this fork)

Two to four people play a multiplayer match, each on their own PC, each with the whole screen for their own
view. Everyone needs the same build of this fork and the same game file (ROM).

## Start

Open **GoldenEye Launcher** (next to the game) and pick one of the three cards; the file folder on the right
holds that card's choices.

- **Host a Game, Online**: press Open Room. The launcher shows a room code such as `K7Q-M4X`; Copy puts the
  invite on the clipboard for your friends. Nobody has to open a port or change a firewall.
- **Host a Game, Local Network**: your launcher runs the match server itself and shows this machine's address.
  The system may ask once whether the launcher may accept connections; allow it for private networks.
- **Join a Game**: type the host's room code, or their address for a local-network game. The file says which
  server it will ask before you press Join.

Play is never peer to peer: online, every game talks to the match server; on a local network, to the host's
launcher.

### The match server

Online rooms live on a match server: one you run yourself, or one a friend runs (no server is built in; running
one takes a few minutes, see [`tools_pc/netplay/SERVER.md`](../tools_pc/netplay/SERVER.md)). Host a Game and Join a
Game both have a **Match Server** field. Type the server there: a name (`myserver.fly.dev`), a name and port
(`myserver.fly.dev:2400`), or a URL pasted from a browser (`https://myserver.fly.dev/`). Port 2360 is used when none
is given. Every server you type is saved, and the arrows beside the field (or Left and Right) pick among the saved
ones. **Check** asks the server whether it is up
and runs the same version of network play, and shows the round trip.

A room code belongs to one server, so the invite Copy gives names it, `K7Q-M4X @ myserver.fly.dev`, and the Join field takes it whole, whatever the joiner's own Match Server says.

The launcher holds no account, key or token, and nothing ships with an address: someone in the group runs a match
server (on Fly.io, on Edgegap, or on any computer; [`SERVER.md`](../tools_pc/netplay/SERVER.md)) and everyone types
its address. An Edgegap server's address always has its port (`<id>.pr.edgegap.net:31504`).

The **Online** tile: a host's room is **Private** (code only) or **Public** (listed under **Find a Game** for
everyone on the same server, version and game file), with a **Room Name** and an optional **Password** (kept and sent
as its hash only). **Find a Game** lists the server's public rooms; picking one fills in the Join field, and a room
with a password asks for it (so does joining one by a code typed or sent). A room on your own network never has one.

If a server cannot be reached, runs another version, is full or has no such room, the launcher says so under
the field the address came from, naming the server it asked.

In the room the host picks the stage, scenario, length, weapons, aiming, the picture's shape and the field of
view; each player picks a character and a health handicap. The host presses **Start Match**; every game starts
by itself, and when the match is over everyone is back in the room.

## Co-op missions

Two to four people can play the story missions together, each on their own machine. In the room the host sets
**Game** to **Co-op Mission** and picks the mission and the difficulty; the mission starts with everyone in
the room (two, three or four players). The host presses **Start Mission**.

- Every player is Bond, with the mission's own weapons and objectives. Guards go for whoever is nearest.
- Everyone starts side by side at the mission's start. An objective is done when any player does it;
  everyone is told.
- A player who goes down presses fire to rejoin beside a partner who is still standing. The mission fails
  when every player is down at the same time.
- Start opens Bond's watch for whoever pressed it. The watch stops the game for everyone; the others see the
  world standing still and a note saying who paused. One player holds the watch at a time.
- When a mission ends, every player gets a report: the mission, whether it was completed, each objective and
  the time. When everyone has pressed fire, the game goes on by itself: the next mission after a completed
  one, the same mission again after a failure or when every player went down. The games stay open and
  connected in between; while another player's game is still loading, yours waits.
- Pressing Start (the pause button) on the report, and Start again a moment later to confirm, takes everyone back to the room, and so does Abort in the watch. The room's
  Mission row then stands on the mission you would have gone on with. After the last mission (Egyptian) the
  session ends in the room.
- The order is the game's: Dam to Cradle, then Aztec and Egyptian. Nothing is written to a save file: any
  mission can be picked in the room at any time, and finishing one unlocks nothing.
- The fly-by before a mission is skipped.
- A mission is drawn at the game's original draw distance and fog on every machine; your own Draw Distance
  and Fog Distance settings wait until you are back in solo play or a deathmatch. (Guards move while they
  are on screen, so two machines drawing different distances would stop playing the same mission.)

## What is shared and what is yours

The picture's shape (for example 16:9) and the field of view are part of the match, because the game aims with
them: a monitor of another shape gets bars. Everything else is your own: resolution, anti-aliasing, draw
distance, HUD size, mouse and stick speed, invert look, bindings.

A network match always uses the Modern control scheme, and controller rumble is off.

## How it stays in step

Each PC runs the whole match itself. Your game sends only your controls; the match server joins everyone's
controls for a tick and sends them back, and each game advances when they arrive. What you press takes effect a
few ticks later (the input delay, chosen from the measured connection when the match starts: 2 ticks on a local
network, about 6 on a typical internet line). If one player's connection stalls, everyone waits for it.

When a connection stops working during a match (nothing arrives for 3 seconds, or the server says it is still
waiting for your controls), your game opens a new connection by itself and the server sends what you missed; the
others wait a few seconds and play goes on in step. A player who does not come back within 12 seconds is dropped
and their character stands still (in co-op, a player loading the next mission may take up to 90 seconds). A
player who quits is dropped at once. If your game hears nothing at all from the server for 20 seconds, the match
ends and the launcher says why.

The games compare a checksum of the match every half second. If they ever differ the log says `DESYNC`, and the
room says so after the match: that means the builds or game files are not the same, or there is a bug.

## The launcher's own settings

- **Controls › Keys and Buttons** rebinds any action: two keys or mouse buttons and two controller buttons
  each. Choose a box and press the key or button for it; Delete clears a box, Esc (or the controller's Back)
  cancels. A key already used by another action moves to the new one. They are the game's own bindings
  (`[Input.Bind]` and `[Input.Pad]` in `data/ge007.ini`, the same ones F10 edits), saved when you press Play.
  Keys are stored as physical key positions, so they stay put on any keyboard layout. Changing a controller
  button switches the controller to the game's *Custom* buttons, starting from the ones you had.
- **Files › Updates** asks GitHub for this project's latest release, only when you choose it. A newer one is
  downloaded, checked against the release's SHA-256, and installed over this copy; `data/` (your game file,
  settings, saves, logs) and `art/` are never touched, and the launcher starts again. On Windows the installer
  does the copying, after the launcher has closed. Packages carry `release.txt`, the release they came from.
- **Music:** the game's watch music, recorded once from your own game (the launcher runs it hidden and silent
  for about a minute, the first time the game folder has the game's prepared files) and kept as
  `data/launcher-music.wav`. The **Music** switch at the bottom left (or M) turns it off, and that is
  remembered. While the game runs the launcher closes its audio device and SDL's audio, so it holds no audio
  device and runs no audio code of its own.

## Setting up another PC

`GoldenEye-007-Netplay-Setup.exe` (built by `tools_pc/installer/build_setup.py` from a working install) is one
file: no administrator rights, no registry. It unpacks the game and launcher into a folder of your choice, copies
your own game file into it after checking it is the US version, and adds shortcuts. The game file is never inside
the installer; put your `.z64` next to it and it is picked up by itself. Every PC set up from the same installer
runs the same build, which the room requires.

## On a Mac

`GoldenEye-007-Netplay-macOS.tar.gz` (Apple silicon; the game needs macOS 11, the launcher macOS 13) unpacks to a
folder, **GoldenEye 007 Netplay**: keep it somewhere of your own, such as `~/Games`, and open **GoldenEye
Launcher** in it. The first time, press Play and choose your own GoldenEye 007 (US) `.z64`: the launcher checks
it and copies it into the folder's `data`, and the game prepares the rest from it. It is not notarized: the first
time, right-click the launcher and choose Open, or run `xattr -dr com.apple.quarantine <folder>`.

A Mac and a Windows PC play together when both run the same network play release: rooms compare a build identity
both platforms share (`netplay-build.txt` beside the game), not the program file. Built by
`tools_pc/installer/build_mac.sh` (the release recipe is at its top).

## Running the match server yourself

`tools_pc/netplay/ge7server.py` is the server (Python 3, standard library): `python ge7server.py --port 2360`.
`fly.toml` and `Dockerfile` beside it deploy it to Fly.io (`flyctl deploy --ha=false`, with a dedicated IPv4,
port 2360). Every player then types that server under Match Server, or joins with the `CODE @ server` invite.
On Edgegap: `edgegap.json` (the app version: TCP 2360 named `gameport`), with the game-servers repository's steps
(`SERVER.md`). `tools_pc/netplay/test_rooms.py` checks the room list and passwords.

## For developers

`tools_pc/netplay/nettest.py` runs the lobby, the server and 2-4 copies of the game on one PC and compares
their state traces; `crosstest.py` does the same between two machines.
