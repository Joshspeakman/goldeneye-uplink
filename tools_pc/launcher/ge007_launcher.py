"""GoldenEye 007: the launcher (PySide6; Windows, macOS, Linux).

One window in front of the game. Pick how to play on one of three cards, Single Player, Host a Game, Join a
Game; the MI6 file on the right holds that card's choices (and, for network play, the match server); the
tiles below open the game's own settings (written into data/ge007.ini, the file the game reads and its F10
menu writes). Network play, each player on their own machine with the whole screen:

* Host a Game, Online: a room on a match server the player names (their own, or a friend's; each one typed is
  saved); its room code is the invite, with the server's name after an @.
* Host a Game, Local Network: this launcher runs the match server itself; friends join by this machine's address.
* Join a Game: a room code (``K7Q-M4X``, or ``K7Q-M4X @ myserver.fly.dev``), or a host's address.

Play is never peer to peer: online every game talks to the match server, on a local network to the host's
launcher. When the host starts, every launcher starts its game with the match's settings (port/src/netplay.c).

It sits next to the game: <folder>/ge007.x86_64.exe (Windows), ge007.aarch64 (macOS, with "GoldenEye
Launcher.app" in the same folder), ge007.x86_64 (Linux), and <folder>/data.

Artwork: the backdrop, the cards' pictures and the file's photo come from the game's key art and logo in
<folder>/art (hero.jpg, logo.png). When they are missing the launcher downloads them once from the LaunchBox
Games Database's image host; until then, or without a connection, it draws every picture itself (ge7look.py).
No artwork is kept in this repository or frozen into the launcher.

For tests (every installed-launcher check drives these):
  GE007_DIR                    the game folder to use
  GE007_LAUNCHER_AUTO          host:lan | host:online | join:<code, code @ server, or address>
  GE007_LAUNCHER_AUTOSTART     <players>: the host starts as soon as that many are in the room
  GE007_LAUNCHER_GAMEENV       K=V;K=V, extra environment for the game
  GE007_LAUNCHER_SHOT          <png>: render one screen to a file and quit (with GE007_LAUNCHER_VIEW =
                               main | host | join | section:<name> | lobby | lobby-guest | lobby-lan |
                               lobby-coop | lobby-server | lobby-lan-guest | connecting | host-server | join-error | keys), at GE007_LAUNCHER_TIME
                               seconds into the animation (default 1.1)
  GE007_LAUNCHER_NO_ART_FETCH  never download the artwork
  GE007_LAUNCHER_SCALE         draw the window at this size (0.5-1; normally it fits itself to small screens)
  GE007_LAUNCHER_SERVER        the match server for this run (as typed in the Server field)
  GE007_UPDATE_FEED            read the latest release from this address instead of GitHub's (ge7update.py)
  GE007_LAUNCHER_NO_MUSIC      never record or play the music
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QImage, QRegion, QTransform, QDesktopServices, QFont, QGuiApplication, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QLineEdit, QMenuBar, QMessageBox, QWidget

HERE = Path(__file__).resolve().parent
for extra in (HERE, HERE.parent / "netplay"):
    if (extra / "ge7server.py").exists() and str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import ge7server  # noqa: E402
import ge7look as look  # noqa: E402
import ge7net as net  # noqa: E402
from ge7data import (AIMS, ASPECTS, CHARACTERS, DIFFICULTIES, HANDICAPS, LENGTHS, MISSION_PLACE, MISSIONS,  # noqa: E402
                     SCENARIOS, STAGES, US_ROM_SHA1, WEAPONS, Ini, Row, Section, TextRow, build_identity, nearest,
                     sha16)
from ge7pad import Pad  # noqa: E402
import ge7photos  # noqa: E402
import ge7crash as crash  # noqa: E402  (the crash log)
import ge7binds as binds  # noqa: E402  (Keys and Buttons)
import ge7music as music  # noqa: E402  (the watch music, recorded from the player's own game)
import ge7update as upd  # noqa: E402  (Updates)

IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"
GAME_EXE = "ge007.x86_64.exe" if IS_WIN else ("ge007.aarch64" if IS_MAC else "ge007.x86_64")
ART_SOURCE = "https://images.launchbox-app.com/"
ART_FILES = {"hero.jpg": "7014bc12-d7bb-4d65-827f-df4dd0de5618.jpg",
             "logo.png": "f085e96a-f102-4ae1-aa32-90e34cf5c210.png"}
ART_FACE = (0.365, 0.083, 0.656, 0.602)       # the square of the hero image used for the window icon (build_launcher.py too)
LAN_PORT = 2360
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
MAX_SAVED_SERVERS = 8

# the key art's parts each card and photo shows: centre (fractions), width (fraction of the art)
CARD_ART = {"solo": ((0.505, 0.30), 0.30), "host": ((0.13, 0.58), 0.27), "join": ((0.76, 0.56), 0.24)}
PHOTO_ART = {"solo": ((0.50, 0.27), 0.22), "host": ((0.21, 0.24), 0.17), "join": ((0.34, 0.705), 0.17)}
MODES = [("solo", "SINGLE PLAYER", "Missions · split screen"),
         ("host", "HOST A GAME", "Open a room"),
         ("join", "JOIN A GAME", "Code or address")]
TAGLINES = {"solo": "Twenty missions from Arkhangelsk to Cuba, and four-way split screen on one machine.",
            "host": "Open a room and hand out its code. Each player on their own machine, with the whole screen.",
            "join": "Type the room code your host gave you, or their address on your network, and step in."}

W, H = 1120, 760


class Item:
    """Something on screen that can take focus or a click."""
    __slots__ = ("id", "rect", "kind", "row")

    def __init__(self, id, rect, kind, row=None):
        self.id, self.rect, self.kind, self.row = id, rect, kind, row     # kind: value | text | nav


def list_rooms(server, build, rom):
    """A match server's public rooms of this build and ROM (ge7server's {"t": "list"}), or None if it sent no list."""
    try:
        with socket.create_connection(server, timeout=5) as conn:
            conn.settimeout(5)
            conn.sendall(ge7server.LOBBY_HELLO + (json.dumps({"t": "list", "build": build, "rom": rom}) + "\n").encode())
            line = conn.makefile("rb").readline()
        msg = json.loads(line) if line else {}
        return msg.get("rooms") if msg.get("t") == "rooms" and isinstance(msg.get("rooms"), list) else None
    except (OSError, ValueError):
        return None


class LaunchView(QWidget):
    def __init__(self, root: Path, fixed_time: float | None = None):
        super().__init__()
        self.root = root
        self.exe = root / GAME_EXE
        self.data = root / "data"
        self.ini = Ini(self.data / "ge007.ini")
        self.prefs_path = self.data / "launcher.json"
        self.prefs = self._read_prefs()
        self.fixed_time = fixed_time
        self.t0 = time.monotonic()
        self.frame_t = None
        self.process = None
        self.log_handle = None
        self.started = 0.0
        self.focus, self.hover, self.pressed = None, None, None
        self.editing = None
        self.caret_on = True
        self.sheet = -1                      # the settings section open over the window, or -1
        self.guide = False                   # Keys and Buttons open over the window
        self.capture = None                  # Keys and Buttons waiting for a key or button: ("k"|"p", row, slot)
        self.capture_armed = False           # (controller) every button was let go since the wait began
        self.binds_note = ""                 # Keys and Buttons' line under the table
        self.swallow_release = False
        self.update_state, self.update_info, self.update_note = "idle", None, ""   # Updates (ge7update.py)
        self.update_done = 0.0
        self.view = "main"                   # main | connecting | lobby
        self.link = None
        self.probe = None
        self.stop_server = None
        self.server_addr = net.DEFAULT_SERVER
        self.lobby = None
        self.lobby_note = ""
        self.match = None
        self.lan_text = ""                   # this machine's addresses, when it hosts on the local network
        self.lan_room = False                # a local-network room: hosted here, or joined by the host's address
        self.copied_at = -10.0
        self._lobby_rows = None
        # what the file says under a field: (row key, sentence, colour)
        self.notes: dict[str, tuple[str, QColor]] = {}
        self.art_dir = root / "art"
        self.hero = self.logo = None
        self.art_state = "idle"
        self.load_art()
        if not (self.hero and self.logo) and not os.environ.get("GE007_LAUNCHER_NO_ART_FETCH"):
            self.fetch_art()
        self.photos = {}                     # the game's character photos, decoded from the player's game file
        self.photo_state = "idle"
        self.load_photos(wait=fixed_time is not None)

        p = self.prefs
        self.mode = p.get("mode", "solo") if p.get("mode") in ("solo", "host", "join") else "solo"
        self.where_row = Row("where", "Room", [("online", "Online", "Friends join with the room code, from anywhere"),
                                               ("lan", "Local Network", "Friends on your network join by this machine's address")],
                             1 if p.get("where") == "lan" else 0)
        self.join_row = TextRow("join", "Room Code or Address", p.get("join", ""), "", 64, "K7Q-M4X")
        default_name = os.environ.get("USERNAME") or "Player"
        self.name_row = TextRow("name", "Your Name", (p.get("name") or default_name)[:16], "Shown to the other players", 16, "Player")
        try:      # a development or test build's own server (never in the repository or a public download)
            net.set_default(os.environ.get("GE007_DEFAULT_SERVER") or (self.data / "default-server.txt").read_text(encoding="utf-8"))
        except OSError:
            pass
        self.server_addr = net.DEFAULT_SERVER
        self.servers = [s for s in p.get("servers", []) if isinstance(s, str)][:MAX_SAVED_SERVERS]   # the player's saved servers
        relay = os.environ.get("GE007_LAUNCHER_SERVER", p.get("relay", ""))
        try:
            addr = net.parse_server(relay) if relay else None
        except ValueError:
            addr = None
        if addr is not None and not net.is_default(addr):
            self.remember_server(addr, save=False)
        self.server_row = TextRow("server", "Match Server", "" if addr is None or net.is_default(addr) else net.show_server(addr), "",
                                  120, net.show_server(net.DEFAULT_SERVER) if net.DEFAULT_SERVER else "myserver.example.org")
        # the room list (the Online tile): a host's room Private or Public, its name and password (kept as its hash only:
        # 16 hex digits of SHA-256 of "room:" and the password); Find a Game lists the match server's public rooms
        self.listing_row = Row("listing", "Listing", [("private", "Private", "Only friends you give the code to can join"),
                                                       ("public", "Public", "Listed under Find a Game on your match server")],
                               1 if p.get("listing") == "public" else 0)
        self.room_name = str(p.get("roomName") or "")[:32]
        self.room_pass = str(p.get("roomPass") or "") if len(str(p.get("roomPass") or "")) == 16 else ""
        self.join_pass = None                # (the Join row's text, the password's hash) picked under Find a Game; not kept
        self.rname_row = Row("rname", "Room Name", [("", "", "")], activate=self.ask_room_name)
        self.rpass_row = Row("rpass", "Password", [("", "", "")], activate=self.ask_room_pass)
        self.find_row = Row("find", "Find a Game", [("", "Look", "Public rooms on your match server: pick one to join")], activate=self.find_game)
        self.refresh_room_rows()
        self.update_row = Row("update", "Updates", [("", "", "")], activate=self.update_launcher)
        self.refresh_update_row()
        self._build_settings()

        self.dpr = 2.0
        self.backdrop = look.Backdrop(W, H)
        self.dossier = look.Dossier()
        self.title_big = look.Title(self.logo, 470, self.dpr)
        self.title_small = look.Title(self.logo, 300, self.dpr)
        self.barrel_img = look.rifling(300, 2.0)
        self.refresh_ready()

        self.setWindowTitle("GoldenEye 007")
        self.scale = fit_scale(self.screen() or QGuiApplication.primaryScreen())
        self.setFixedSize(round(W * self.scale), round(H * self.scale))
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setWindowIcon(self._icon())
        self.watch = QTimer(self, interval=500)
        self.watch.timeout.connect(self.check_game)
        self.frame = QTimer(self, interval=33)
        self.frame.setTimerType(Qt.TimerType.PreciseTimer)
        self.frame.timeout.connect(self._tick)
        self.pad = Pad(root)
        self.focus = ("card", self.mode)
        # the watch music (ge7music.py): played through the game's SDL; recorded once from the player's own game
        no_music = bool(os.environ.get("GE007_LAUNCHER_NO_MUSIC")) or fixed_time is not None
        self.music = music.Music(None if no_music else self.pad.sdl, self.data / music.FILE)
        self.recorder = music.Recorder(root, self.exe)
        self.music_on = bool(self.prefs.get("music", True))
        self.music_ready = self.music.available()
        if not no_music:
            self.music_state_changed()

    # ------------------------------------------------------------ the clock
    def now(self) -> float:
        return self.fixed_time if self.fixed_time is not None else time.monotonic() - self.t0

    def showEvent(self, e):
        self.dpr = self.devicePixelRatioF()
        if not self.frame.isActive() and self.fixed_time is None:
            self.frame.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.frame.stop()
        super().hideEvent(e)

    def changeEvent(self, e):
        if e.type() == e.Type.ActivationChange:
            self.frame.setInterval(33 if self.isActiveWindow() else 100)   # 30 fps in front (every motion here is slow), 10 behind
        super().changeEvent(e)

    def _tick(self):
        if self.photo_state == "ready":
            self.photo_state = "done"
            self.load_photos()
        if self.art_state == "ready":             # the download thread finished: show what it brought
            self.art_state = "done"
            self.load_art()
            self.title_big.set_logo(self.logo)
            self.title_small.set_logo(self.logo)
            self.setWindowIcon(self._icon())
        # the controller acts only on the window in front (polled always, so state stays current)
        if self.capture is not None and self.capture[0] == "p":
            self.capture_pad()
        else:
            for word in self.pad.poll(self.isActiveWindow() and self.isVisible()):
                self.pad_word(word)
        self.music.feed()
        if self.recorder.state in ("done", "failed"):        # the music was recorded (or couldn't be): play it
            self.recorder.state = "finished" if self.recorder.state == "done" else "gave up"
            self.music_ready = self.music.available()
            self.music_state_changed()
        if self.update_state in ("found", "none", "failed", "downloaded"):
            self.update_arrived()
        elif self.update_state == "downloading":
            self.refresh_update_row()
        self.caret_on = int(self.now() * 1.9) % 2 == 0
        region = self.dirty()
        if self.scale != 1.0 and not region.isEmpty():
            region = QTransform.fromScale(self.scale, self.scale).map(region)
        self.update(region)

    def dirty(self) -> QRegion:
        """What has to be drawn again for the next frame: everything when the still picture changed (the drift
        moved a pixel, something was chosen), else only the parts that move."""
        t = self.frame_t = self.now()
        dim = 0.75 if self.view == "lobby" else 1.0
        dpr = (self.devicePixelRatioF() or 1.0) * self.scale
        full = QRegion(0, 0, W, H)
        if self.view == "connecting":
            return full
        if (self.signature(), dpr) != getattr(self, "_still_sig", None) or \
                self.backdrop.key(self.hero, t, dim, dpr) != getattr(self, "_base_key", None):
            return full
        if self.sheet >= 0 or self.guide:
            return QRegion()                      # a sheet over the window holds still
        region = QRegion()
        last = getattr(self, "_last_sparks", [])
        now = [r for r, _, _ in self.backdrop.spark_places(t, dim)]
        for r in last + now:
            region += QRegion(r.adjusted(-2, -2, 2, 2).toAlignedRect())
        self._last_sparks = now
        if self.view == "main":
            tb = self.title_big
            if tb.sheen_on(t):
                x, y = self.title_pos()
                region += QRegion(QRectF(x - 2, y - 2, tb.width + 4, tb.height + 4).toAlignedRect())
            if look.barrel_dots_on(t):
                region += QRegion(QRectF(40, 120, 620, 80).toAlignedRect())
            for i in range(3):
                r = self.card_rect(i)
                region += QRegion(QRectF(r.center().x() - 8, r.bottom() - 24, 16, 16).toAlignedRect())
                if self.hero is None and MODES[i][0] == self.mode:
                    region += QRegion(QRectF(r.left(), r.top() - 6, r.width(), 130).toAlignedRect())
            if self.hero is None:
                region += QRegion(QRectF(self.page_rect().right() - 160, self.page_rect().top() - 6, 170, 190).toAlignedRect())
        else:
            tb = self.title_small
            if tb.sheen_on(t):
                region += QRegion(QRectF(46, 28 + (60 - tb.height) / 2, tb.width + 4, tb.height + 4).toAlignedRect())
        region += QRegion(self.PLAY.adjusted(-18, -18, 18, 18).toAlignedRect())
        return region

    # ------------------------------------------------------------ settings (data/ge007.ini)
    def _build_settings(self):
        ini = self.ini
        fs = ini.get_int("Video", "Fullscreen", 0)
        fsmode = ini.get_int("Video", "FullscreenMode", 0)
        self.screen_row = Row("screen", "Screen", [("window", "Window", "A window of the size below"),
                                                   ("borderless", "Full Screen", "Your display's resolution, borderless"),
                                                   ("exclusive", "Exclusive Full Screen", "Takes over the display")],
                              0 if not fs else (2 if fsmode else 1))
        w, h = ini.get_int("Window", "Width", 1280), ini.get_int("Window", "Height", 720)
        sizes = [(1280, 720), (1600, 900), (1920, 1080), (2560, 1440), (1280, 960), (1632, 1224)]
        if (w, h) not in sizes:
            sizes.append((w, h))
        self.size_row = Row("size", "Window Size", [(s, f"{s[0]} × {s[1]}", "Windowed play") for s in sizes], sizes.index((w, h)))
        self.vsync_row = Row("vsync", "VSync", [(1, "On", "Paced to the display: no tearing"), (0, "Off", "Lowest latency; may tear")],
                             0 if ini.get_int("Video", "VSync", 1) else 1)
        caps = [(-1, "Auto", "Matches your display"), (30, "30 FPS", ""), (60, "60 FPS", "The original's rate"),
                (90, "90 FPS", "Smoothed between game frames"), (120, "120 FPS", "Smoothed between game frames"),
                (144, "144 FPS", "Smoothed between game frames"), (165, "165 FPS", "Smoothed between game frames"),
                (240, "240 FPS", "Smoothed between game frames")]
        cap = ini.get_int("Video", "FpsCap", -1)
        self.cap_row = Row("cap", "Frame Rate", caps, next((i for i, c in enumerate(caps) if c[0] == cap), 0))
        aa = [(1, "Off", ""), (2, "2×", ""), (4, "4×", ""), (8, "8×", ""), (16, "16×", "")]
        self.aa_row = Row("aa", "Anti-Aliasing", [(v, lab, "Smooths edges") for v, lab, _ in aa], nearest(aa, ini.get_int("Video", "MSAA", 2)))
        fov = [(v, f"{v}%", "100% is the original view") for v in range(80, 135, 5)]
        self.fov_row = Row("fov", "Field of View", fov, nearest(fov, ini.get_int("Video", "FovScale", 100)))
        hud = [(v, f"{v}%", "Size of the on-screen displays") for v in (75, 85, 100, 115, 130, 150)]
        self.hud_row = Row("hud", "HUD Size", hud, nearest(hud, ini.get_int("Game", "HudScale", 100)))
        display = Section("Display", [self.screen_row, self.size_row, self.vsync_row, self.cap_row, self.aa_row,
                                      self.fov_row, self.hud_row],
                          headline=lambda: self.screen_row.label if self.screen_row.value != "window" else self.size_row.label,
                          summary=lambda: f"{self.cap_row.label} · AA {self.aa_row.label} · FOV {self.fov_row.label}")
        onoff = lambda on: 0 if on else 1   # noqa: E731
        self.invpad_row = Row("invpad", "Invert Look", [(1, "On", "Controller: push up to look down"), (0, "Off", "Controller: push up to look up")],
                              onoff(ini.get_int("Input", "PadLookInvertY", 0)))
        self.invmouse_row = Row("invmouse", "Invert Mouse", [(1, "On", "Mouse: push forward to look down"), (0, "Off", "Mouse: push forward to look up")],
                                onoff(ini.get_int("Input", "MouseInvertY", 0)))
        sens = [(v, f"{v}%", "Mouse look speed") for v in range(40, 310, 10)]
        self.msens_row = Row("msens", "Mouse Speed", sens, nearest(sens, ini.get_int("Input", "MouseSensitivity", 100)))
        psens = [(v, f"{v}%", "Controller look speed") for v in range(50, 210, 10)]
        self.psens_row = Row("psens", "Stick Speed", psens, nearest(psens, ini.get_int("Input", "PadLookSensX", 100)))
        self.crouch_row = Row("crouch", "Crouch", [(1, "Toggle", "Press to crouch, press again to stand"), (0, "Hold", "Crouch while held")],
                              0 if ini.get_int("Input", "CrouchMode", 1) else 1)
        self.scheme_row = Row("scheme", "Controls", [(0, "Modern", "Two sticks, or keyboard and mouse"),
                                                     (1, "Original", "The N64's own control styles (network games use Modern)")],
                              1 if ini.get_int("Input", "ControlScheme", 0) else 0)
        self.binds = binds.Bindings(ini)
        guide = Row("guide_keys", "Keys and Buttons", [("", "Change", "Rebind any action: keys, mouse buttons, controller buttons")],
                    activate=self.open_guide)
        controls = Section("Controls", [self.invpad_row, self.invmouse_row, self.msens_row, self.psens_row, self.crouch_row,
                                        self.scheme_row, guide],
                           headline=lambda: self.scheme_row.label,
                           summary=lambda: f"Invert {self.invpad_row.label} · Mouse {self.msens_row.label} · Stick {self.psens_row.label}")
        vol = [(v, f"{v}%", "Overall volume") for v in range(0, 110, 10)]
        self.vol_row = Row("vol", "Volume", vol, nearest(vol, ini.get_int("Audio", "MasterVolume", 100)))
        self.intro_row = Row("intro", "Intro", [(0, "Play", "The opening logos and the gun barrel"), (1, "Skip", "Straight to the menu")],
                             1 if ini.get_int("Game", "SkipIntro", 0) else 0)
        self.fps_row = Row("fpsc", "FPS Counter", [(0, "Off", ""), (1, "On", "Shown in a corner")], 1 if ini.get_int("Video", "DisplayFPS", 0) else 0)
        game = Section("Game", [self.vol_row, self.intro_row, self.fps_row],
                       headline=lambda: f"Volume {self.vol_row.label}",
                       summary=lambda: f"Intro: {self.intro_row.label.lower()} · FPS counter {self.fps_row.label.lower()}")
        files = Section("Files", [Row("folder", "Game Folder", [("", "Open", "The game, its settings and saves")], activate=self.open_files),
                                  Row("log", "Last Log", [("", "Open", "What the game wrote the last time it ran")], activate=self.open_log),
                                  Row("guide", "Your Own Server", [("", "Open the guide", "Run a match server of your own (tools/netplay/SERVER.md)")],
                                      activate=self.open_server_guide),
                                  # the crash log (ge7crash.py): on unless turned off; choosing it shows its wording in full
                                  Row("crashlog", "Crash Log", [(1, crash.TOGGLE, crash.NOTE), (0, "Off", "No log is kept or shown")],
                                      0 if self.prefs.get("crashLog", True) else 1, activate=self.ask_crash_log),
                                  self.update_row],
                        headline=lambda: "Update Ready" if self.update_state == "available" else "Folder · Log",
                        summary=lambda: ("A new version: open Files" if self.update_state == "available"
                                         else "Folder, last log, updates"))
        online = Section("Online", [self.listing_row, self.rname_row, self.rpass_row, self.find_row],
                         headline=lambda: self.listing_row.label + (" · Password" if self.room_pass else ""),
                         summary=lambda: (self.room_name or "Your room") + " · Find a Game")
        self.sections = [display, controls, game, online, files]
        self._as_read = {id(r): r.index for sec in self.sections for r in sec.rows}

    def write_settings(self):
        """Write the rows the player changed into the ini; everything else in it is left as it is."""
        if not self.exe.exists():
            return
        ini = self.ini
        ini.reload()
        changed = lambda row: self._as_read.get(id(row)) != row.index   # noqa: E731
        if changed(self.screen_row):
            ini.set("Video", "Fullscreen", 0 if self.screen_row.value == "window" else 1)
            ini.set("Video", "FullscreenMode", 1 if self.screen_row.value == "exclusive" else 0)
        if changed(self.size_row) and self.screen_row.value == "window":
            ini.set("Window", "Width", self.size_row.value[0])
            ini.set("Window", "Height", self.size_row.value[1])
            ini.set("Window", "Maximized", 0)
        for row, section, key in ((self.vsync_row, "Video", "VSync"), (self.cap_row, "Video", "FpsCap"),
                                  (self.aa_row, "Video", "MSAA"), (self.fov_row, "Video", "FovScale"),
                                  (self.hud_row, "Game", "HudScale"), (self.invpad_row, "Input", "PadLookInvertY"),
                                  (self.invmouse_row, "Input", "MouseInvertY"), (self.msens_row, "Input", "MouseSensitivity"),
                                  (self.psens_row, "Input", "PadLookSensX"), (self.psens_row, "Input", "PadLookSensY"),
                                  (self.crouch_row, "Input", "CrouchMode"), (self.scheme_row, "Input", "ControlScheme"),
                                  (self.vol_row, "Audio", "MasterVolume"), (self.intro_row, "Game", "SkipIntro"),
                                  (self.fps_row, "Video", "DisplayFPS")):
            if changed(row):
                ini.set(section, key, row.value)
        self.binds.write(ini)
        ini.save()
        self._as_read = {id(r): r.index for sec in self.sections for r in sec.rows}

    # ------------------------------------------------------------ preferences (data/launcher.json)
    def _read_prefs(self):
        try:
            got = json.loads(self.prefs_path.read_text(encoding="utf-8"))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def my_server(self):
        try:
            return net.parse_server(self.server_row.text)
        except ValueError:
            return None

    # the player's saved match servers: each one typed is added; Left/Right or the arrows pick among them
    def server_choices(self):
        return ([""] if net.DEFAULT_SERVER else []) + self.servers

    def remember_server(self, addr, save=True):
        if addr is None or net.is_default(addr):
            return
        shown = net.show_server(addr)
        self.servers = [shown] + [s for s in self.servers if s.lower() != shown.lower()]
        del self.servers[MAX_SAVED_SERVERS:]
        if save:
            self._save_prefs()

    def step_server(self, d):
        choices = self.server_choices()
        if len(choices) < 2:
            return
        cur = self.server_row.text.strip().lower()
        k = next((i for i, c in enumerate(choices) if c.lower() == cur), -1)
        self.server_row.text = choices[(k + d) % len(choices)]
        self.notes.pop("server", None)
        self._save_prefs()

    def _save_prefs(self):
        if self.fixed_time is not None or not self.exe.exists():   # a render, or no game folder: write nothing
            return
        server = self.my_server()
        self.prefs.update(mode=self.mode, where=self.where_row.value, join=self.join_row.text.strip(),
                          name=self.name_row.text.strip(), listing=self.listing_row.value, roomName=self.room_name, roomPass=self.room_pass)
        if not os.environ.get("GE007_LAUNCHER_SERVER"):
            self.prefs["relay"] = net.save_server(server) if server is not None and not net.is_default(server) else ""
            self.prefs["servers"] = list(self.servers)
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            tmp = self.prefs_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.prefs, indent=2), encoding="utf-8")
            os.replace(tmp, self.prefs_path)
        except OSError:
            pass

    # ------------------------------------------------------------ artwork (<folder>/art)
    def load_art(self):
        def pixmap(name):
            path = self.art_dir / name
            if path.exists():
                pix = QPixmap(str(path))
                if pix.width() > 16:
                    return pix
            return None
        self.hero, self.logo = pixmap("hero.jpg"), pixmap("logo.png")

    def fetch_art(self):
        """Download the missing artwork once, on a background thread; failures leave the drawn pictures."""
        self.art_state = "fetching"
        folder = self.art_dir

        def work():
            try:
                folder.mkdir(exist_ok=True)
                for name, remote in ART_FILES.items():
                    target = folder / name
                    if target.exists():
                        continue
                    req = urllib.request.Request(ART_SOURCE + remote, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=20) as r:
                        data = r.read(8 << 20)
                    if len(data) > 1024:
                        tmp = target.with_suffix(".part")
                        tmp.write_bytes(data)
                        os.replace(tmp, target)
            except Exception:
                pass
            self.art_state = "ready"

        threading.Thread(target=work, name="artwork", daemon=True).start()

    def load_photos(self, wait=False):
        """The photos the game's own character select shows (ge7photos.py): decoded once from the player's game
        file into art/agents, on a background thread; the seats draw a silhouette until they are there."""
        folder = self.art_dir / "agents"
        found = {}
        for n in range(ge7photos.PHOTOS):
            path = folder / f"photo-{n:02d}.png"
            if path.exists():
                pix = QPixmap(str(path))
                if not pix.isNull():
                    found[n] = pix
        self.photos = found
        if len(found) == ge7photos.PHOTOS or self.photo_state not in ("idle", "done"):
            return
        roms = sorted(self.data.glob("*.z64"))
        if not roms or self.photo_state == "done" and not wait:
            return

        def work():
            try:
                ge7photos.extract(roms[0], folder)
            except Exception:
                pass
            self.photo_state = "ready"

        self.photo_state = "decoding"
        if wait:
            work()
            self.photo_state = "done"
            self.load_photos()
        else:
            threading.Thread(target=work, name="photos", daemon=True).start()

    def _icon(self):
        if self.hero:
            w, h = self.hero.width(), self.hero.height()
            face = self.hero.copy(round(ART_FACE[0] * w), round(ART_FACE[1] * h),
                                  round((ART_FACE[2] - ART_FACE[0]) * w), round((ART_FACE[3] - ART_FACE[1]) * h))
            return QIcon(face.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                     Qt.TransformationMode.SmoothTransformation))
        pix = QPixmap(256, 256)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(look.INK)
        p.setPen(QPen(look.GOLD, 10))
        p.drawEllipse(QRectF(12, 12, 232, 232))
        p.drawImage(QRectF(24, 24, 208, 208), self.barrel_img if hasattr(self, "barrel_img") else look.rifling(208, 1.0))
        p.end()
        return QIcon(pix)

    def refresh_ready(self):
        self.game_found = self.exe.exists()
        missing = [n for n in ((GAME_EXE, "SDL2.dll") if IS_WIN else (GAME_EXE,)) if not (self.root / n).exists()]
        self.no_rom = not list(self.data.glob("*.z64"))
        if not self.game_found:             # a launcher outside the game's folder: Play becomes Find Game
            self.play_enabled = True
            self.note = "This launcher can't see the game. Press Find Game and choose your GoldenEye 007 folder."
            return
        if self.no_rom and not IS_MAC:
            missing.append("the game file (data/*.z64)")
        self.play_enabled = not missing
        if missing:
            self.note = "Missing " + ", ".join(missing) + ". Put the launcher in the game's folder."
        elif self.no_rom and IS_MAC:
            self.note = "Press Play and choose your GoldenEye 007 (US) game file (.z64): it is copied into this folder once."
        elif self.mode == "solo":
            self.note = "F10 in the game opens every setting. What you change here is saved when you press Play."
        elif self.mode == "host":
            self.note = ("Your launcher is the server: friends on your network join by this machine's address."
                         if self.where_row.value == "lan" else
                         "The room lives on the match server; nobody has to open a port.")
        else:
            self.note = "A code from a host on another server reads K7Q-M4X @ their.server: type it as it was sent."

    # ------------------------------------------------------------ what is on screen
    def dossier_rows(self):
        if self.mode == "solo":
            return [self.screen_row, self.cap_row, self.invpad_row]
        if self.mode == "host":
            return [self.where_row, self.name_row] + ([self.server_row] if self.where_row.value == "online" else [])
        rows = [self.join_row, self.name_row]
        try:
            kind, _, server = net.parse_join(self.join_row.text, self.my_server() or net.DEFAULT_SERVER)
            if kind == "room" and "@" not in self.join_row.text:
                rows.append(self.server_row)
        except ValueError:
            if not net.looks_like_address(self.join_row.text):
                rows.append(self.server_row)
        return rows

    DOSSIER = QRectF(716, 30, 356, 458)

    def page_rect(self):
        r = self.DOSSIER
        return QRectF(r.left() + 10, r.top() + 34, r.width() - 20, r.height() - 44)

    def dossier_row_rect(self, k):
        pg = self.page_rect()
        return QRectF(pg.left() + 38, pg.top() + 178 + k * 76, pg.width() - 50, 62)

    def card_rect(self, i):
        return QRectF(48 + i * 216, 292, 200, 196)

    def tile_rect(self, i):
        n = len(self.sections)
        w = (1072 - 48 - (n - 1) * 12) / n
        return QRectF(48 + i * (w + 12), 532, w, 88)

    QUIT = QRectF(692, 650, 168, 56)
    PLAY = QRectF(876, 650, 196, 56)

    def sheet_rect(self):
        n = len(self.sections[self.sheet].rows)
        h = 132 + n * 62 + 76
        return QRectF((W - 640) / 2, (H - h) / 2, 640, h)

    def sheet_row_rect(self, k):
        s = self.sheet_rect()
        return QRectF(s.left() + 40, s.top() + 104 + k * 62, s.width() - 80, 56)

    def sheet_done_rect(self):
        s = self.sheet_rect()
        return QRectF(s.center().x() - 90, s.bottom() - 66, 180, 46)

    GUIDE = QRectF((W - 920) / 2, 14, 920, 694)
    GUIDE_COLS = (34, 244, 400, 576, 732)        # action, two keyboard and mouse boxes, two controller boxes
    BIND_W, BIND_ROW, BIND_TOP = 148, 28, 108

    def guide_done_rect(self):
        return QRectF(W / 2 + 10, self.GUIDE.bottom() - 58, 180, 42)

    def guide_defaults_rect(self):
        return QRectF(W / 2 - 190, self.GUIDE.bottom() - 58, 180, 42)

    def bind_rect(self, col, i, slot):
        g = self.GUIDE
        x = self.GUIDE_COLS[(1 if col == "k" else 3) + slot]
        return QRectF(g.left() + x, g.top() + self.BIND_TOP + i * self.BIND_ROW + 2, self.BIND_W, self.BIND_ROW - 4)

    MUSIC = QRectF(44, 716, 126, 30)

    def lobby_row_rect(self, k):
        n = len(self.lobby_rows())
        pitch = 44 if n > 6 else 58
        return QRectF(64, 182 + k * pitch, 520, pitch - 4)

    def seat_rect(self, i):
        return QRectF(628, 172 + i * 119, 444, 104)

    INVITE = QRectF(640, 24, 432, 122)

    def copy_rect(self):
        r = self.INVITE
        return QRectF(r.right() - 116, r.bottom() - 46, 100, 32)

    def check_rect(self):
        k = self.dossier_rows().index(self.server_row) if self.server_row in self.dossier_rows() else -1
        if k < 0:
            return QRectF()
        r = self.dossier_row_rect(k)
        return QRectF(r.right() - 66, r.top() + 18, 64, 26)

    def items(self) -> list[Item]:
        out = []
        if self.view == "connecting":
            return [Item(("btn", "cancel"), QRectF(W / 2 - 90, 574, 180, 52), "nav")]
        if self.view == "lobby":
            for k, row in enumerate(self.lobby_rows()):
                if not row.locked:
                    out.append(Item(("row", row.key), self.lobby_row_rect(k), "value", row))
            out.append(Item(("btn", "copy"), self.copy_rect(), "nav"))
            out.append(Item(("btn", "leave"), self.QUIT, "nav"))
            out.append(Item(("btn", "play"), self.PLAY, "nav"))
            if self.music_shown():
                out.append(Item(("btn", "music"), self.MUSIC, "nav"))
            return out
        if self.guide:
            for i, (_, k, pd) in enumerate(binds.ACTIONS):
                for col, key in (("k", k), ("p", pd)):
                    if key:
                        for slot in range(binds.SLOTS):
                            out.append(Item(("bind", f"{col}{i}.{slot}"), self.bind_rect(col, i, slot), "nav"))
            out.append(Item(("btn", "defaults"), self.guide_defaults_rect(), "nav"))
            out.append(Item(("btn", "done"), self.guide_done_rect(), "nav"))
            return out
        if self.sheet >= 0:
            for k, row in enumerate(self.sections[self.sheet].rows):
                out.append(Item(("row", row.key), self.sheet_row_rect(k), "nav" if row.activate else "value", row))
            out.append(Item(("btn", "done"), self.sheet_done_rect(), "nav"))
            return out
        for i, (m, _, _) in enumerate(MODES):
            out.append(Item(("card", m), self.card_rect(i), "nav"))
        for k, row in enumerate(self.dossier_rows()):
            r = self.dossier_row_rect(k)
            if row is self.server_row:
                out.append(Item(("row", row.key), r.adjusted(0, 0, -74, 0), "text", row))
                out.append(Item(("btn", "check"), self.check_rect(), "nav"))
            else:
                out.append(Item(("row", row.key), r, "text" if isinstance(row, TextRow) else "value", row))
        for i in range(len(self.sections)):
            out.append(Item(("tile", i), self.tile_rect(i), "nav"))
        out.append(Item(("btn", "quit"), self.QUIT, "nav"))
        out.append(Item(("btn", "play"), self.PLAY, "nav"))
        if self.music_shown():
            out.append(Item(("btn", "music"), self.MUSIC, "nav"))
        return out

    def item(self, id):
        return next((it for it in self.items() if it.id == id), None)

    def hit(self, pos: QPointF):
        for it in self.items():
            if it.rect.contains(pos):
                if it.kind == "value":
                    # the left third steps back, the rest forward
                    side = -1 if pos.x() < it.rect.left() + it.rect.width() * 0.33 and self.view != "main" else 1
                    if self.view == "main" and self.sheet < 0:
                        side = -1 if pos.x() > it.rect.right() - 58 and pos.x() < it.rect.right() - 30 else 1
                    elif self.view == "lobby" or self.sheet >= 0:
                        side = -1 if it.rect.right() - 66 < pos.x() < it.rect.right() - 34 else 1
                    return it.id + (side,)
                if it.row is self.server_row and self.sheet < 0 and len(self.server_choices()) > 1 \
                        and pos.x() > it.rect.right() - 58:          # the saved servers' arrows
                    return it.id + (-1 if pos.x() < it.rect.right() - 30 else 1,)
                return it.id
        if self.guide and not self.GUIDE.contains(pos):
            return ("btn", "done")
        if self.sheet >= 0 and not self.guide and not self.sheet_rect().contains(pos):
            return ("btn", "done")
        return None

    # ------------------------------------------------------------ input
    def pos(self, e) -> QPointF:
        """Where an event is in the launcher's own 1120 x 760 layout (the window may be drawn smaller)."""
        return e.position() / self.scale

    def mouseMoveEvent(self, e):
        h = self.hit(self.pos(e))
        if h != self.hover:
            self.hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, e):
        if self.capture is not None:                 # Keys and Buttons: this click is the binding (or cancels a controller wait)
            self.swallow_release = True
            if self.capture[0] == "k":
                b = {Qt.MouseButton.LeftButton: 1, Qt.MouseButton.MiddleButton: 2, Qt.MouseButton.RightButton: 3,
                     Qt.MouseButton.BackButton: 4, Qt.MouseButton.ForwardButton: 5}.get(e.button())
                if b:
                    self.finish_capture(binds.mouse_token(b))
                    return
            self.cancel_capture()
            return
        self.pressed = self.hit(self.pos(e))

    def mouseReleaseEvent(self, e):
        if self.swallow_release:
            self.swallow_release = False
            self.pressed = None
            return
        h, p = self.hit(self.pos(e)), self.pressed
        self.pressed = None
        if h is None or h != p:
            self.stop_editing()
            return
        target = h[:2]
        if target == ("row", "server") and len(h) > 2:            # the saved servers' arrows
            self.stop_editing()
            self.focus = target
            self.step_server(h[2])
            return
        if self.editing is not None and target != ("row", self.editing.key):
            self.stop_editing()
        self.focus = target
        self.activate(target, h[2] if len(h) > 2 else 1, mouse=True)

    def activate(self, target, d=1, mouse=False):
        kind, what = target
        if kind == "card":
            self.choose_mode(what)
            if not mouse:
                rows = self.dossier_rows()
                if rows:
                    self.focus = ("row", rows[0].key)
        elif kind == "tile":
            self.sheet = what
            self.focus = ("row", self.sections[what].rows[0].key)
        elif kind == "btn":
            {"play": self.play, "quit": self.close, "leave": self.back, "cancel": self.back, "done": self.back,
             "check": self.check_server, "copy": self.copy_invite, "music": self.toggle_music,
             "defaults": self.binds_defaults}[what]()
        elif kind == "bind":
            self.begin_capture(what)
        elif kind == "row":
            it = self.item(target)
            if it is None:
                return
            row = it.row
            if isinstance(row, TextRow):
                self.editing = row
                self.caret_on = True
            elif row.activate:
                row.activate()
            elif not row.locked:
                self.step_row(row, d)

    def step_row(self, row, d):
        row.step(d)
        if row is self.where_row:
            self.refresh_ready()
        if self.view == "lobby":
            self.lobby_row_changed(row)

    def choose_mode(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.refresh_ready()

    def move(self, direction):
        items = self.items()
        cur = next((it for it in items if it.id == self.focus), None)
        if cur is None:
            self.focus = items[0].id if items else None
            return
        c = cur.rect.center()
        best, score = None, None
        for it in items:
            if it is cur:
                continue
            o = it.rect.center()
            dx, dy = o.x() - c.x(), o.y() - c.y()
            if direction == "up":
                primary, secondary = -dy, abs(dx)
            elif direction == "down":
                primary, secondary = dy, abs(dx)
            elif direction == "left":
                primary, secondary = -dx, abs(dy)
            else:
                primary, secondary = dx, abs(dy)
            if primary <= 4:
                continue
            s = primary + secondary * 2.2
            if score is None or s < score:
                best, score = it, s
        if best is not None:
            self.focus = best.id
            if best.id[0] == "card" and self.view == "main" and self.sheet < 0:
                self.choose_mode(best.id[1])

    def keyPressEvent(self, e):
        key = e.key()
        K = Qt.Key
        if self.capture is not None:
            self.capture_key(e)
            return
        if self.editing is None and key == K.Key_M and not e.isAutoRepeat() and self.music_shown() \
                and not (e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)):
            self.toggle_music()
            return
        if self.editing is not None:
            row = self.editing
            if key in (K.Key_Return, K.Key_Enter, K.Key_Escape, K.Key_Tab, K.Key_Up, K.Key_Down):
                self.stop_editing()
                if key in (K.Key_Up, K.Key_Down):
                    self.move("up" if key == K.Key_Up else "down")
            elif key == K.Key_Backspace:
                mods = e.modifiers()
                if mods & Qt.KeyboardModifier.ControlModifier:          # Command (macOS) or Ctrl + Backspace: all of it
                    row.text = ""
                elif mods & Qt.KeyboardModifier.AltModifier:            # Option / Alt + Backspace: the last word
                    row.text = row.text.rstrip()
                    cut = max(row.text.rfind(c) for c in " @/:.-") + 1
                    row.text = row.text[:cut]
                else:
                    row.text = row.text[:-1]
                self.edited(row)
            elif e.matches(QKeySequence.StandardKey.Paste):
                clip = QGuiApplication.clipboard().text().strip().splitlines()
                if clip:
                    row.text = (row.text + clip[0].strip())[:row.limit]
                    self.edited(row)
            elif e.text() and e.text().isprintable() and not (e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)):
                row.text = (row.text + e.text())[:row.limit]
                self.edited(row)
            self.caret_on = True
            return
        if self.view == "connecting":
            if key == K.Key_Escape:
                self.back()
            return
        it = next((i for i in self.items() if i.id == self.focus), None)
        if key in (K.Key_Return, K.Key_Enter, K.Key_Space):
            if it is not None:
                self.activate(it.id, 1)
        elif key == K.Key_Escape:
            self.back() if (self.guide or self.sheet >= 0 or self.view == "lobby") else self.close()
        elif key == K.Key_P:
            self.play()
        elif key in (K.Key_Up, K.Key_Down):
            self.move("up" if key == K.Key_Up else "down")
        elif key in (K.Key_Left, K.Key_Right):
            d = -1 if key == K.Key_Left else 1
            if it is not None and it.kind == "value" and not it.row.locked:
                self.step_row(it.row, d)
            elif it is not None and it.row is self.server_row and self.editing is None and len(self.server_choices()) > 1:
                self.step_server(d)
            else:
                self.move("left" if d < 0 else "right")
        elif key in (K.Key_Tab, K.Key_Backtab):
            items = self.items()
            ids = [i.id for i in items]
            k = ids.index(self.focus) if self.focus in ids else -1
            self.focus = ids[(k + (-1 if key == K.Key_Backtab else 1)) % len(ids)]
        else:
            super().keyPressEvent(e)

    def pad_word(self, word):
        if self.capture is not None:                 # waiting for a key: B (or Back) cancels
            if word in ("back", "quit"):
                self.cancel_capture()
            return
        if word == "quit":
            if self.view == "lobby":
                self.leave_lobby()
            self.close()
            return
        if self.editing is not None and word in ("accept", "back"):
            self.stop_editing()
            return
        it = next((i for i in self.items() if i.id == self.focus), None)
        if word in ("up", "down"):
            self.move(word)
        elif word in ("left", "right"):
            if it is not None and it.kind == "value" and not it.row.locked:
                self.step_row(it.row, -1 if word == "left" else 1)
            else:
                self.move(word)
        elif word == "accept" and it is not None:
            self.activate(it.id, 1)
        elif word == "back":
            if self.guide or self.sheet >= 0 or self.view in ("lobby", "connecting"):
                self.back()
            elif self.focus and self.focus[0] != "card":
                self.focus = ("card", self.mode)
        elif word == "play":
            self.play()

    def edited(self, row):
        if row is self.server_row:
            self.notes.pop("server", None)
        elif row is self.join_row:
            self.notes.pop("join", None)

    def stop_editing(self):
        if self.editing is None:
            return
        row, self.editing = self.editing, None
        row.text = row.text.strip()
        if row is self.server_row:
            try:
                if row.text:
                    addr = net.parse_server(row.text)
                    row.text = "" if net.is_default(addr) else net.show_server(addr)
                    self.remember_server(addr, save=False)
                self.notes.pop("server", None)
            except ValueError as err:
                self.notes["server"] = (str(err), look.RED)
        if row is self.name_row and self.link and self.view == "lobby":
            self.link.send({"t": "me", "name": row.text or "Player"})
        self._save_prefs()

    def back(self):
        self.stop_editing()
        if self.capture is not None:
            self.cancel_capture()
            return
        if self.guide:
            self.guide = False
            self.focus = ("row", "guide_keys") if self.sheet >= 0 else ("tile", 1)
        elif self.view in ("lobby", "connecting"):
            self.leave_lobby()
            self.focus = ("btn", "play")
        elif self.sheet >= 0:
            self.focus = ("tile", self.sheet)
            self.sheet = -1

    # ------------------------------------------------------------ actions
    def open_files(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.root)))

    def open_log(self):
        log = self.data / "ge007.log"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log if log.exists() else self.data)))

    def open_guide(self):
        self.guide = True
        self.capture = None
        self.binds_note = ""
        self.focus = ("bind", "k0.0")

    # ------------------------------------------------------------ Keys and Buttons (ge7binds.py)
    def capture_target(self, what=None):
        col, rest = (what or "")[0], (what or "")[1:]
        i, slot = rest.split(".")
        return col, int(i), int(slot)

    def begin_capture(self, what):
        col, i, slot = self.capture_target(what)
        self.capture = (col, i, slot)
        self.capture_armed = False
        label = binds.ACTIONS[i][0]
        if col == "k":
            self.binds_note = f"Press a key or mouse button for {label}. Esc cancels, Delete or Backspace clears the box."
        else:
            self.binds_note = (f"Press a controller button for {label}. Back (View) cancels; Delete or Backspace clears the box."
                               if self.pad.connected() else
                               "Connect a controller, then press its button. Esc cancels; Delete or Backspace clears the box.")
        self.update()

    def cancel_capture(self):
        self.capture = None
        self.binds_note = ""
        self.update()

    def finish_capture(self, token):
        col, i, slot = self.capture
        self.capture = None
        _, kkey, pkey = binds.ACTIONS[i]
        if col == "k":
            note = self.binds.set_key(kkey, slot, token)
        else:
            was = self.binds.preset
            note = self.binds.set_pad(pkey, slot, token)
            if was not in (0, binds.CUSTOM) and not note:
                note = "Your controller is on Custom buttons now (its sticks work as in the 1.1 layout)."
        self.binds_note = note or ("Cleared." if token is None else "Saved when you press Play.")
        self.update()

    def capture_key(self, e):
        K = Qt.Key
        if e.isAutoRepeat():
            return
        if e.key() == K.Key_Escape:
            self.cancel_capture()
            return
        if e.key() in (K.Key_Delete, K.Key_Backspace):
            self.finish_capture(None)
            return
        if self.capture[0] != "k":
            return
        token = binds.key_token(e.nativeScanCode(), e.nativeVirtualKey(), int(e.key()), e.nativeModifiers())
        if token is None:
            self.binds_note = "The game can't read that key. Try another one."
        elif token in binds.RESERVED:
            self.binds_note = f"{binds.show_key(token)} belongs to the game (options menu, screenshots). Try another key."
        else:
            self.finish_capture(token)
            return
        self.update()

    def capture_pad(self):
        held, view_held = self.pad.held_sources() if self.isActiveWindow() else (set(), False)
        if not self.capture_armed:                   # wait until the button that chose the box is let go
            self.capture_armed = not held and not view_held
            return
        if view_held:
            self.cancel_capture()
            return
        for src in binds.PAD_SOURCES:
            if src in held:
                self.finish_capture(src)
                self.pad.block_held()                # the press that bound it doesn't also act in the launcher
                return

    def binds_defaults(self):
        if QMessageBox.question(self, "Keys and Buttons", "Put every key, mouse button and controller button back to the "
                                "game's defaults?") != QMessageBox.StandardButton.Yes:
            return
        self.binds.reset()
        self.binds_note = "Back to the defaults. Saved when you press Play."
        self.update()

    # ------------------------------------------------------------ music (ge7music.py)
    def music_shown(self) -> bool:
        return self.music.sdl is not None or self.fixed_time is not None      # (a render shows the switch too)

    def toggle_music(self):
        self.music_on = not self.music_on
        self.prefs["music"] = self.music_on
        self._save_prefs()
        self.music_state_changed()
        self.update()

    def music_state_changed(self):
        """Play or stop as the switch, the game and the recording say; record the music when it's missing."""
        if self.music.sdl is None:
            return
        running = self.process is not None
        if self.music_on and not running:
            if self.music.available():
                self.music.start()
            elif self.recorder.state == "idle" and self.recorder.needed():
                self.recorder.start()
        else:
            self.music.stop()
            if running:
                self.recorder.cancel()

    # ------------------------------------------------------------ Updates (ge7update.py)
    def refresh_update_row(self):
        have = upd.installed(self.root)
        st = self.update_state
        if st == "checking":
            label, note = "Checking…", "Asking GitHub for the latest release"
        elif st == "downloading":
            label, note = self.update_note or "Downloading…", "The game, your settings and saves stay as they are"
        elif st == "available":
            label, note = f"Get {self.update_info['tag']}", "A newer release is out: choose to download and install it"
        elif st in ("latest", "error"):
            label = have or "Your own build"
            note = self.update_note
        else:
            label = have or "Your own build"
            note = "Choose to check for a newer release" if have else "Not from a release: choose to check for one"
        self.update_row.choices = [("", label, note)]

    def update_launcher(self):
        """Files › Updates: check; when a newer release is out, download it and install it (asked first)."""
        if self.update_state in ("checking", "downloading"):
            return
        if self.update_state == "available":
            self.offer_update()
            return
        self.update_state, self.update_note = "checking", ""
        self.refresh_update_row()

        def work():
            try:
                self.update_info = upd.check(self.root)
                self.update_state = "found" if self.update_info["newer"] or self.update_info["have"] is None else "none"
            except upd.UpdateError as err:
                self.update_note, self.update_state = str(err), "failed"
        threading.Thread(target=work, daemon=True).start()

    def update_arrived(self):
        """(the frame timer) a check or a download finished in its thread"""
        st, info = self.update_state, self.update_info
        if st == "failed":
            self.update_state = "error"
        elif st == "none":
            self.update_state, self.update_note = "latest", f"Up to date: {info['tag']} is the latest release"
        elif st == "found":
            if info["asset"] is None:
                self.update_state = "latest"
                self.update_note = f"{info['tag']} has no download for this system yet"
            else:
                self.update_state = "available"
                self.refresh_update_row()
                self.offer_update()
                return
        elif st == "downloaded":
            self.refresh_update_row()
            self.install_update()
            return
        self.refresh_update_row()
        self.update()

    def offer_update(self):
        info = self.update_info
        size = info["asset"]["size"] / 1e6
        have = info["have"]
        if have and not info["newer"]:
            return
        text = (f"{info['name']} ({info['tag']}) is out; this copy is {have}." if upd.tag_key(have) else
                f"The latest release is {info['name']} ({info['tag']}). This copy wasn't installed from a release"
                + (f" ({have})" if have else "") + ", so installing it replaces this build.")
        box = QMessageBox(QMessageBox.Icon.Question, "Update GoldenEye Uplink",
                          f"{text}\n\nDownload it ({size:.0f} MB) and install it now? Your game file, settings, saves "
                          "and artwork stay as they are. The launcher starts again when it's done.", parent=self)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.button(QMessageBox.StandardButton.Yes).setText("Download and Install")
        box.button(QMessageBox.StandardButton.No).setText("Not Now")
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        if self.process or self.view != "main":
            QMessageBox.information(self, "Update GoldenEye Uplink", "Leave the room and close the game first.")
            return
        self.update_state, self.update_note = "downloading", "Downloading 0%"
        self.refresh_update_row()
        self.update()
        dest = self.root.parent / f".{self.root.name}.download"

        def work():
            def progress(done, total):
                self.update_note = f"Downloading {100 * done // total}%" if total else f"Downloading {done // 1000000} MB"
            try:
                self.update_file = upd.download(info["asset"], dest, progress)
                self.update_state = "downloaded"
            except upd.UpdateError as err:
                shutil.rmtree(dest, ignore_errors=True)
                self.update_note, self.update_state = str(err), "failed"
        threading.Thread(target=work, daemon=True).start()

    def install_update(self):
        """On the main thread, the download checked: put it in place and start again."""
        dest = self.update_file.parent
        if self.process or self.view != "main":
            self.update_state, self.update_note = "error", "Not installed: a game or a room was open"
            self.refresh_update_row()
            return
        self.recorder.cancel()
        self.music.stop()
        try:
            if IS_WIN:
                upd.run_installer(self.update_file, self.root)     # it waits for this launcher to close, then reopens it
            else:
                upd.install_archive(self.root, self.update_file, GAME_EXE)
                shutil.rmtree(dest, ignore_errors=True)
                upd.relaunch(self.root)
        except (upd.UpdateError, OSError) as err:
            shutil.rmtree(dest, ignore_errors=True)
            self.update_state, self.update_note = "error", str(err)
            self.refresh_update_row()
            QMessageBox.warning(self, "Update GoldenEye Uplink", f"The update wasn't installed: {err}\n\nThis copy is unchanged.")
            return
        self._save_prefs()
        QApplication.quit()

    def open_server_guide(self):
        for guide in (self.root / "tools" / "netplay" / "SERVER.md", self.root / "README.md"):
            if guide.exists():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide)))
                return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.root)))

    def copy_invite(self):
        if not self.lobby:
            return
        if self.lan_room:
            text = self.lan_text.split(" or ")[0] if self.lan_text else net.show_server(self.server_addr)
        else:
            text = net.invite(self.lobby["code"], self.server_addr)
        QGuiApplication.clipboard().setText(text)
        self.copied_at = self.now()

    def check_server(self):
        self.stop_editing()
        addr = self.my_server()
        if addr is None:
            return
        if self.probe is not None:
            return
        self.notes["server"] = (f"Checking {net.show_server(addr)}…", look.PAPER_DIM)
        self.probe = net.ServerProbe(addr, self)

        def done(ok, text, _ms):
            self.probe = None
            self.notes["server"] = (text, look.QColor(30, 110, 40) if ok else look.STAMP)
            if ok:
                self.remember_server(addr)

        self.probe.finished.connect(done)
        self.probe.start()

    def play(self):
        if self.view == "lobby":
            self.start_pressed()
            return
        if self.sheet >= 0:
            self.back()
        if not self.play_enabled or self.process or self.view != "main":
            return
        self.stop_editing()
        if not self.game_found:
            self.find_game_folder()
            return
        if IS_MAC and self.no_rom and not self.choose_rom():
            return
        self._save_prefs()
        try:
            self.write_settings()
        except OSError as err:
            QMessageBox.critical(self, "GoldenEye 007", f"Couldn't save the settings: {err}")
            return
        if self.mode == "solo":
            self.start_game({})
        elif self.mode == "host":
            self.host_game()
        else:
            self.join_game()

    def find_game_folder(self):
        """Choose the game's folder; remember it and open the launcher on it."""
        start = next((str(p.parent) for p in usual_places() if p.parent.exists()), str(Path.home()))
        chosen = QFileDialog.getExistingDirectory(self, "Choose your GoldenEye 007 folder", start)
        if not chosen:
            return
        folder = Path(chosen)
        if not (folder / GAME_EXE).exists():
            QMessageBox.warning(self, "GoldenEye 007", f"That folder doesn't hold the game ({GAME_EXE}). Choose the "
                                "folder the network play release was unpacked or installed into.")
            return
        try:
            remember_folder(folder)
        except OSError as err:
            QMessageBox.warning(self, "GoldenEye 007", f"Couldn't remember that folder: {err}")
            return
        args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
        env = {k: v for k, v in os.environ.items() if k != "GE007_DIR"}
        subprocess.Popen([sys.executable, *args], env=env, close_fds=True)
        QApplication.instance().quit()

    def game_environment(self, extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GE_")}
        env.update(extra)
        for pair in os.environ.get("GE007_LAUNCHER_GAMEENV", "").split(";"):     # tests: extra settings for the game
            k, eq, v = pair.partition("=")
            if eq:
                env[k] = v
        return env

    def choose_rom(self) -> bool:
        """macOS has no installer step that copies the game file in: ask for it once, check it is the US
        version (the one rooms play), copy it into data/."""
        import hashlib
        path, _ = QFileDialog.getOpenFileName(self, "Choose your GoldenEye 007 (US) game file", str(Path.home()),
                                              "Nintendo 64 game (*.z64)")
        if not path:
            return False
        try:
            h = hashlib.sha1()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != US_ROM_SHA1:
                QMessageBox.warning(self, "GoldenEye 007", "That isn't the GoldenEye 007 (US) game file this build plays "
                                    "(a .z64 whose SHA-1 is " + US_ROM_SHA1 + ").")
                return False
            self.data.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, self.data / "ge007.ntsc-final.z64")
            self.photo_state = "idle"
            self.load_photos()
        except OSError as err:
            QMessageBox.critical(self, "GoldenEye 007", f"Couldn't copy the game file: {err}")
            return False
        self.refresh_ready()
        return True

    def start_game(self, extra, args=()):
        self.recorder.cancel()          # the hidden recording run (if any) ends and puts the folder back first
        self.music.stop()               # no audio device or audio thread in the launcher while the game runs
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            self.log_handle = open(self.data / "ge007.log", "w", encoding="utf-8", errors="replace")
            self.process = subprocess.Popen([str(self.exe), *args], cwd=str(self.root), env=self.game_environment(extra),
                                            stdin=subprocess.DEVNULL, stdout=self.log_handle, stderr=subprocess.STDOUT,
                                            creationflags=CREATE_NO_WINDOW)
        except OSError as err:
            self.process = None
            if self.log_handle:
                self.log_handle.close()
                self.log_handle = None
            QMessageBox.critical(self, "GoldenEye 007", f"Couldn't start the game: {err}")
            return False
        self.started = time.time()
        self.pad.suspend()
        self.hide()
        self.watch.start()
        return True

    def ask_crash_log(self):
        on = crash.ask(self, bool(self.prefs.get("crashLog", True)))
        self.prefs["crashLog"] = on
        for sec in self.sections:
            for r in sec.rows:
                if r.key == "crashlog":
                    r.index = 0 if on else 1
        self._save_prefs()
        self.update()

    def show_crash(self, code, started, pid=0):
        """The crash log: the report composed (after the system's summary of a crash on a signal, on macOS), saved, shown."""
        try:
            log = (self.data / "ge007.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            log = ""
        why = next((l.strip() for l in reversed(log.splitlines()) if any(w in l.lower() for w in ("error", "fatal", "crash", "assert"))), "")
        options = (f"{self.screen_row.label}, {self.size_row.label}, VSync {self.vsync_row.label}, {self.cap_row.label}, "
                   f"AA {self.aa_row.label}, {'single player' if self.mode == 'solo' else 'network play'}")
        build = build_identity(self.exe) if self.exe.exists() else "?"
        tries = [40 if code is not None and code < 0 and sys.platform == "darwin" else 0]

        def finish():
            ips = crash.ips_path(self.exe.name, started, pid) if tries[0] else None
            if tries[0] and not ips:
                tries[0] -= 1
                QTimer.singleShot(500, finish)          # macOS writes its summary a moment after the game ends
                return
            text, start = crash.report(build, options, crash.ended(code), [why, f"Played: {time.time() - started:.0f} s"],
                                       crash.apple_text(ips, build) if ips else None, log)
            private = {self.name_row.text.strip(), self.join_row.text.strip()} - {"", "Player"}   # the player's name, a room code
            servers = {self.server_row.text.strip(), *self.servers} - {""}                       # match servers (a log can name one)
            for word, shown in sorted([(w, "(private)") for w in private] + [(w, "(server)") for w in servers], key=lambda x: -len(x[0])):
                text, start = text.replace(word, shown), start.replace(word, shown)
            crash.present(self, f"{crash.GAME} stopped unexpectedly.", text, why or crash.ended(code), crash.save(text, self.data), start)
        finish()

    def check_game(self):
        if self.process and self.process.poll() is None:
            return
        self.watch.stop()
        code = self.process.returncode if self.process else 0
        pid = self.process.pid if self.process else 0
        self.process = None
        if self.log_handle:
            self.log_handle.close()
            self.log_handle = None
        was_match, self.match = self.match, None
        self.ini.reload()
        self._build_settings()              # the game may have changed its own settings (F10)
        self.music_state_changed()          # the music again (or its recording, the game having prepared its files)
        self.pad.resume()
        self.show()
        self.raise_()
        self.activateWindow()
        if was_match:
            status = self.read_status()
            if status.get("state") == "error":
                self.lobby_note = "The match stopped: " + (status.get("message") or "connection problem") + "."
            elif status.get("desyncs", "0") not in ("0", ""):
                self.lobby_note = "The games drifted apart during that match. Check everyone has the same version."
            elif self.lobby and self.lobby["config"].get("coop"):
                self.lobby_note = "Back in the room. The host can start again."
                try:
                    mission = int(status.get("mission", "-1"))
                except ValueError:
                    mission = -1
                # the room's Mission row follows the campaign: the mission the session would have gone on with
                if self.lobby["you"] == 0 and mission in [m for m, _ in MISSIONS] and self.link:
                    self.lobby_rows()
                    self.l_mission.select(mission)
                    self.lobby_row_changed(self.l_mission)
            else:
                self.lobby_note = "Match over. The host can start another."
        elif code not in (0, None) and self.prefs.get("crashLog", True):
            self.show_crash(code, self.started, pid)
        elif code not in (0, None) and time.time() - self.started < 600:
            QMessageBox.warning(self, "GoldenEye 007 stopped unexpectedly",
                                "Open Files, Last Log to see what the game wrote before it stopped.")
        if was_match and code is not None and code < 0 and self.prefs.get("crashLog", True):
            self.show_crash(code, self.started, pid)      # a match that ended in a crash (a signal): its log too

    def read_status(self):
        out = {}
        try:
            for line in (self.data / "netplay-status.txt").read_text(encoding="utf-8", errors="replace").splitlines():
                k, _, v = line.partition("=")
                out[k] = v
        except OSError:
            pass
        return out

    def closeEvent(self, e):
        if self.process and self.process.poll() is None:
            e.ignore()
            return
        self.stop_editing()
        self._save_prefs()
        self.leave_lobby()
        self.recorder.cancel()
        self.music.stop()
        e.accept()

    # ------------------------------------------------------------ hosting and joining
    def identity(self):
        rom = next(iter(sorted(self.data.glob("*.z64"))))
        return {"name": self.name_row.text.strip() or "Player", "build": build_identity(self.exe), "rom": sha16(rom)}

    def fail(self, field, text):
        """Back to the main screen, the problem written under the field it came from."""
        self.leave_lobby()
        self.notes[field] = (text, look.STAMP)
        row = {"server": self.server_row, "join": self.join_row}.get(field)
        if row is not None and row in self.dossier_rows():
            self.focus = ("row", row.key)

    # ------------------------------------------------------------ the room list (the Online tile)
    @staticmethod
    def room_hash(password):
        return hashlib.sha256(("room:" + password).encode("utf-8")).hexdigest()[:16]

    def refresh_room_rows(self):
        self.rname_row.choices = [("", self.room_name or "Your room", "What Find a Game shows; choose to change it")]
        self.rpass_row.choices = [("", "Password Set" if self.room_pass else "No Password",
                                   "Friends type it to join; choose to change or clear it" if self.room_pass else
                                   "Anyone with the code joins; choose to set one")]

    def ask_room_name(self):
        text, ok = QInputDialog.getText(self, "Room Name", "What Find a Game shows (up to 32 letters; empty: your name's room):",
                                        QLineEdit.Normal, self.room_name)
        if ok:
            self.room_name = "".join(c for c in text if c.isprintable()).strip()[:32]
            self.refresh_room_rows(); self._save_prefs()

    def ask_room_pass(self):
        text, ok = QInputDialog.getText(self, "Room Password", "Friends type this to join your room. Leave it empty for none.\n"
                                        "Only a scrambled form of it is kept, here and at the match server.", QLineEdit.Password, "")
        if ok:
            self.room_pass = self.room_hash(text) if text else ""
            self.refresh_room_rows(); self._save_prefs()

    def find_game(self):
        """The match server's public rooms of this build and ROM; picking one fills in Join (and asks its password)."""
        try:
            server = self.my_server() or net.DEFAULT_SERVER
        except ValueError:
            server = None
        if server is None:
            QMessageBox.information(self, "Find a Game", "Type your match server's address first (Join or Host, Match Server).")
            return
        try:
            ident = self.identity()
        except StopIteration:
            QMessageBox.information(self, "Find a Game", "The game's ROM isn't in place yet.")
            return
        rooms = list_rooms(server, ident["build"], ident["rom"])
        where = net.show_server(server)
        if rooms is None:
            QMessageBox.warning(self, "Find a Game", f"{where} didn't send a room list (it may be an older match server).")
            return
        if not rooms:
            QMessageBox.information(self, "Find a Game", f"No public rooms on {where} right now. A host sets Online, Listing to Public; "
                                    "or join with a code from a friend.")
            return
        labels = [f"{r.get('name', '')} · {r.get('players', 0)} of {r.get('max', 4)} players{' · password' if r.get('locked') else ''}"
                  f" · {r.get('code', '')}" for r in rooms]
        pick, ok = QInputDialog.getItem(self, "Find a Game", f"Public rooms on {where}:", labels, 0, False)
        if not ok:
            return
        room = rooms[labels.index(pick)]
        h = None
        if room.get("locked"):
            text, ok = QInputDialog.getText(self, "Password", f"{room.get('name', 'That room')} has a password. The host can tell you it.",
                                            QLineEdit.Password, "")
            if not ok:
                return
            h = self.room_hash(text)
        self.join_row.text = str(room.get("code", ""))
        self.join_pass = (self.join_row.text, h) if h else None
        self.sheet = -1
        self.choose_mode("join")
        self.focus = ("btn", "play")
        self._save_prefs()

    def host_game(self):
        first = {"t": "host", **self.identity()}
        if self.where_row.value == "online":                 # (a room on your own network: open to it, as always)
            first.update(public=self.listing_row.value == "public", rname=self.room_name)
            if self.room_pass:
                first["pass"] = self.room_pass
        if self.where_row.value == "lan":
            try:
                port, self.stop_server = ge7server.run_in_thread(LAN_PORT, "0.0.0.0", single=True)
            except OSError as err:
                self.notes["where"] = (f"Couldn't open port {LAN_PORT} on this machine: {err}", look.STAMP)
                return
            addrs = net.lan_addresses()
            self.lan_text = " or ".join(addrs[:2]) if addrs else "this machine's address"
            self.lan_room = True
            self.server_addr = ("127.0.0.1", port)
            self.connect_lobby(first, probe=False, field="where")
            return
        try:
            addr = net.parse_server(self.server_row.text)
        except ValueError as err:
            self.notes["server"] = (str(err), look.STAMP)
            self.focus = ("row", "server")
            return
        self.remember_server(addr)
        self.lan_text, self.lan_room = "", False
        self.server_addr = addr
        first["code"] = self.prefs.get("room", "")
        self.connect_lobby(first, probe=True, field="server")

    def join_game(self):
        if not self.join_row.text.strip():
            self.focus = ("row", "join")
            self.editing = self.join_row
            return
        try:
            kind, code, addr = net.parse_join(self.join_row.text, self.my_server() or net.DEFAULT_SERVER)
        except ValueError as err:
            self.notes["join"] = (str(err), look.STAMP)
            self.focus = ("row", "join")
            return
        self.lan_text, self.lan_room = "", kind == "lan"
        self.server_addr = addr
        first = {"t": "join", "code": code, **self.identity()}
        if self.join_pass and self.join_pass[0] == self.join_row.text.strip():   # a password room picked under Find a Game
            first["pass"] = self.join_pass[1]
        field = "server" if kind == "room" and "@" not in self.join_row.text else "join"
        self.connect_lobby(first, probe=True, field=field)

    def connect_lobby(self, first, probe, field):
        self.view, self.lobby, self.lobby_note = "connecting", None, ""
        self.connect_field = field
        self.connect_started = self.now()
        self.focus = ("btn", "cancel")
        self.notes.pop(field, None)
        self.connect_stage = "checking" if probe else "joining"

        def open_lobby():
            self.connect_stage = "joining"
            self.link = net.LobbyLink(self.server_addr, self)
            self.link.message.connect(self.lobby_message)
            self.link.lost.connect(self.lobby_closed)
            self.link.connect_to(first)

        if not probe:
            open_lobby()
            return
        self.probe = net.ServerProbe(self.server_addr, self)

        def checked(ok, text, _ms):
            self.probe = None
            if self.view != "connecting":
                return
            if ok:
                open_lobby()
            else:
                self.fail(field, text)

        self.probe.finished.connect(checked)
        self.probe.start()

    def leave_lobby(self):
        if self.probe is not None and self.view == "connecting":
            try:
                self.probe.finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.probe = None
        if self.link:
            self.link.close()
            self.link = None
        if self.stop_server:
            try:
                self.stop_server()
            except Exception:
                pass
            self.stop_server = None
        self.view, self.lobby, self._lobby_rows = "main", None, None
        if self.focus and self.focus[0] not in ("card", "row", "tile", "btn"):
            self.focus = ("card", self.mode)

    def lobby_closed(self, why):
        if self.link is None:
            return
        field = getattr(self, "connect_field", "server")
        in_room = self.view == "lobby"
        self.fail(field if not in_room else ("join" if self.mode == "join" else "where"), why)
        if in_room:
            self.notes[("join" if self.mode == "join" else "where")] = (why, look.STAMP)

    def lobby_message(self, msg):
        kind = msg.get("t")
        if kind == "lobby":
            first = self.lobby is None
            self.lobby = msg
            self.view = "lobby"
            if first:
                self._lobby_rows = None
                if msg["you"] == 0 and not self.lan_room:
                    self.prefs["room"] = msg["code"]
                    self._save_prefs()
                if self.link:
                    self.link.send({"t": "me", "char": self.prefs.get("char", -1), "handicap": self.prefs.get("handicap", 5)})
                    if msg["you"] == 0 and isinstance(self.prefs.get("match"), dict):
                        self.link.send({"t": "config", "config": self.prefs["match"]})
                rows = [r for r in self.lobby_rows() if not r.locked]
                self.focus = ("row", rows[0].key) if rows else ("btn", "play" if msg["you"] == 0 else "leave")
            self.sync_lobby_rows()
        elif kind == "error":
            if self.view == "connecting" and self.mode == "join" and "password" in str(msg.get("msg", "")) and self.fixed_time is None:
                # a room with a password, joined by a code typed or sent: asked here, then joined again with its hash
                typed = self.join_row.text.strip()
                self.leave_lobby()
                text, ok = QInputDialog.getText(self, "Room Password", f"{msg.get('msg', 'That room has a password.')}\nThe host can tell you it.",
                                                QLineEdit.Password, "")
                if ok and text:
                    self.join_pass = (typed, self.room_hash(text))
                    self.join_game()
                return
            if self.view == "connecting":
                # say which server said it: two people set to different servers otherwise just read "no such room"
                where = "your launcher" if self.lan_text else net.show_server(self.server_addr)
                self.fail(getattr(self, "connect_field", "server"), f"{where}: {msg.get('msg', 'The server refused.')}")
            else:
                self.lobby_note = msg.get("msg", "")
        elif kind == "closed":
            self.lobby_closed(msg.get("msg", "The room was closed."))
        elif kind == "start":
            self.start_match(msg)

    # ------------------------------------------------------------ the room's rows
    def lobby_rows(self):
        if self._lobby_rows is None:
            host = bool(self.lobby and self.lobby["you"] == 0)
            lock = not host
            self.l_mode = Row("l_mode", "Game", [(0, "Deathmatch", "Two to four players"),
                                                 (1, "Co-op Mission", "Story, two to four players")], locked=lock)
            self.l_mission = Row("l_mission", "Mission", [(num, name, MISSION_PLACE.get(num, "")) for num, name in MISSIONS], locked=lock)
            self.l_diff = Row("l_diff", "Difficulty", [(i, n, "") for i, n in enumerate(DIFFICULTIES)], locked=lock)
            self.l_stage = Row("l_stage", "Stage", [(i, n, f"Up to {m} players") for i, n, m in STAGES], locked=lock)
            self.l_scen = Row("l_scen", "Scenario", [(i, n, note) for i, n, note, _, _ in SCENARIOS], locked=lock)
            self.l_len = Row("l_len", "Length", [(i, n, "") for i, n in enumerate(LENGTHS)], locked=lock)
            self.l_weap = Row("l_weap", "Weapons", [(i, n, "") for i, n in enumerate(WEAPONS)], locked=lock)
            self.l_aim = Row("l_aim", "Aiming", [(i, n, "") for i, n in enumerate(AIMS)], locked=lock)
            self.l_aspect = Row("l_aspect", "Picture", [(a, a, "Everyone's picture has this shape") for a in ASPECTS], locked=lock)
            self.l_fov = Row("l_fov", "Field of View", [(v, f"{v}%", "The same for everyone") for v in range(80, 135, 5)], locked=lock)
            self.l_char = Row("l_char", "Your Character", [(-1, "Any", "The first one free")] + [(i, n, "") for i, n in enumerate(CHARACTERS)])
            self.l_hcap = Row("l_hcap", "Your Health", [(i, n, "Handicap") for i, n in enumerate(HANDICAPS)])
            self._lobby_rows = True
        if self.l_mode.value == 1:
            return [self.l_mode, self.l_mission, self.l_diff, self.l_aspect, self.l_fov]
        return [self.l_mode, self.l_stage, self.l_scen, self.l_len, self.l_weap, self.l_aim, self.l_aspect, self.l_fov,
                self.l_char, self.l_hcap]

    def sync_lobby_rows(self):
        self.lobby_rows()
        cfg = self.lobby["config"]
        me = self.lobby["players"][self.lobby["you"]]
        for row, key in ((self.l_stage, "stage"), (self.l_scen, "scenario"), (self.l_len, "length"), (self.l_weap, "weapons"),
                         (self.l_aim, "aim"), (self.l_aspect, "aspect"), (self.l_fov, "fov")):
            row.select(cfg[key])
        self.l_mode.select(cfg.get("coop", 0))
        self.l_mission.select(cfg.get("mission", 33))
        self.l_diff.select(cfg.get("difficulty", 0))
        self.l_char.select(me["char"])
        self.l_hcap.select(me["handicap"])
        if self.focus and self.focus[0] == "row" and self.item(self.focus) is None:
            rows = [r for r in self.lobby_rows() if not r.locked]
            self.focus = ("row", rows[0].key) if rows else ("btn", "play" if self.lobby["you"] == 0 else "leave")

    def lobby_row_changed(self, row):
        if self.link is None:
            return
        if row in (self.l_char, self.l_hcap):
            self.prefs.update(char=self.l_char.value, handicap=self.l_hcap.value)
            self.link.send({"t": "me", "char": self.l_char.value, "handicap": self.l_hcap.value})
            return
        cfg = {"stage": self.l_stage.value, "scenario": self.l_scen.value, "length": self.l_len.value,
               "weapons": self.l_weap.value, "aim": self.l_aim.value, "aspect": self.l_aspect.value, "fov": self.l_fov.value,
               "coop": self.l_mode.value, "mission": self.l_mission.value, "difficulty": self.l_diff.value}
        self.prefs["match"] = cfg
        self._save_prefs()
        self.link.send({"t": "config", "config": cfg})

    def start_problem(self):
        if not self.lobby:
            return "Connecting"
        n = len(self.lobby["players"])
        cfg = self.lobby["config"]
        if self.lobby["state"] != "lobby":
            return "Match in progress"
        if n < 2:
            return "Waiting for players"
        if cfg.get("coop"):
            return None                     # two to four players
        stage = next(s for s in STAGES if s[0] == cfg["stage"])
        if n > stage[2]:
            return f"{stage[1]} takes up to {stage[2]} players"
        scen = next(s for s in SCENARIOS if s[0] == cfg["scenario"])
        if not scen[3] <= n <= scen[4]:
            return f"That scenario needs {scen[3]} players"
        return None

    def start_pressed(self):
        if not self.lobby or self.lobby["you"] != 0 or self.start_problem() or self.process:
            return
        self._save_prefs()
        self.lobby_note = ""
        self.link.send({"t": "start"})

    def start_match(self, st):
        if self.process:
            return
        cfg = st["config"]
        status = self.data / "netplay-status.txt"
        try:
            status.unlink(missing_ok=True)
        except OSError:
            pass
        opts = (f"seat={st['seat']},seed={st['seed']},len={cfg['length']},weap={cfg['weapons']},aim={cfg['aim']},"
                f"aspect={cfg['aspect']},fov={cfg['fov']},chars={'.'.join(map(str, st['chars']))},"
                f"hcap={'.'.join(map(str, st['handicaps']))}")
        env = {"GE_NETJOIN": f"{self.server_addr[0]}:{self.server_addr[1]}", "GE_NETTOKEN": st["token"],
               "GE_NETOPTS": opts, "GE_NETSTATUS": str(status), "GE_MPVIRT": "3"}
        args = []
        if cfg.get("coop"):
            env["GE_NETOPTS"] += ",coop=1"
            env["GE_COOP"] = str(st["players"])      # the stage loads with this many players, before the server is reached
            args = [f"-level_{cfg.get('mission', 33):02d}"] + ([f"-hard{cfg['difficulty']}"] if cfg.get("difficulty") else [])
        else:
            env["GE_STARTMP"] = f"{st['players']},{cfg['stage']},{cfg['scenario']}"
        self.match = st
        if not self.start_game(env, args):
            self.match = None

    # ------------------------------------------------------------ drawing
    def is_hot(self, id):
        return self.hover is not None and self.hover[:2] == id

    def is_focus(self, id):
        return self.focus == id

    def paintEvent(self, _):
        p = QPainter(self)
        p.scale(self.scale, self.scale)
        self.paint(p, self.scale)
        p.end()

    HINTS = QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing

    def signature(self):
        """Everything the still part of the window shows: when it changes, that layer is drawn again."""
        rows = tuple((r.key, r.index, r.text) for sec in self.sections for r in sec.rows)
        rows += tuple((r.key, r.index, r.text) for r in (self.where_row, self.join_row, self.name_row, self.server_row))
        lobby = json.dumps(self.lobby, sort_keys=True) if self.lobby else ""
        lrows = tuple((r.key, r.index) for r in self.lobby_rows()) if self.lobby else ()
        return (self.view, self.mode, self.sheet, self.guide, self.focus, self.hover, self.pressed,
                self.editing.key if self.editing else None, self.caret_on if self.editing else None, rows,
                tuple(sorted((k, v[0]) for k, v in self.notes.items())), lobby, lrows, self.lobby_note,
                self.now() - self.copied_at < 1.6, self.probe is not None, self.play_enabled, self.no_rom, self.note,
                self.hero is None, self.logo is None, len(self.photos), self.lan_text, self.lan_room, self.server_addr, self.pad.connected(),
                self.music_on, self.capture, self.binds_note, self.update_state,
                tuple(tuple(v) for v in self.binds.keys.values()), tuple(tuple(v) for v in self.binds.pads.values()))

    def paint(self, p: QPainter, scale: float = 1.0):
        """A frame is one copy of a finished picture (the backdrop and everything still, rebuilt only when one of
        them changes) plus the few things that move: sparks behind the panels, the title's light, the dots."""
        p.setRenderHints(self.HINTS)
        t, self.frame_t = (self.frame_t if self.frame_t is not None else self.now()), None   # the time dirty() used
        dpr = (p.device().devicePixelRatioF() or 1.0) * scale   # the cached layers: device pixels per layout point
        dim = 0.75 if self.view == "lobby" else 1.0
        bg = self.backdrop.key(self.hero, t, dim, dpr)
        if self.view == "connecting":
            self.backdrop.paint_base(p, self.hero, bg)
            self.backdrop.paint_sparks(p, t, dim)
            self.paint_connecting(p, t)
            self.paint_footer(p)
            return
        sig = self.signature()
        if getattr(self, "_still_sig", None) != (sig, dpr):
            img = QImage(round(W * dpr), round(H * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(dpr)
            img.fill(Qt.GlobalColor.transparent)
            q = QPainter(img)
            q.setRenderHints(self.HINTS)
            if self.view == "main":
                self.paint_main(q, t)
                if self.sheet >= 0:
                    self.paint_sheet(q, t)
                if self.guide:
                    self.paint_guide(q)
            else:
                self.paint_lobby(q, t)
            self.paint_footer(q)
            q.end()
            self._still, self._still_sig, self._base_key = img, (sig, dpr), None
        if self._base_key != bg:
            base = QImage(round(W * dpr), round(H * dpr), QImage.Format.Format_RGB32)
            base.setDevicePixelRatio(dpr)
            q = QPainter(base)
            q.setRenderHints(self.HINTS)
            self.backdrop.paint_base(q, self.hero, bg)
            q.drawImage(QPointF(0, 0), self._still)
            q.end()
            self._base, self._base_key = base, bg
        p.drawImage(QPointF(0, 0), self._base)
        overlay = self.sheet >= 0 or self.guide
        if not overlay:
            p.save()
            p.setClipRegion(self.spark_region())
            self.backdrop.paint_sparks(p, t, dim)
            p.restore()
        if self.view == "main" and not overlay:
            self.paint_main_live(p, t)
        elif self.view == "lobby":
            self.paint_lobby_live(p, t)

    def spark_region(self):
        """Where sparks may show: the backdrop, not the panels (they rise behind them)."""
        region = QRegion(0, 0, W, H)
        if self.view == "lobby":
            rects = [QRectF(44, 166, 560, 474), self.INVITE] + [self.seat_rect(i) for i in range(4)]
        else:
            rects = [self.DOSSIER.adjusted(0, 0, 8, 12)] + [self.card_rect(i).adjusted(-6, -10, 6, 6) for i in range(3)] \
                + [self.tile_rect(i).adjusted(-4, -4, 4, 4) for i in range(4)]
        for r in rects + [self.QUIT.adjusted(-5, -5, 5, 5), self.PLAY.adjusted(-5, -5, 5, 5)]:
            region -= QRegion(r.toAlignedRect())
        return region

    def paint_main_live(self, p, t, before=False):
        """The moving parts of the main screen, drawn every frame around the still layer."""
        if before:
            return
        self.title_big.paint_sheen(p, *self.title_pos(), t)
        look.barrel_dots(p, 70, 600, 160, t)
        for i, (m, _, _) in enumerate(MODES):
            r = self.card_rect(i).translated(0, -4 if m == self.mode else (-2 if self.is_hot(("card", m)) else 0))
            if self.hero is None and m == self.mode:
                self.paint_card_picture(p, r, m, t)
            if m == self.mode:
                pulse = 0.6 + 0.4 * math.sin(t * 3)
                p.setBrush(look.alpha(look.RED, pulse))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(r.center().x(), r.bottom() - 13), 3.4, 3.4)
        if self.hero is None:
            self.paint_photo(p, t, "inside")
        if self.play_enabled:
            look.play_glow(p, self.PLAY, t)

    def paint_lobby_live(self, p, t):
        tb = self.title_small
        tb.paint_sheen(p, 48, 30 + (60 - tb.height) / 2, t)
        if self.lobby and self.lobby["you"] == 0 and self.start_problem() is None:
            look.play_glow(p, self.PLAY, t)

    # main ------------------------------------------------------------------------------
    def title_pos(self):
        tb = self.title_big
        return 48 + (592 - tb.width) / 2, 40 + (100 - tb.height) / 2

    def paint_main(self, p, t):
        self.title_big.paint_still(p, *self.title_pos())
        look.diamond_rule(p, 60, 628, 160)
        look.draw_text(p, "RARE  ·  NINTENDO 64  ·  1997", look.ui(13, QFont.Weight.Bold, kern=5), look.GOLD,
                       QRectF(48, 172, 592, 22), Qt.AlignmentFlag.AlignHCenter)
        look.draw_text(p, TAGLINES[self.mode], look.body(17, italic=True), look.TEXT, QRectF(78, 200, 532, 52),
                       Qt.AlignmentFlag.AlignHCenter, shadow=0.7, wrap=True)
        look.draw_text(p, "HOW WILL YOU PLAY", look.ui(13, QFont.Weight.Bold, kern=6), look.GOLD,
                       QRectF(50, 264, 400, 20), shadow=0.6)
        for i, (m, title, sub) in enumerate(MODES):
            self.paint_card(p, self.card_rect(i), m, title, sub, t)
        self.paint_dossier(p, t)
        look.draw_text(p, "SETTINGS", look.ui(13, QFont.Weight.Bold, kern=6), look.GOLD, QRectF(50, 504, 400, 20), shadow=0.6)
        for i, s in enumerate(self.sections):
            self.paint_tile(p, self.tile_rect(i), s, ("tile", i))
        look.draw_text(p, self.note, look.body(13.5), look.DIM, QRectF(50, 648, 610, 60),
                       Qt.AlignmentFlag.AlignLeft, shadow=0.6, wrap=True)
        look.diamond_rule(p, 692, 1072, 636)
        look.button(p, self.QUIT, "QUIT", "plain", self.is_hot(("btn", "quit")), self.pressed == ("btn", "quit"),
                    self.is_focus(("btn", "quit")) and self.sheet < 0)
        label = {"solo": "PLAY", "host": "OPEN ROOM", "join": "JOIN"}[self.mode] if self.game_found else "FIND GAME"
        look.button(p, self.PLAY, label, "play", self.is_hot(("btn", "play")), self.pressed == ("btn", "play"),
                    self.is_focus(("btn", "play")) and self.sheet < 0, self.play_enabled, look.barrel_icon)

    def paint_card(self, p, r, mode, title, sub, t):
        chosen = mode == self.mode
        hot = self.is_hot(("card", mode)) and self.sheet < 0
        focus = self.is_focus(("card", mode)) and self.sheet < 0
        lift = -4 if chosen else (-2 if hot else 0)
        r = r.translated(0, lift)
        p.save()
        if chosen:                                  # a warm glow under the chosen card
            for i in range(6):
                p.setPen(QPen(look.alpha(look.GOLD, 0.10 - i * 0.015), 2 + i * 2))
                p.drawRect(r.adjusted(-i, -i, i, i))
        look.panel(p, r, lit=chosen or focus, fill=0.72, hot=hot)
        pic = QRectF(r.left() + 9, r.top() + 9, r.width() - 18, 108)
        if self.hero is not None or not chosen:
            self.paint_card_picture(p, r, mode, 20.0)
        else:
            p.fillRect(pic, QColor(6, 6, 8))           # the chosen card's drawn picture moves: it is drawn every frame
        look.draw_text(p, title, look.heavy(18, kern=2.5), look.QColor("white") if chosen else look.TEXT,
                       QRectF(r.left(), pic.bottom() + 12, r.width(), 26), Qt.AlignmentFlag.AlignHCenter, shadow=0.7)
        sub_color = look.GOLD if chosen else look.DIM
        look.draw_text(p, sub.upper(), look.ui(11, QFont.Weight.Bold, kern=2.2), sub_color,
                       QRectF(r.left() + 8, pic.bottom() + 42, r.width() - 16, 18), Qt.AlignmentFlag.AlignHCenter)
        if chosen:                                  # the pulsing dot between these is drawn every frame
            dot = QPointF(r.center().x(), r.bottom() - 13)
            look.diamond_rule(p, r.left() + 30, r.center().x() - 10, dot.y(), look.GOLD_DIM)
            look.diamond_rule(p, r.center().x() + 10, r.right() - 30, dot.y(), look.GOLD_DIM)
        p.restore()

    def my_address(self):
        if not hasattr(self, "_my_address"):
            addrs = net.lan_addresses()
            self._my_address = addrs[0] if addrs else "Shown in the room"
        return self._my_address

    def paint_card_picture(self, p, r, mode, t):
        chosen = mode == self.mode
        hot = self.is_hot(("card", mode)) and self.sheet < 0
        focus = self.is_focus(("card", mode)) and self.sheet < 0
        pic = QRectF(r.left() + 9, r.top() + 9, r.width() - 18, 108)
        p.save()
        if self.hero is not None:
            (cx, cy), wf = CARD_ART[mode]
            src = look.crop(self.hero, (cx, cy), wf, pic.width() / pic.height())
            p.setOpacity(1.0 if chosen else 0.72 if hot or focus else 0.55)
            p.drawPixmap(pic, self.hero, src)
        else:
            p.fillRect(pic, QColor(6, 6, 8))
            p.setOpacity(1.0 if chosen else 0.8 if hot or focus else 0.62)
            {"solo": lambda: look.paint_barrel(p, pic, t, self.barrel_img),
             "host": lambda: look.paint_dish(p, pic, t),
             "join": lambda: look.paint_watch(p, pic, t)}[mode]()
        p.setOpacity(1.0)
        g = look.QLinearGradient(pic.topLeft(), pic.bottomLeft())
        g.setColorAt(0.55, QColor(0, 0, 0, 0))
        g.setColorAt(1, QColor(0, 0, 0, 170))
        p.fillRect(pic, g)
        p.setPen(QPen(look.alpha(look.GOLD if chosen else look.GOLD_DIM, 0.9), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(pic.adjusted(0.5, 0.5, -0.5, -0.5))
        p.restore()

    def paint_photo(self, p, t, part):
        pg = self.page_rect()
        photo = QRectF(pg.right() - 138, pg.top() + 14, 124, 148)

        def inside(q, box):
            if self.hero is not None:
                (cx, cy), wf = PHOTO_ART[self.mode]
                src = look.crop(self.hero, (cx, cy), wf, box.width() / box.height())
                q.drawPixmap(box, self.hero, src)
            else:
                {"solo": lambda: look.paint_barrel(q, box, t, self.barrel_img),
                 "host": lambda: look.paint_dish(q, box, t),
                 "join": lambda: look.paint_watch(q, box, t)}[self.mode]()

        self.dossier.photo(p, photo, 4.0 if self.mode != "host" else -3.0, inside, part)

    def paint_dossier(self, p, t):
        r = self.DOSSIER
        tab = {"solo": "FILE 007 · SOLO", "host": "FILE 007 · HOST", "join": "FILE 007 · JOIN"}[self.mode]
        pg = self.dossier.paint_folder(p, r, tab, t)
        ink, dim = look.PAPER_INK, look.PAPER_DIM
        x = pg.left() + 38
        lines = {"solo": [("OPERATION", "GoldenEye"), ("AGENT", "007"),
                          ("STATUS", "Awaiting game file" if self.no_rom else "Ready")],
                 "host": [("OPERATION", "Multiplayer"),
                          ("ROOM", "Local network" if self.where_row.value == "lan" else "Online"),
                          ("YOUR ADDRESS", self.my_address()) if self.where_row.value == "lan" else ("ORDERS", "Hand out the code")],
                 "join": [("OPERATION", "Multiplayer"), ("ORDERS", "Join your host"), ("SEATS", "Up to four")]}[self.mode]
        y = pg.top() + 16
        for k, v in lines:
            look.draw_text(p, k, look.typed(11, True, kern=2), dim, QRectF(x, y, 160, 16))
            look.draw_text(p, v, look.fitted(v, lambda z: look.typed(z, True), 16, 148), ink, QRectF(x, y + 14, 150, 22))
            y += 38
        self.paint_photo(p, t, "all" if self.hero is not None else "frame")
        stamp = {"solo": "TOP SECRET", "host": "EYES ONLY", "join": "CLASSIFIED"}[self.mode]
        self.dossier.stamp(p, QPointF(pg.left() + 112, pg.top() + 154), stamp, -7, 19)
        for k, row in enumerate(self.dossier_rows()):
            self.paint_paper_row(p, self.dossier_row_rect(k), row, t)

    def paint_paper_row(self, p, r, row, t):
        ink, dim = look.PAPER_INK, look.PAPER_DIM
        focus = self.is_focus(("row", row.key)) and self.sheet < 0 and self.view == "main"
        hot = self.is_hot(("row", row.key)) and self.sheet < 0
        editing = row is self.editing
        if focus or hot or editing:
            p.fillRect(r.adjusted(-10, -2, 4, 2), QColor(255, 250, 220, 90 if focus or editing else 50))
            p.fillRect(QRectF(r.left() - 10, r.top() - 2, 3, r.height() + 4), look.RED)
        look.draw_text(p, row.title.upper(), look.typed(11, True, kern=2.2), dim, QRectF(r.left(), r.top() + 2, r.width(), 16))
        cycling = row is self.server_row and len(self.server_choices()) > 1
        value_r = QRectF(r.left(), r.top() + 18, r.width() - ((74 + 62 if cycling else 74) if row is self.server_row else 4 if isinstance(row, TextRow) else 64), 26)
        if isinstance(row, TextRow):
            line_y = value_r.bottom() + 1
            p.setPen(QPen(look.alpha(ink, 0.55 if not editing else 0.9), 1, Qt.PenStyle.DotLine if not editing else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(value_r.left(), line_y), QPointF(value_r.right(), line_y))
            if row.text or editing:
                shown = row.text + ("▌" if editing and self.caret_on else "")
                # a long address or invite: smaller type, not cut off
                look.draw_text(p, shown, look.fitted(row.text + "▌", lambda z: look.typed(z, True), 18, value_r.width(), 12), ink, value_r)
            else:
                look.draw_text(p, row.placeholder, look.fitted(row.placeholder, lambda z: look.typed(z, True), 18, value_r.width(), 12),
                               look.alpha(dim, 0.75), value_r)
            if row is self.server_row:
                self.paint_check_button(p)
                if cycling:
                    c = r.right() - 74 - 44
                    look.arrow(p, QPointF(c, value_r.center().y()), False,
                               look.RED if self.hover == ("row", row.key, -1) else look.alpha(ink, 0.7), 6)
                    look.arrow(p, QPointF(c + 30, value_r.center().y()), True,
                               look.RED if self.hover == ("row", row.key, 1) else look.alpha(ink, 0.7), 6)
        else:
            look.draw_text(p, row.label, look.typed(19, True), ink, value_r)
            if not row.locked:
                c = r.right() - 44
                look.arrow(p, QPointF(c, value_r.center().y()), False,
                           look.RED if self.hover == ("row", row.key, -1) else look.alpha(ink, 0.7), 6)
                look.arrow(p, QPointF(c + 30, value_r.center().y()), True,
                           look.RED if self.hover == ("row", row.key, 1) else look.alpha(ink, 0.7), 6)
        note, color = self.row_note(row)
        nr = QRectF(r.left(), r.top() + 45, r.width() + 8, 16)
        if look.text_width(note, look.body(12, italic=True)) > nr.width():      # a long sentence (a problem) wraps
            look.draw_text(p, note, look.body(11, italic=True), color, QRectF(nr.left(), nr.top() - 1, nr.width(), 28), wrap=True)
        else:
            look.draw_text(p, note, look.body(12, italic=True), color, nr)

    def row_note(self, row):
        dim = look.PAPER_DIM
        if row is self.server_row:
            if "server" in self.notes:
                return self.notes["server"]
            saved = len(self.server_choices()) > 1
            if not row.text:
                if net.DEFAULT_SERVER:
                    return "This build's test server. Or type another." + (" ◀ ▶ your saved ones." if saved else ""), dim
                return "Type a match server: your own, or your friends'.", dim
            return "Every player names the same server." + (" ◀ ▶ your saved ones." if saved else " Each one you type is saved."), dim
        if row is self.join_row:
            if "join" in self.notes:
                return self.notes["join"]
            if not row.text.strip():
                return "The host's room code, or their address", dim
            try:
                kind, code, addr = net.parse_join(row.text, self.my_server() or net.DEFAULT_SERVER)
            except ValueError as err:
                return str(err), look.STAMP if row is not self.editing else dim
            if kind == "lan":
                return f"A host on your network at {net.show_server(addr)}", dim
            return f"Room {ge7server.show_code(code)} on {net.show_server(addr)}", dim
        key = {self.where_row: "where"}.get(row)
        if key and key in self.notes:
            return self.notes[key]
        return row.note, dim

    def paint_check_button(self, p):
        r = self.check_rect()
        if r.isEmpty():
            return
        hot = self.is_hot(("btn", "check"))
        focus = self.is_focus(("btn", "check")) and self.sheet < 0
        busy = self.probe is not None and self.view == "main"
        p.save()
        p.fillRect(r, QColor(40, 30, 18, 230) if hot or focus else QColor(34, 28, 20, 200))
        p.setPen(QPen(look.RED if focus else look.alpha(look.GOLD, 0.8), 1.2))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        label = "…" if busy else "CHECK"
        look.draw_text(p, label, look.ui(12, QFont.Weight.Bold, kern=2), look.GOLD_HI, r, Qt.AlignmentFlag.AlignHCenter)
        p.restore()

    def paint_tile(self, p, r, s, id):
        hot, focus = self.is_hot(id) and self.sheet < 0, self.is_focus(id) and self.sheet < 0
        look.panel(p, r, lit=focus, fill=0.66, hot=hot)
        look.draw_text(p, s.title.upper(), look.ui(13, QFont.Weight.Bold, kern=5), look.GOLD,
                       QRectF(r.left() + 20, r.top() + 12, r.width() - 40, 18))
        look.draw_text(p, s.headline(), look.heavy(23), look.QColor("white") if hot or focus else look.TEXT,
                       QRectF(r.left() + 20, r.top() + 32, r.width() - 48, 30), shadow=0.6)
        look.draw_text(p, s.summary(), look.body(12.5), look.DIM, QRectF(r.left() + 20, r.top() + 62, r.width() - 34, 16))
        look.arrow(p, QPointF(r.right() - 20, r.top() + 47), True, look.GOLD_HI if hot or focus else look.GOLD_DIM, 6)

    def paint_sheet(self, p, t):
        p.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0, 170))
        s = self.sheet_rect()
        sec = self.sections[self.sheet]
        look.panel(p, s, lit=True, fill=0.94)
        look.draw_text(p, sec.title.upper(), look.heavy(32, kern=8), look.GOLD, QRectF(s.left(), s.top() + 22, s.width(), 40),
                       Qt.AlignmentFlag.AlignHCenter, shadow=0.7)
        look.diamond_rule(p, s.left() + 60, s.right() - 60, s.top() + 76)
        for k, row in enumerate(sec.rows):
            r = self.sheet_row_rect(k)
            id = ("row", row.key)
            focus, hot = self.is_focus(id), self.is_hot(id)
            if focus or hot:
                p.fillRect(r.adjusted(-10, 0, 10, 0), look.alpha(look.GOLD, 0.13 if focus else 0.07))
                p.fillRect(QRectF(r.left() - 10, r.top(), 3, r.height()), look.GOLD)
            look.draw_text(p, row.title.upper(), look.ui(16, QFont.Weight.Bold, kern=3), look.GOLD, QRectF(r.left() + 4, r.top(), 200, r.height()))
            look.draw_text(p, row.label, look.body(19, True), look.QColor("white") if focus or hot else look.TEXT,
                           QRectF(r.left() + 220, r.top() + 4, r.width() - 300, 26), shadow=0.6)
            look.draw_text(p, row.note, look.body(12.5), look.DIM, QRectF(r.left() + 220, r.top() + 30, r.width() - 230, 18))
            if not row.activate:
                look.arrow(p, QPointF(r.right() - 50, r.center().y()), False,
                           look.QColor("white") if self.hover == id + (-1,) else look.GOLD, 7)
                look.arrow(p, QPointF(r.right() - 16, r.center().y()), True,
                           look.QColor("white") if self.hover == id + (1,) else look.GOLD, 7)
            else:
                look.arrow(p, QPointF(r.right() - 16, r.center().y()), True, look.GOLD_HI if focus or hot else look.GOLD_DIM, 7)
            if k + 1 < len(sec.rows):
                p.fillRect(QRectF(r.left(), r.bottom() + 3, r.width(), 1), look.alpha(look.GOLD_DIM, 0.3))
        look.button(p, self.sheet_done_rect(), "DONE", "plain", self.is_hot(("btn", "done")), self.pressed == ("btn", "done"),
                    self.is_focus(("btn", "done")))

    def paint_guide(self, p):
        """Keys and Buttons: every action, its two keyboard and mouse boxes and its two controller boxes."""
        p.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0, 178))
        g = self.GUIDE
        look.panel(p, g, lit=True, fill=0.95)
        look.draw_text(p, "KEYS AND BUTTONS", look.heavy(28, kern=7), look.GOLD, QRectF(g.left(), g.top() + 16, g.width(), 40),
                       Qt.AlignmentFlag.AlignHCenter, shadow=0.7)
        look.diamond_rule(p, g.left() + 60, g.right() - 60, g.top() + 64)
        cols = self.GUIDE_COLS
        y = g.top() + 80
        look.draw_text(p, "ACTION", look.ui(12.5, QFont.Weight.Bold, kern=3.5), look.GOLD, QRectF(g.left() + cols[0], y, 200, 18))
        look.draw_text(p, "KEYBOARD AND MOUSE", look.ui(12.5, QFont.Weight.Bold, kern=3.5), look.GOLD,
                       QRectF(g.left() + cols[1], y, 2 * self.BIND_W + 8, 18), Qt.AlignmentFlag.AlignHCenter)
        pad_head = "CONTROLLER" + ("  ·  CUSTOM" if self.binds.pad_custom else "")
        look.draw_text(p, pad_head, look.ui(12.5, QFont.Weight.Bold, kern=3.5), look.GOLD,
                       QRectF(g.left() + cols[3], y, 2 * self.BIND_W + 8, 18), Qt.AlignmentFlag.AlignHCenter)
        for i, (label, kkey, pkey) in enumerate(binds.ACTIONS):
            r = QRectF(g.left() + 22, g.top() + self.BIND_TOP + i * self.BIND_ROW, g.width() - 44, self.BIND_ROW)
            if i % 2 == 0:
                p.fillRect(r, QColor(255, 255, 255, 9))
            look.draw_text(p, label, look.body(15, True), look.TEXT, QRectF(g.left() + cols[0], r.top(), 200, self.BIND_ROW))
            for col, key, slots, show in (("k", kkey, self.binds.keys.get(kkey), binds.show_key),
                                          ("p", pkey, self.binds.pads.get(pkey), binds.show_pad)):
                for slot in range(binds.SLOTS):
                    br = self.bind_rect(col, i, slot)
                    if not key:
                        if slot == 0:
                            look.draw_text(p, "—", look.body(14), look.alpha(look.DIM, 0.5), br, Qt.AlignmentFlag.AlignHCenter)
                        continue
                    id = ("bind", f"{col}{i}.{slot}")
                    waiting = self.capture == (col, i, slot)
                    lit = waiting or self.is_focus(id) or self.is_hot(id)
                    p.fillRect(br, QColor(46, 38, 22, 235) if waiting else QColor(34, 28, 20, 220) if lit else QColor(10, 10, 12, 170))
                    p.setPen(QPen(look.RED if waiting else look.alpha(look.GOLD if lit else look.GOLD_DIM, 0.9), 1.4 if lit else 1))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(br.adjusted(0.5, 0.5, -0.5, -0.5))
                    if waiting:
                        text, color, font = ("Press a key…" if col == "k" else "Press a button…"), look.GOLD_HI, look.body(13.5, italic=True)
                    else:
                        text = show(slots[slot]) if slots else ""
                        color = look.QColor("white") if lit else look.TEXT
                        font = look.fitted(text or "—", lambda z: look.body(z), 14.5, br.width() - 12, 10)
                        if not text:
                            text, color = "—", look.alpha(look.DIM, 0.6)
                    look.draw_text(p, text, font, color, br, Qt.AlignmentFlag.AlignHCenter)
        foot = g.top() + self.BIND_TOP + len(binds.ACTIONS) * self.BIND_ROW + 8
        note = self.binds_note or ("Choose a box, then press the key, mouse button or controller button for it. Delete clears a "
                                   "box. Fixed: the mouse wheel changes weapon, F10 opens the game's options, the left stick "
                                   "moves and the right stick looks.")
        look.draw_text(p, note, look.body(13, italic=True), look.GOLD_HI if self.binds_note else look.DIM,
                       QRectF(g.left() + 44, foot, g.width() - 88, 40), Qt.AlignmentFlag.AlignHCenter, wrap=True)
        look.button(p, self.guide_defaults_rect(), "DEFAULTS", "plain", self.is_hot(("btn", "defaults")),
                    self.pressed == ("btn", "defaults"), self.is_focus(("btn", "defaults")))
        look.button(p, self.guide_done_rect(), "DONE", "plain", self.is_hot(("btn", "done")), self.pressed == ("btn", "done"),
                    self.is_focus(("btn", "done")))

    def paint_music(self, p):
        """The music switch: a speaker and ON or OFF, bottom left; M flips it."""
        if not self.music_shown():
            return
        r = self.MUSIC
        id = ("btn", "music")
        lit = self.is_hot(id) or (self.is_focus(id) and self.sheet < 0 and not self.guide)
        p.save()
        p.fillRect(r, QColor(36, 30, 20, 225) if lit else QColor(12, 12, 14, 200))
        p.setPen(QPen(look.alpha(look.GOLD if lit else look.GOLD_DIM, 0.95), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        on = self.music_on
        ink = look.GOLD_HI if on else look.DIM
        # a speaker: a box, a cone, and sound waves when on (a slash when off)
        x, cy = r.left() + 12, r.center().y()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawRect(QRectF(x, cy - 3.5, 4.5, 7))
        from PySide6.QtGui import QPolygonF
        p.drawPolygon(QPolygonF([QPointF(x + 4.5, cy - 3.5), QPointF(x + 10, cy - 8), QPointF(x + 10, cy + 8), QPointF(x + 4.5, cy + 3.5)]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if on:
            p.setPen(QPen(ink, 1.4))
            for k, rad in enumerate((4.5, 8.0)):
                p.drawArc(QRectF(x + 10 - rad, cy - rad, rad * 2, rad * 2), -50 * 16, 100 * 16)
        else:
            p.setPen(QPen(look.RED, 1.8))
            p.drawLine(QPointF(x + 13, cy - 5), QPointF(x + 21, cy + 5))
            p.drawLine(QPointF(x + 21, cy - 5), QPointF(x + 13, cy + 5))
        label = "MUSIC ON" if on else "MUSIC OFF"
        look.draw_text(p, label, look.ui(11.5, QFont.Weight.Bold, kern=2.5), look.QColor("white") if lit else (look.TEXT if on else look.DIM),
                       QRectF(r.left() + 36, r.top(), r.width() - 42, r.height()))
        p.restore()

    # connecting --------------------------------------------------------------------------
    def paint_connecting(self, p, t):
        tb = self.title_small
        tb.paint(p, 48, 30, t)
        c = QPointF(W / 2, 290)
        R = 140
        p.save()
        halo = look.QRadialGradient(c, R * 1.5)
        halo.setColorAt(0.6, look.alpha(look.GOLD, 0.10))
        halo.setColorAt(1, look.alpha(look.GOLD, 0))
        p.fillRect(QRectF(c.x() - R * 1.5, c.y() - R * 1.5, R * 3, R * 3), halo)
        path = look.QPainterPath()
        path.addEllipse(c, R, R)
        p.setClipPath(path)
        p.translate(c)
        p.rotate(math.degrees(t * 0.6))
        p.drawImage(QRectF(-R * 1.1, -R * 1.1, R * 2.2, R * 2.2), self.barrel_img)
        p.restore()
        p.setPen(QPen(look.GOLD, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, R, R)
        look.corner_frame(p, QRectF(c.x() - R - 14, c.y() - R - 14, 2 * R + 28, 2 * R + 28), look.GOLD_HI, 22, 2.5)
        dots = "." * (1 + int(t * 2) % 3)
        stage = "CHECKING THE SERVER" if getattr(self, "connect_stage", "") == "checking" else "OPENING THE ROOM" \
            if self.mode == "host" else "FINDING THE ROOM"
        look.draw_text(p, stage + dots, look.heavy(30, kern=6), look.GOLD, QRectF(0, 478, W, 40), Qt.AlignmentFlag.AlignHCenter, shadow=0.8)
        where = "your launcher (local network)" if self.lan_text else net.show_server(self.server_addr)
        look.draw_text(p, f"on {where}", look.body(16, italic=True), look.TEXT, QRectF(0, 518, W, 24), Qt.AlignmentFlag.AlignHCenter, shadow=0.6)
        look.button(p, QRectF(W / 2 - 90, 574, 180, 52), "CANCEL", "plain", self.is_hot(("btn", "cancel")),
                    self.pressed == ("btn", "cancel"), self.is_focus(("btn", "cancel")))

    # lobby -------------------------------------------------------------------------------
    def paint_lobby(self, p, t):
        lob = self.lobby
        host = lob["you"] == 0
        coop = bool(lob["config"].get("coop"))
        tb = self.title_small
        tb.paint_still(p, 48, 30 + (60 - tb.height) / 2)
        if self.lan_room:
            where = "LOCAL NETWORK ROOM  ·  YOUR LAUNCHER IS THE SERVER" if host else "LOCAL NETWORK ROOM"
        else:
            where = "ONLINE ROOM  ·  " + net.show_server(self.server_addr).upper()
        look.draw_text(p, where, look.ui(12.5, QFont.Weight.Bold, kern=3.5), look.GOLD, QRectF(50, 104, 580, 18), shadow=0.6)
        self.paint_invite(p, t)
        # the match
        rows = self.lobby_rows()
        what = "MISSION" if coop else "MATCH"
        look.draw_text(p, what if host else what + "  ·  THE HOST CHOOSES", look.ui(13, QFont.Weight.Bold, kern=5), look.GOLD,
                       QRectF(50, 146, 500, 18), shadow=0.6)
        box = QRectF(48, 170, 552, 466)
        look.panel(p, box, fill=0.72)
        for k, row in enumerate(rows):
            self.paint_lobby_row(p, self.lobby_row_rect(k), row, k + 1 < len(rows))
        if coop:
            mission = self.l_mission.value
            place = MISSION_PLACE.get(mission, "")
            y = self.lobby_row_rect(len(rows)).top() + 20
            look.draw_text(p, f"{self.l_mission.label.upper()}  ·  {place.upper()}", look.heavy(24, kern=4), look.TEXT,
                           QRectF(64, y, 520, 30), Qt.AlignmentFlag.AlignHCenter, shadow=0.6)
            look.draw_text(p, "Two to four players, all Bond. Anyone can complete an objective; when one goes down,"
                              " fire brings them back beside a partner.", look.body(13.5, italic=True), look.DIM,
                           QRectF(84, y + 36, 480, 60), Qt.AlignmentFlag.AlignHCenter, wrap=True)
        # the seats
        look.draw_text(p, "AGENTS", look.ui(13, QFont.Weight.Bold, kern=5), look.GOLD, QRectF(630, 146, 300, 18), shadow=0.6)
        for i in range(4):
            self.paint_seat(p, self.seat_rect(i), i, t)
        problem = self.start_problem()
        note = self.lobby_note or (problem if problem else ("Ready. Press Start when everyone is in." if host
                                                            else "Ready. Waiting for the host to start."))
        if lob["state"] != "lobby":
            note = "Match in progress."
        look.draw_text(p, note, look.body(15, True), look.GOLD if not problem and not self.lobby_note else look.TEXT,
                       QRectF(50, 650, 620, 56), shadow=0.7, wrap=True)
        look.diamond_rule(p, 692, 1072, 636)
        look.button(p, self.QUIT, "LEAVE", "plain", self.is_hot(("btn", "leave")), self.pressed == ("btn", "leave"),
                    self.is_focus(("btn", "leave")))
        if host:
            look.button(p, self.PLAY, "START MISSION" if coop else "START MATCH", "play", self.is_hot(("btn", "play")),
                        self.pressed == ("btn", "play"), self.is_focus(("btn", "play")), problem is None, look.barrel_icon, t)
        else:
            look.button(p, self.PLAY, "WAITING", "play", False, False, False, False, None, t)

    def paint_invite(self, p, t):
        r = self.INVITE
        lob = self.lobby
        host = lob["you"] == 0
        p.save()
        for i in range(6):
            p.fillRect(r.adjusted(-i + 5, -i + 8, i + 5, i + 8), QColor(0, 0, 0, 16))
        g = look.QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(238, 224, 186))
        g.setColorAt(1, look.MANILA)
        p.fillRect(r, g)
        p.setOpacity(0.16)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        p.drawTiledPixmap(r, self.dossier.paper)
        p.restore()
        p.setPen(QPen(look.MANILA_EDGE, 1))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        x = r.left() + 22
        if self.lan_room:
            head = "JOIN WITH THIS ADDRESS" if host else "THE HOST'S ADDRESS"
            big = self.lan_text.split(" or ")[0] if host else net.show_server(self.server_addr)
            sub = ("or " + self.lan_text.split(" or ")[1]) if host and " or " in self.lan_text else "Join a Game, then this address"
        else:
            head = "YOUR ROOM CODE" if host else "ROOM CODE"
            big = ge7server.show_code(lob["code"])
            sub = ("on this build's test server" if net.is_default(self.server_addr)
                   else f"@ {net.show_server(self.server_addr)}")
        look.draw_text(p, head, look.typed(11.5, True, kern=2.2), look.PAPER_DIM, QRectF(x, r.top() + 12, r.width() - 160, 16))
        size, kern = 46, 7.0
        while look.text_width(big, look.heavy(size, kern=kern)) > r.width() - 160 and size > 20:
            size, kern = size - 2, max(1.0, kern - 0.6)
        look.draw_text(p, big, look.heavy(size, kern=kern), look.PAPER_INK, QRectF(x, r.top() + 28, r.width() - 150, 54))
        look.draw_text(p, sub, look.typed(13, True), look.PAPER_DIM, QRectF(x, r.top() + 86, r.width() - 150, 20))
        self.dossier.stamp(p, QPointF(r.right() - 66, r.top() + 36), "OPEN" if lob["state"] == "lobby" else "IN PLAY", 8, 15)
        cr = self.copy_rect()
        hot, focus = self.is_hot(("btn", "copy")), self.is_focus(("btn", "copy"))
        p.fillRect(cr, QColor(40, 30, 18, 235) if hot or focus else QColor(30, 24, 16, 215))
        p.setPen(QPen(look.RED if focus else look.alpha(look.GOLD, 0.8), 1.2))
        p.drawRect(cr.adjusted(0.5, 0.5, -0.5, -0.5))
        copied = self.now() - self.copied_at < 1.6
        look.draw_text(p, "COPIED" if copied else "COPY", look.ui(13, QFont.Weight.Bold, kern=3), look.GOLD_HI, cr,
                       Qt.AlignmentFlag.AlignHCenter)

    def paint_lobby_row(self, p, r, row, rule):
        id = ("row", row.key)
        focus, hot = self.is_focus(id), self.is_hot(id)
        if (focus or hot) and not row.locked:
            p.fillRect(r.adjusted(-8, 0, 8, 0), look.alpha(look.GOLD, 0.13 if focus else 0.07))
            p.fillRect(QRectF(r.left() - 8, r.top(), 3, r.height()), look.GOLD)
        look.draw_text(p, row.title.upper(), look.ui(14, QFont.Weight.Bold, kern=2.5),
                       look.GOLD if not row.locked else look.GOLD_DIM, QRectF(r.left() + 4, r.top(), 170, r.height()))
        vr = QRectF(r.left() + 176, r.top(), r.width() - 250, r.height())
        fm_label = row.label
        look.draw_text(p, fm_label, look.body(17, True), look.QColor("white") if focus or hot else look.TEXT, vr, shadow=0.6)
        lw = look.text_width(fm_label, look.body(17, True))
        if row.note and lw + 20 < vr.width():
            look.draw_text(p, row.note, look.body(12.5), look.DIM, QRectF(vr.left() + lw + 14, r.top() + 1, vr.width() - lw - 14, r.height()))
        if not row.locked:
            look.arrow(p, QPointF(r.right() - 50, r.center().y()), False,
                       look.QColor("white") if self.hover == id + (-1,) else look.GOLD, 6)
            look.arrow(p, QPointF(r.right() - 18, r.center().y()), True,
                       look.QColor("white") if self.hover == id + (1,) else look.GOLD, 6)
        if rule:
            p.fillRect(QRectF(r.left(), r.bottom() + 1.5, r.width(), 1), look.alpha(look.GOLD_DIM, 0.28))

    def paint_seat(self, p, r, i, t):
        lob = self.lobby
        players = lob["players"]
        pl = players[i] if i < len(players) else None
        coop = bool(lob["config"].get("coop"))
        me = pl is not None and i == lob["you"]
        p.save()
        if pl is None:
            p.setOpacity(0.8)
        look.panel(p, r, lit=me, fill=0.70 if pl else 0.35)
        photo = QRectF(r.left() + 12, r.top() + 12, 80, 80)
        pix = None
        if pl:
            char = 0 if coop else pl.get("char", -1)          # a co-op mission: every player is Bond
            pix = self.photos.get(ge7photos.photo_for(char))
        if pix is not None:
            look.agent_photo(p, photo, pix, me)
        else:
            seat_colors = [QColor(150, 40, 36), QColor(40, 80, 150), QColor(40, 120, 60), QColor(150, 120, 30)]
            look.agent_silhouette(p, photo, QColor(10, 10, 12) if pl else QColor(30, 30, 34),
                                  seat_colors[i] if pl else QColor(40, 40, 44))
        p.setPen(QPen(look.alpha(look.GOLD if me else look.GOLD_DIM, 0.9), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(photo.adjusted(0.5, 0.5, -0.5, -0.5))
        x = photo.right() + 16
        tag = f"PLAYER {i + 1}" + ("  ·  HOST" if i == 0 else "") + ("  ·  YOU" if me else "")
        look.draw_text(p, tag, look.ui(12, QFont.Weight.Bold, kern=3), look.GOLD if pl else look.GOLD_DIM,
                       QRectF(x, r.top() + 12, r.width() - (x - r.left()) - 70, 16))
        if pl:
            look.draw_text(p, pl["name"], look.heavy(24, kern=1), look.QColor("white"), QRectF(x, r.top() + 30, r.width() - (x - r.left()) - 16, 32), shadow=0.6)
            who = "Bond" if coop else (CHARACTERS[pl["char"]] if 0 <= pl["char"] < len(CHARACTERS) else "Any character")
            hc = HANDICAPS[pl["handicap"]] if 0 <= pl.get("handicap", 5) < len(HANDICAPS) else "Normal"
            extra = "" if coop or hc == "Normal" else f"  ·  health {hc}"
            look.draw_text(p, who + extra, look.body(14), look.DIM, QRectF(x, r.top() + 64, r.width() - (x - r.left()) - 90, 20))
            ms = pl.get("ping")
            look.signal_bars(p, QRectF(r.right() - 64, r.top() + 14, 22, 14), ms)
            look.draw_text(p, "—" if ms is None else f"{ms} ms", look.ui(12, QFont.Weight.Bold, kern=1), look.DIM,
                           QRectF(r.right() - 120, r.top() + 64, 104, 20), Qt.AlignmentFlag.AlignRight)
        else:
            look.draw_text(p, "OPEN SEAT", look.heavy(20, kern=4), look.alpha(look.DIM, 0.7),
                           QRectF(x, r.top() + 34, r.width() - 120, 30))
            look.draw_text(p, "waiting for a player", look.body(13, italic=True),
                           look.alpha(look.DIM, 0.75), QRectF(x, r.top() + 64, 240, 18))
        p.restore()

    # footer ------------------------------------------------------------------------------
    def paint_footer(self, p):
        if self.view == "lobby":
            hints = ("Arrows choose  ·  Return changes  ·  P starts  ·  Esc leaves the room" if self.lobby and self.lobby["you"] == 0
                     else "Arrows choose  ·  Return changes  ·  Esc leaves the room")
        elif self.guide:
            hints = "Return chooses a box  ·  Delete clears it  ·  Esc cancels or closes"
        elif self.view == "connecting":
            hints = "Esc cancels"
        elif self.sheet >= 0:
            hints = "Arrows choose  ·  Left and Right change  ·  Esc closes"
        else:
            hints = "Click a card or a tile  ·  arrows move  ·  Return chooses  ·  P plays  ·  Esc quits"
        if self.pad.connected():
            hints += "   ·   Controller: A chooses, B back, hold View + Menu to quit"
        if self.music_shown():
            self.paint_music(p)
            hints += "  ·  M: music"
            hint_r = QRectF(self.MUSIC.right() + 16, 722, 700 - self.MUSIC.right() - 24, 22)
        else:
            hint_r = QRectF(50, 722, 640, 22)
        look.draw_text(p, hints, look.fitted(hints, lambda z: look.body(z), 13, hint_r.width(), 10.5),
                       look.alpha(look.DIM, 0.85), hint_r, shadow=0.6)
        ident = ((upd.installed(self.root) or "UPLINK").upper() + "  ·  "
                 + (build_identity(self.exe).upper() if self.exe.exists() else "NO GAME"))
        look.draw_text(p, ident, look.ui(10.5, QFont.Weight.Bold, kern=3.5), look.alpha(look.DIM, 0.7),
                       QRectF(700, 722, 372, 22), Qt.AlignmentFlag.AlignRight)


def dark_title_bar(window):
    try:
        import ctypes
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


def fit_scale(screen) -> float:
    """1, or smaller so the whole window and its title bar fit the screen (a 1080p display at 150% leaves
    about 1280 x 720 points). GE007_LAUNCHER_SCALE sets it, for tests."""
    forced = os.environ.get("GE007_LAUNCHER_SCALE")
    if forced:
        try:
            return max(0.5, min(1.0, float(forced)))
        except ValueError:
            pass
    if screen is None:
        return 1.0
    room = screen.availableGeometry()
    return max(0.5, min(1.0, (room.width() - 24) / W, (room.height() - 56) / H))


def remembered_file() -> Path:
    """Where Find Game remembers the game folder, outside any game folder: a small file in the user's config
    folder (~/Library/Preferences, %LOCALAPPDATA%, ~/.config), written only when a folder is chosen. Reading
    it creates nothing (unlike QSettings, which makes its registry key on Windows when read)."""
    from PySide6.QtCore import QStandardPaths
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericConfigLocation) or str(Path.home())
    return Path(base) / "GoldenEye Launcher" / "game-folder.txt"


def remembered_folder() -> str:
    try:
        return remembered_file().read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def remember_folder(folder: Path):
    path = remembered_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(folder) + "\n", encoding="utf-8")


def usual_places() -> list[Path]:
    home = Path.home()
    if IS_WIN:      # the installer's default (tools_pc/installer/ge007_setup.py)
        return [Path(os.environ.get("LOCALAPPDATA") or home) / "Programs" / "GoldenEye 007"]
    return [home / "Games" / "GoldenEye 007 Netplay", home / "Games" / "GoldenEye 007"]


def game_root() -> Path:
    """The game folder: beside the launcher (Windows: the same folder; macOS: GoldenEye Launcher.app sits in
    it, three folders above the frozen program), else the folder chosen with Find Game, else where installs
    usually are. A launcher with no game anywhere returns its own folder, and offers Find Game."""
    env = os.environ.get("GE007_DIR")
    if env:
        return Path(env)
    here = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else HERE
    for folder in (here, *list(here.parents)[:4]):
        if (folder / GAME_EXE).exists():
            return folder
    saved = remembered_folder()
    for folder in ([Path(saved)] if saved else []) + usual_places():
        if (folder / GAME_EXE).exists():
            return folder
    return here


def fake_lobby(view: LaunchView, want: str):
    """A room as the server would describe it, for rendering the lobby screens."""
    view.server_addr = ("myserver.example.org", 2360)
    view.lan_text = "192.168.1.20 or 10.0.0.5" if want == "lobby-lan" else ""
    view.lan_room = want in ("lobby-lan", "lobby-lan-guest")
    if want == "lobby-lan-guest":
        view.server_addr = ("192.168.1.20", 2360)
    coop = want == "lobby-coop"
    view.mode = "join" if want in ("lobby-guest", "lobby-lan-guest") else "host"
    players = [{"name": "Jamie", "char": 0, "handicap": 5, "ping": 12},
               {"name": "Sam", "char": 10, "handicap": 7, "ping": 48},
               {"name": "Alex", "char": -1, "handicap": 5, "ping": 141}]
    cfg = dict(ge7server.DEFAULT_CONFIG, coop=1 if coop else 0, mission=36 if coop else 33)
    view.lobby_message({"t": "lobby", "code": "K7QM4X", "you": 1 if want in ("lobby-guest", "lobby-lan-guest") else 0, "state": "lobby",
                        "result": None, "players": players, "config": cfg})


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("GoldenEye 007")
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Joshspeakman.GoldenEye007Launcher")
    except (AttributeError, OSError):
        pass
    shot = os.environ.get("GE007_LAUNCHER_SHOT")
    auto = os.environ.get("GE007_LAUNCHER_AUTO")
    fixed = float(os.environ.get("GE007_LAUNCHER_TIME", "1.1")) if shot and not auto else None
    view = LaunchView(game_root(), fixed)
    if shot and not auto:                               # tests: one screen as an image, then quit
        want = os.environ.get("GE007_LAUNCHER_VIEW", "main")
        if want.startswith("section:"):
            view.sheet = next((i for i, s in enumerate(view.sections) if s.title.lower() == want[8:].lower()), -1)
            if view.sheet >= 0:
                view.focus = ("row", view.sections[view.sheet].rows[0].key)
        elif want in ("host", "join", "solo"):
            view.choose_mode(want)
            view.focus = ("card", want)
        elif want == "host-server":
            view.choose_mode("host")
            view.server_row.text = "myserver.fly.dev"
            view.notes["server"] = ("myserver.fly.dev is ready: 38 ms there and back.", QColor(30, 110, 40))
            view.focus = ("btn", "check")
        elif want == "join-error":
            view.choose_mode("join")
            view.join_row.text = "K7Q-M4X @ myserver.fly.dev"
            view.notes["join"] = ("No server answers to the name myserver.fly.dev. Check the spelling.", look.STAMP)
            view.focus = ("row", "join")
        elif want == "connecting":
            view.choose_mode("host")
            view.view, view.connect_stage = "connecting", "checking"
            view.focus = ("btn", "cancel")
        elif want.startswith("lobby"):
            fake_lobby(view, want)
        elif want == "keys":
            view.sheet = 1
            view.open_guide()
        k = view.scale
        img = QPixmap(round(W * k * 2), round(H * k * 2))
        img.setDevicePixelRatio(2.0)
        img.fill(Qt.GlobalColor.black)
        painter = QPainter(img)
        painter.scale(k, k)
        view.paint(painter, k)
        painter.end()
        img.save(shot)
        return 0
    if auto:                                            # tests: host or join without a hand on the mouse
        kind, _, arg = auto.partition(":")
        view.choose_mode(kind)
        if kind == "host":
            view.where_row.select(arg or "lan")
        else:
            view.join_row.text = arg
        want = int(os.environ.get("GE007_LAUNCHER_AUTOSTART", "0"))
        state = {"played": False}

        def drive():
            if view.match:
                state["played"] = True
            elif state["played"] and not view.process:
                if shot:
                    view.grab().save(shot)
                view.leave_lobby()
                app.quit()
            elif (want and view.view == "lobby" and view.lobby and view.lobby["you"] == 0
                  and len(view.lobby["players"]) >= want and not view.start_problem()):
                view.start_pressed()

        QTimer.singleShot(300, view.play)
        driver = QTimer(view, interval=700)
        driver.timeout.connect(drive)
        driver.start()
    # quitting from the keyboard: Command-Q (the app menu's Quit) on macOS, Ctrl+Q elsewhere
    quit_action = QAction("Quit GoldenEye Launcher", view)
    quit_action.setShortcut(QKeySequence.StandardKey.Quit if IS_MAC else QKeySequence("Ctrl+Q"))
    quit_action.setMenuRole(QAction.MenuRole.QuitRole)
    quit_action.triggered.connect(view.close)
    view.addAction(quit_action)
    if IS_MAC:
        bar = QMenuBar()
        bar.addMenu("File").addAction(quit_action)
        view._menubar = bar
    # a stop request from outside (a test harness, a logout) closes the launcher as Quit does
    import signal
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: QTimer.singleShot(0, view.close if not view.process else app.quit))
    wake = QTimer(view, interval=250)          # lets Python run the handler while Qt waits for events
    wake.timeout.connect(lambda: None)
    wake.start()
    dark_title_bar(view)
    view.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
