<p align="center">
  <img src="docs/img/icon/ge007-icon.png" width="112" alt="GoldenEye Uplink">
</p>

<h1 align="center">GoldenEye Uplink</h1>

<p align="center">
  GoldenEye 007 (Nintendo 64, 1997) played together over the internet: deathmatch for two to four players
  and the whole story campaign in co-op for up to four, each player on their own PC or Mac with the whole
  screen. Windows, macOS and Linux, in the same room.
</p>

<p align="center">
  <a href="https://github.com/Joshspeakman/goldeneye-uplink/releases/latest"><b>Download the latest release</b></a>
  &nbsp;·&nbsp; <a href="docs/netplay.md">How network play works</a>
  &nbsp;·&nbsp; <a href="tools_pc/netplay/SERVER.md">Run a match server</a>
</p>

**You need your own GoldenEye 007 ROM (US version, `.z64`).** Nothing from the game is in this repository or
in the downloads: the launcher checks your file and the game prepares everything else from it on your machine.

Uplink runs the game's own code natively, compiled from the reconstructed source of the
[GoldenEye 007 decompilation](https://github.com/n64decomp/007). It is not an emulator. It is built on the
[GoldenEye 007 PC port](https://github.com/jkdansereau/goldeneye-pc-port) and has grown well beyond it: online
deathmatch, an online co-op campaign, a launcher, a match server, installers and a run of fixes
([Built on](#built-on) has the details).

<p align="center">
  <img src="docs/media/goldeneye-gh-preview.gif" width="64%"
       alt="GoldenEye 007 running natively: the Facility, the Dam sniper rifle and split-screen multiplayer">
</p>

## Contents

- [What Uplink adds](#what-uplink-adds)
- [Coming in the next release](#coming-in-the-next-release)
- [Install](#install)
- [Playing together](#playing-together)
- [Controls](#controls)
- [FAQ](#faq)
- [Building from source](#building-from-source)
- [Documentation](#documentation)
- [Built on](#built-on)
- [Legal](#legal)

## What Uplink adds

### Online deathmatch

- **Two to four players, each on their own computer** with the whole screen for their own view. The HUD,
  radar and menus are laid out for a full screen; sound is heard from your own player.
- **Rooms with a code.** The host opens a room and gets a code like `K7Q-M4X`. The invite names the server too
  (`K7Q-M4X @ myserver.example.org`), so friends paste it whole. Nobody opens a port or changes a firewall.
- **The host sets up the match** (stage, scenario, length, weapons, aiming, the picture's shape and field of
  view). Each player picks a character and a health handicap. When the match ends, everyone is back in the
  room.
- **Local network play.** Host a Game › Local Network runs the server inside the host's launcher; friends join
  by its address.
- **Windows, macOS and Linux play in the same room.** All three compute the identical match. That took fixes
  of its own: the game's own sine and cosine on every system, no fused multiply-add on Apple silicon, and a
  fixed order for two random numbers that compilers evaluated differently.
- **Built to stay in step.** Every game runs the whole match and sends only its controls. The input delay is
  measured from each connection before the start (about 2 ticks on a local network, 5 to 6 online). A
  dropped connection reconnects by itself and catches up. A player who leaves is dropped cleanly. The games
  compare a checksum twice a second and report any difference.

### The story campaign in co-op

- **Up to four players** in the solo missions, every player as Bond, each on their own machine.
- Everyone starts side by side. An objective is done when anyone does it, and everyone is told. Guards go
  for whoever is nearest.
- **A player who goes down rejoins** beside a partner who is still standing. The mission fails only when
  everyone is down at once.
- **Bond's watch is a shared pause**: whoever opens it stops the game for everyone, and the others see who
  paused.
- **Missions chain together.** Each one ends in a report for every player (objectives, time, completed or
  not), then the next mission loads by itself, in the game's order from Dam to Egyptian. Any mission can be
  picked in the room at any difficulty; nothing is written to your save.
- **Two-player co-op on one machine** too: *Co-op Missions* in the game's mode-select menu, with a second
  controller.

### The launcher

- **One window for every system** (Windows, macOS, Linux). Pick Single Player, Host a Game or Join a Game, and
  the file folder on the right holds that card's choices.
- **The settings you need before playing**: display, frame rate, anti-aliasing, field of view, HUD size,
  mouse and stick speed, invert look, crouch mode, control scheme, volume. They're written to the game's own
  settings file; F10 in the game opens every other setting.
- **Your game's own pictures.** The character-select photos come from your ROM and fill the room's seats.
- **Fully usable with a controller**, and only when the launcher is the window in front.
- **Your own match servers** are saved; *Check* asks a server whether it's up, runs your version, and how far
  away it is.
- **Find Game** when the launcher can't see the game folder, and a window that fits small screens.

### Installers

- **Windows:** one `Setup.exe`, no administrator rights and no registry. It checks your ROM, adds shortcuts,
  and running it again over an install keeps your settings and saves.
- **macOS (Apple silicon):** a folder with the launcher app beside the game. The launcher asks for your ROM the
  first time and copies it in.
- **Linux (x86-64):** a folder with the game and the launcher.

### In the game

- **Escape opens the options menu** while you play, with Quit to Desktop.
- **Brightness, contrast and saturation** on the Video page.
- **Smoother motion above 60 fps**: mouse turns are no longer held to 60 Hz steps, and the in-between frames now
  work in split screen and network matches too, for players, props and turns.
- **No App Nap** on macOS during a network match, so a game in the background keeps time.

### Fixed since the original port

Measured against the version Uplink started from (v0.6.0):

- A **crash in solo play above 60 fps**: a model that was never drawn could hand the render thread a bad
  matrix.
- An **occasional start-up stall** where the game never drew its first frame (about 1 launch in 60 under load).
  A one-shot timer could be switched off just after it was set again.
- A **hang when a level loads** after a long session: the sound player's event queue could run dry. Two more
  waits on the music that could hang a load are fixed too.
- The cross-platform fixes listed under [Online deathmatch](#online-deathmatch).

## Coming in the next release

These are on `main` now and go out with the next release:

- **Keys and Buttons, in the launcher:** rebind any action to any key, mouse button or controller button,
  two choices per action, keyboard and controller side by side. A key already in use moves to the new action.
  The game reads them as physical keys, so they work on any keyboard layout.
- **Updates, in the launcher:** *Files › Updates* checks this repository's latest release. It downloads the
  file for your system, checks it against the release's SHA-256, and installs it over your copy. Your ROM,
  settings, saves and artwork stay put. Nothing is sent unless you choose it.
- **The watch music in the launcher**, recorded once from your own game (nothing is shipped). A *Music*
  switch (or the M key) turns it off. While the game runs, the launcher closes its audio device completely.
- **Public rooms:** a host can list a room under *Find a Game*, with a name and an optional password (only a
  hash of it is kept, by the launcher and the server).
- **A crash log**, on unless you turn it off. It records what the game was doing when it stopped, with personal
  details removed, and is shown to you. *Send report* opens a GitHub issue that you read and submit yourself.
- **Edgegap** as a second home for a match server, beside Fly.io and any computer of your own.

## Install

| System | Download | Needs |
|---|---|---|
| **Windows** | `GoldenEye-007-Netplay-Setup.exe` | Windows 10 or 11, 64-bit |
| **macOS** | `GoldenEye-007-Netplay-macOS.tar.gz` | An Apple silicon Mac, macOS 13 or newer |
| **Linux** | `GoldenEye-007-Netplay-linux-x86_64.tar.gz` | 64-bit x86 Linux (checked under WSL so far) |

All three are on the [Releases page](https://github.com/Joshspeakman/goldeneye-uplink/releases/latest), each
with its SHA-256. The downloads aren't signed with a paid certificate:

- **Windows:** SmartScreen asks first. Choose **More info**, then **Run anyway**.
- **macOS:** the first time, right-click **GoldenEye Launcher** and choose **Open**, or run
  `xattr -dr com.apple.quarantine <folder>`.

Then open **GoldenEye Launcher**. Graphics need OpenGL 3.0 or newer. Play works with keyboard and mouse, or an
Xbox, PlayStation, Switch or other SDL-supported controller.

## Playing together

1. **Someone runs a match server**, or you use a friend's. Uplink has no server built in. Running one takes
   a few minutes on Fly.io, Edgegap or any computer with Python 3: see
   [`tools_pc/netplay/SERVER.md`](tools_pc/netplay/SERVER.md). On a local network you don't need one,
   because the host's launcher is the server.
2. **The host** picks Host a Game, types the server under **Match Server** (it's saved), and presses
   **Open Room**. **Copy** puts the invite on the clipboard.
3. **Everyone else** picks Join a Game, pastes the invite, and presses **Join**.
4. In the room the host sets the game (deathmatch or co-op mission) and presses **Start**.

**Every player needs the same release and the US ROM.** The room checks both and turns away a copy that differs.
Play is never peer to peer: online, every game talks to the match server. [Network play](docs/netplay.md) has
the whole story, including what's shared in a match and what stays your own.

## Controls

| Action | Keyboard and mouse | Controller |
|---|---|---|
| Move / strafe | `W` `A` `S` `D` | Left stick |
| Move / turn | Arrow keys | — |
| Aim / look | Mouse | Right stick |
| Fire | Left mouse button | Right trigger |
| Aim mode | Right mouse button / `Left Shift` | Left trigger / LB |
| Use / back | `E` | A |
| Next weapon | `Q` / mouse wheel | Y |
| Reload | `R` | X |
| Crouch (toggles) | `Left Ctrl` | Either stick press |
| Cycle gadgets | Watch inventory | B |
| Pause / the watch | `Enter` / `Tab` | Start |
| Options menu | `F10` or `Esc` | Back / View |

Rebind them under **Controls › Keys and Buttons** in the launcher (next release), or in the game's F10 menu.
The **Original** control scheme turns your controller into an N64 controller. Network matches always use
the Modern scheme.

## FAQ

**Is this an emulator?**
No. The game's own code, reconstructed by the decompilation project, is compiled natively for each system.

**Do I need the game?**
Yes: a US (NTSC-U) ROM dumped from a cartridge you own. Online rooms require that exact version, so PAL and
Japanese ROMs aren't supported.

**Can a Mac play with a Windows PC?**
Yes, when both run the same release. Linux joins the same rooms.

**Is there a public server?**
No. Someone in your group runs one (see [`SERVER.md`](tools_pc/netplay/SERVER.md)), or you play on a local
network, where the host's launcher is the server.

**Does split screen still work?**
Yes: up to four players on one machine for deathmatch, and two for co-op missions.

**What does Uplink send over the internet?**
In a network match, your controls go to the match server you chose, and the room's details go to the same
server. *Updates* contacts GitHub only when you choose it. The launcher downloads the game's key art and logo
once, from the LaunchBox Games Database's image host, if they're missing. A crash report is sent only if you
press *Send report* and submit the issue yourself. The game's own *Check for updates* option (F10, off by
default) still asks about the original port's releases; use the launcher's *Updates* for Uplink.

**Was AI used to build it?**
Yes. Uplink, like the port it's built on, is developed with AI coding tools. Changes are checked by playing
real matches between machines and comparing the games' state.

**Something went wrong.**
[Open an issue](https://github.com/Joshspeakman/goldeneye-uplink/issues/new) with what you were doing, your
system, and the crash log or `data/ge007.log`. Never attach the ROM.

## Building from source

You need CMake 3.16+, a C/C++ toolchain, SDL2, zlib, OpenGL and Python 3, plus a one-time asset extraction
from your ROM. On Windows build in the MSYS2 MINGW64 shell; on macOS use Homebrew's GNU `gcc`.

```sh
git clone https://github.com/Joshspeakman/goldeneye-uplink.git
cd goldeneye-uplink
# extract assets from your ROM first (see docs/building.md), then:
./build-pc.sh ntsc-final
```

- **The launcher** is Python with PySide6: `python tools_pc/launcher/ge007_launcher.py` runs it from source.
  `tools_pc/launcher/build_launcher.py` freezes it.
- **The packages:** `tools_pc/installer/` builds the Windows Setup, and the macOS and Linux folders.
- **The match server** is one file of standard-library Python: `tools_pc/netplay/ge7server.py`.
- **Network tests:** `tools_pc/netplay/nettest.py` runs a server and two to four copies of the game on one
  machine and compares their state traces. `crosstest.py` does the same across machines.

[`docs/building.md`](docs/building.md) has the full walkthrough for Windows, Linux and macOS.

## Documentation

| Doc | What's in it |
|---|---|
| [Network play](docs/netplay.md) | Hosting, joining, co-op missions, what's shared, how matches stay in step. |
| [Running a match server](tools_pc/netplay/SERVER.md) | Fly.io, Edgegap, or any computer. |
| [User guide](docs/user-guide.md) | The game's settings, controls, files, saves and troubleshooting. |
| [Building](docs/building.md) | Building and asset extraction on each system. |
| [Internals](docs/internals.md) and [Porting notes](docs/porting-notes.md) | How the port layer works, and the N64-to-PC bug classes behind its fixes. |

## Built on

Uplink began as a fork of the **[GoldenEye 007 PC port](https://github.com/jkdansereau/goldeneye-pc-port)**
(v0.6.0) by jkdansereau and contributors, and is developed separately from it. The port did the work that
made a native GoldenEye possible: the software RSP renderer, widescreen, frame rates above 60, the aim
system, controls and split screen. Its engineering record is [`docs/porting-notes.md`](docs/porting-notes.md).
The original port carries on with its own releases.

The co-op campaign grew from **basinwebb-ctrl**'s co-op prototype (the original port's issue #169).

Uplink, the port and the game code stand on:

- The [GoldenEye 007 decompilation](https://github.com/n64decomp/007): years of work by Larry Ficken
  ("kholdfuzion") and contributors, starting from zoinkity's GoldenEye documentation.
- The [Perfect Dark PC port](https://github.com/fgsfdsfgs/perfect_dark) (Ryan Dwyer and contributors), the
  reference architecture and the source of the `fast3d` software RSP, with the
  [Perfect Dark decompilation](https://github.com/n64decomp/perfect_dark) behind it.
- `port/fast3d/`, from the [Ship of Harkinian](https://github.com/HarbourMasters) / libultraship fast3d
  (© Emill, MaikelChan; MIT, see `port/fast3d/LICENSE.txt`), which descends from
  [sm64-port](https://github.com/sm64-port/sm64-port)'s fast3d and audio mixer.
- **Carnivorous**'s *Mouse Injector* for 1964, the model for the GEPD-style aim mode (an independent
  reimplementation), and **Rice** and **schibo** of the 1964 team.
- [glad](https://github.com/Dav1dde/glad), [`ido-static-recomp`](https://github.com/decompals/ido-static-recomp),
  [`qemu-irix`](https://github.com/n64decomp/qemu-irix), `rabbitizer`, [SDL2](https://libsdl.org),
  [zlib](https://zlib.net), and [PySide6](https://doc.qt.io/qtforpython-6/) for the launcher.
- The original port's contributors: dolent, italoarruda, danturn, Julio C. Rocha, f1zz1ec0ke, JosephAHK and
  MST246, and everyone who filed issues.

## Legal

A non-commercial fan project, **not affiliated with, endorsed by, or sponsored by** Nintendo, Rare,
Microsoft, MGM, Danjaq, EON Productions, or any rights holder in GoldenEye or James Bond. "GoldenEye 007",
"007", "James Bond" and related marks belong to their owners and are used only to say which game this runs.

- **The downloads** contain the engine, the launcher (with its Python and Qt for Python runtime), the match
  server, runtime libraries (SDL2, zlib, the MinGW and GCC runtimes; their licenses travel in the download) and
  the one-time asset tool. They contain **no ROM and no game assets**.
- **On your computer**, textures, audio, models, levels and text are extracted from a ROM you already own, the
  first time the game starts. The launcher's music is recorded from that same game on your machine.
- **Your part:** only use a ROM you dumped from a cartridge you own. Never ask for, link to or share ROMs or
  extracted game files in issues or pull requests.

If you are a rights holder with a concern, open an issue and it will be addressed.

## License

The original work here (the port layer `port/`, the PC build system, `tools_pc/` including the launcher, match
server and installers, and the documentation) is released under the MIT License; see [`LICENSE`](LICENSE).
Everything inherited from the decompilation is covered by [`NOTICE`](NOTICE), not by that license.
