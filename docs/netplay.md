---
title: Network play
---

# Network play (this fork)

Two to four people play a multiplayer match, each on their own PC, each with the whole screen for their own
view. Everyone needs the same build of this fork and the same game file (ROM).

## Start

Open **GoldenEye Launcher** (next to `ge007.x86_64.exe`).

- **Host a Game, Online**: press Open Room. The launcher shows a room code such as `K7Q-M4X`; give it to your
  friends. Nobody has to open a port or change a firewall.
- **Host a Game, Local Network**: the launcher shows this PC's address. Windows may ask once whether the launcher
  may accept connections; allow it for private networks.
- **Join a Game**: type the host's room code, or their address for a local-network game.

In the room the host picks the stage, scenario, length, weapons, aiming, the picture's shape and the field of
view; each player picks a character and a health handicap. The host presses **Start Match**; every game starts
by itself, and when the match is over everyone is back in the room.

## What is shared and what is yours

The picture's shape (for example 16:9) and the field of view are part of the match, because the game aims with
them: a monitor of another shape gets bars. Everything else is your own: resolution, anti-aliasing, draw
distance, HUD size, mouse and stick speed, invert look, bindings.

A network match always uses the Modern control scheme, and controller rumble is off.

## How it stays in step

Each PC runs the whole match itself. Your game sends only your controls; the match server joins everyone's
controls for a tick and sends them back, and each game advances when they arrive. What you press takes effect a
few ticks later (the input delay, chosen from the measured connection when the match starts: 2 ticks on a local
network, about 6 on a typical internet line). If one player's connection stalls, everyone waits for it; a player
who is gone for 12 seconds is dropped and their character stands still.

The games compare a checksum of the match every half second. If they ever differ the log says `DESYNC`, and the
room says so after the match: that means the builds or game files are not the same, or there is a bug.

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
`fly.toml` and `Dockerfile` beside it deploy it to Fly.io. The launcher's Files panel has the server address.

## For developers

`tools_pc/netplay/nettest.py` runs the lobby, the server and 2-4 copies of the game on one PC and compares
their state traces. Design notes and measurements: findings `FORK-N1`.
