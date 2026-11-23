"""GoldenEye 007 PC port launcher (Windows, PySide6).

One window in front of the game: start it, change its settings before it starts (they are written into
data/ge007.ini, the game's own settings file), and play multiplayer over a network, each player on their own PC
with a full screen to themselves:

* Host a Game, Online: opens a room on the match server and shows its room code.
* Host a Game, Local Network: runs the match server inside this launcher; friends join by this PC's address.
* Join a Game: a room code, or a host's address.

The lobby (who is in the room, the match options, Start) is this window; when the host starts the match every
launcher starts its game with the match's settings and the games talk to the server (port/src/netplay.c).

It sits next to the game: <folder>/ge007.x86_64.exe and <folder>/data.

Artwork: the banner shows the game's key art and logo from <folder>/art (hero.jpg, logo.png). When they are
missing the launcher downloads them once from the LaunchBox Games Database's image host; until then, or without
a connection, it draws its own banner. No artwork is kept in this repository or frozen into the launcher.
"""
from __future__ import annotations

import hashlib
import shutil
import json
import math
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetricsF, QGuiApplication, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtNetwork import QAbstractSocket, QTcpSocket
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

HERE = Path(__file__).resolve().parent
for extra in (HERE, HERE.parent / "netplay"):
    if (extra / "ge7server.py").exists() and str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
import ge7server  # noqa: E402

IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"
# The game program beside the launcher (macOS: the arm64 build; the launcher app sits in the same folder).
GAME_EXE = "ge007.x86_64.exe" if IS_WIN else ("ge007.aarch64" if IS_MAC else "ge007.x86_64")
US_ROM_SHA1 = "abe01e4aeb033b6c0836819f549c791b26cfde83"     # GoldenEye 007 (US), the version rooms play
# GoldenEye 007 (Nintendo 64) in the LaunchBox Games Database: the fanart background and the clear logo
ART_SOURCE = "https://images.launchbox-app.com/"
ART_FILES = {"hero.jpg": "7014bc12-d7bb-4d65-827f-df4dd0de5618.jpg",
             "logo.png": "f085e96a-f102-4ae1-aa32-90e34cf5c210.png"}
ART_FACE = (0.365, 0.083, 0.656, 0.602)       # the square of the hero image used for the window icon
ART_BANNER = (0.016, 0.055, 0.80)           # the banner's cut of the hero image: left, top, width (fractions)
DEFAULT_RELAY = "myserver.example.org:2360"
LAN_PORT = 2360
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0

GOLD = QColor.fromRgbF(0.87, 0.70, 0.32)
GOLD_DIM = QColor.fromRgbF(0.47, 0.37, 0.16)
TEXT = QColor.fromRgbF(0.93, 0.92, 0.88)
DIM = QColor.fromRgbF(0.62, 0.61, 0.57)
RED = QColor.fromRgbF(0.80, 0.16, 0.13)
GOOD = QColor.fromRgbF(0.45, 0.78, 0.47)
INK = QColor.fromRgbF(0.035, 0.037, 0.043)

STAGES = [(1, "Temple", 4), (2, "Complex", 4), (3, "Caves", 4), (4, "Library", 4), (5, "Basement", 4), (6, "Stack", 4),
          (7, "Facility", 4), (8, "Bunker", 3), (9, "Archives", 3), (10, "Caverns", 3), (11, "Egyptian", 2)]
SCENARIOS = [(0, "Normal", "Everyone for themselves", 2, 4),
             (1, "You Only Live Twice", "Two lives each", 2, 4),
             (2, "The Living Daylights", "Flag tag: hold the flag longest", 2, 4),
             (3, "The Man With the Golden Gun", "One golden gun, one-shot kills", 2, 4),
             (4, "Licence to Kill", "Every hit kills", 2, 4),
             (5, "Team: 2 vs 2", "Four players", 4, 4),
             (6, "Team: 3 vs 1", "Four players", 4, 4),
             (7, "Team: 2 vs 1", "Three players", 3, 3)]
LENGTHS = ["Unlimited", "5 Minutes", "10 Minutes", "20 Minutes", "First to 5 Points", "First to 10 Points",
           "First to 20 Points"]
WEAPONS = ["Slappers Only!", "Pistols", "Throwing Knives", "Automatics", "Power Weapons", "Sniper Rifles", "Grenades",
           "Remote Mines", "Grenade Launchers", "Timed Mines", "Proximity Mines", "Rockets", "Lasers", "Golden Gun"]
AIMS = ["Sight Off, Auto-Aim Off", "Sight On, Auto-Aim Off", "Sight Off, Auto-Aim On", "Sight On, Auto-Aim On"]
ASPECTS = ["4:3", "16:10", "16:9", "21:9"]
MISSIONS = [(33, "Dam"), (34, "Facility"), (35, "Runway"), (36, "Surface"), (9, "Bunker"), (20, "Silo"), (26, "Frigate"),
            (43, "Surface 2"), (27, "Bunker 2"), (22, "Statue"), (24, "Archives"), (29, "Streets"), (30, "Depot"),
            (25, "Train"), (37, "Jungle"), (23, "Control"), (39, "Caverns"), (41, "Cradle"), (28, "Aztec"),
            (32, "Egyptian")]
DIFFICULTIES = ["Agent", "Secret Agent", "00 Agent"]
CHARACTERS = ["Bond", "Natalya", "Trevelyan", "Xenia", "Ourumov", "Boris", "Valentin", "Mishkin", "May Day", "Jaws",
              "Oddjob", "Baron Samedi", "Russian Soldier", "Russian Infantry", "Scientist", "Scientist (F)",
              "Russian Commandant", "Janus Marine", "Naval Officer", "Helicopter Pilot", "St. Petersburg Guard",
              "Civilian (F)", "Civilian", "Civilian 2", "Civilian 3", "Siberian Guard", "Arctic Commando",
              "Siberian Guard 2", "Siberian Special Forces", "Jungle Commando", "Janus Special Forces",
              "Moonraker Elite", "Moonraker Elite (F)"]
HANDICAPS = ["-10", "-8", "-6", "-4", "-2", "Normal", "+2", "+4", "+6", "+8", "+10"]


def din(size: float) -> QFont:
    if IS_MAC:                                  # macOS has no Bahnschrift: its closest condensed face
        f = QFont("Avenir Next Condensed")
        f.setWeight(QFont.Weight.DemiBold)
    else:
        f = QFont("Bahnschrift SemiBold Condensed")
    f.setPixelSize(round(size))
    return f


def body(size: float, bold: bool = False) -> QFont:
    if IS_MAC:
        f = QFont("Avenir Next Condensed")
        f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Medium)
    else:
        f = QFont("Bahnschrift SemiBold SemiConden" if bold else "Bahnschrift SemiCondensed")
    f.setPixelSize(round(size))
    return f


def with_alpha(c: QColor, a: float) -> QColor:
    c = QColor(c)
    c.setAlphaF(a)
    return c


def build_identity(exe: Path) -> str:
    """What the room compares between players: the game-code identity packaging wrote beside the program
    (tools_pc/netplay/buildid.py: the same on Windows and macOS builds of the same code), else the program's
    own hash (installs made before that file existed)."""
    try:
        text = (exe.parent / "netplay-build.txt").read_text(encoding="ascii", errors="replace").strip()[:32]
    except OSError:
        text = ""
    return text or sha16(exe)


def sha16(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def lan_addresses() -> list[str]:
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))            # no packet is sent; this only picks the outgoing interface
        found.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith("127."):
                found.append(ip)
    except OSError:
        pass
    return found


# --------------------------------------------------------------------------- the game's ini

class Ini:
    """data/ge007.ini, edited in place: only the keys the launcher changes are touched."""

    def __init__(self, path: Path):
        self.path = path
        self.lines = []
        self.reload()

    def reload(self):
        try:
            self.lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            self.lines = []

    def _find(self, section, key):
        inside = False
        last = None
        for i, line in enumerate(self.lines):
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                inside = s[1:-1].lower() == section.lower()
                if inside:
                    last = i
            elif inside:
                if s and not s.startswith("#"):
                    last = i
                    if s.split("=", 1)[0].strip().lower() == key.lower():
                        return i, last
        return None, last

    def get(self, section, key, default=""):
        i, _ = self._find(section, key)
        return self.lines[i].split("=", 1)[1].strip() if i is not None and "=" in self.lines[i] else default

    def get_int(self, section, key, default=0):
        try:
            return int(float(self.get(section, key, str(default))))
        except ValueError:
            return default

    def set(self, section, key, value):
        i, last = self._find(section, key)
        text = f"{key} = {value}"
        if i is not None:
            self.lines[i] = text
        elif last is not None:
            self.lines.insert(last + 1, text)
        else:
            self.lines += ["", f"[{section}]", text]

    def save(self):
        tmp = self.path.with_suffix(".ini.tmp")
        tmp.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)


# --------------------------------------------------------------------------- rows

class Row:
    """A setting with a list of choices: (value, label, note)."""

    def __init__(self, title, choices, index=0, activate=None, locked=False):
        self.title, self.choices, self.activate, self.locked = title, choices, activate, locked
        self.index = min(max(index, 0), len(choices) - 1)
        self.text = None

    @property
    def value(self):
        return self.choices[self.index][0]

    @property
    def label(self):
        return self.choices[self.index][1]

    @property
    def note(self):
        return self.choices[self.index][2]

    def select(self, value):
        for i, c in enumerate(self.choices):
            if c[0] == value:
                self.index = i
                return


class TextRow(Row):
    """A typed value."""

    def __init__(self, title, text, note, limit=24, upper=False):
        super().__init__(title, [("", "", note)])
        self.text, self.limit, self.upper = text, limit, upper

    @property
    def label(self):
        return self.text


class Section:
    def __init__(self, title, rows=(), activate=None, summary=None):
        self.title, self.rows, self.activate, self.summary = title, list(rows), activate, summary


def nearest(choices, value):
    """index of the choice whose value is closest to `value`"""
    return min(range(len(choices)), key=lambda i: abs(choices[i][0] - value))


# --------------------------------------------------------------------------- the lobby connection

class LobbyLink:
    """The launcher's connection to a match server: one JSON object per line each way."""

    def __init__(self, owner):
        self.owner = owner
        self.sock = QTcpSocket(owner)
        self.sock.setSocketOption(QAbstractSocket.SocketOption.LowDelayOption, 1)
        self.sock.connected.connect(self._connected)
        self.sock.readyRead.connect(self._read)
        self.sock.disconnected.connect(lambda: self.owner.lobby_closed("The connection to the server was lost."))
        self.sock.errorOccurred.connect(self._error)
        self.buf = b""
        self.first = None
        self.open = False

    def connect_to(self, host, port, first):
        self.first = first
        self.sock.connectToHost(host, port)

    def _connected(self):
        self.open = True
        self.sock.write(ge7server.LOBBY_HELLO)
        self.send(self.first)

    def _error(self, _code):
        if not self.open:
            self.owner.lobby_closed("Couldn't reach the server: " + self.sock.errorString())

    def send(self, msg):
        if self.sock.state() == QAbstractSocket.SocketState.ConnectedState:
            self.sock.write((json.dumps(msg, separators=(",", ":")) + "\n").encode())
            self.sock.flush()

    def _read(self):
        self.buf += bytes(self.sock.readAll())
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("t") == "ping":
                self.send({"t": "pong", "id": msg.get("id")})
            else:
                self.owner.lobby_message(msg)

    def close(self):
        try:
            self.sock.disconnected.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.send({"t": "leave"})
        self.sock.disconnectFromHost()
        self.sock.deleteLater()


# --------------------------------------------------------------------------- the window

class LaunchView(QWidget):
    W, H, BANNER, TOP_Y = 780, 880, 184, 204

    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.exe = root / GAME_EXE
        self.data = root / "data"
        self.ini = Ini(self.data / "ge007.ini")
        self.prefs_path = self.data / "launcher.json"
        self.prefs = self._read_prefs()
        self.process = None
        self.log_handle = None
        self.focus, self.hover, self.pressed, self.open = 0, None, None, -1
        self.editing = None                 # the TextRow being typed into
        self.caret_on = True
        self.note = ""
        self.view = "main"                  # main | connecting | lobby
        self.link = None
        self.stop_server = None
        self.lobby = None                   # the server's last lobby message
        self.lobby_note = ""
        self.match = None                   # the start message of the match being played
        self.lan_text = ""
        self.art_dir = root / "art"
        self.hero = self.logo = None
        self.art_state = "idle"             # idle | fetching | ready (set by the download thread) | done
        self.load_art()
        if not (self.hero and self.logo) and not os.environ.get("GE007_LAUNCHER_NO_ART_FETCH"):
            self.fetch_art()

        p = self.prefs
        self.mode_row = Row("Play", [("solo", "Single Player", "The campaign and split-screen multiplayer"),
                                     ("host", "Host a Game", "Multiplayer over a network: open a room for friends"),
                                     ("join", "Join a Game", "Multiplayer over a network: enter a friend's room")],
                            {"solo": 0, "host": 1, "join": 2}.get(p.get("mode", "solo"), 0))
        self.where_row = Row("Room", [("online", "Online", "Friends join with a room code, from anywhere"),
                                      ("lan", "Local Network", "Friends in the same house join by this PC's address")],
                             1 if p.get("where") == "lan" else 0)
        self.join_row = TextRow("Join", p.get("join", ""), "Type the host's room code, or their address", 40)
        self.name_row = TextRow("Your Name", p.get("name") or os.environ.get("USERNAME", "Player")[:16],
                                "Shown to the other players", 16)
        self._build_settings()
        self.refresh_ready()

        self.setWindowTitle("GoldenEye 007")
        self.setFixedSize(self.W, self.H)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setWindowIcon(self._icon())
        self.watch = QTimer(self)
        self.watch.setInterval(500)
        self.watch.timeout.connect(self.check_game)
        self.blink = QTimer(self)
        self.blink.setInterval(530)
        self.blink.timeout.connect(self._blink)
        self.blink.start()

    # ------------------------------------------------------------ settings (data/ge007.ini)
    def _build_settings(self):
        ini = self.ini
        fs = ini.get_int("Video", "Fullscreen", 0)
        fsmode = ini.get_int("Video", "FullscreenMode", 0)
        self.screen_row = Row("Screen", [("window", "Window", "A window of the size below"),
                                         ("borderless", "Fullscreen", "Your display's resolution, borderless"),
                                         ("exclusive", "Exclusive Fullscreen", "Takes over the display")],
                              0 if not fs else (2 if fsmode else 1))
        w, h = ini.get_int("Window", "Width", 1280), ini.get_int("Window", "Height", 720)
        sizes = [(1280, 720), (1600, 900), (1920, 1080), (2560, 1440), (1280, 960), (1632, 1224)]
        if (w, h) not in sizes:
            sizes.append((w, h))
        self.size_row = Row("Window Size", [(s, f"{s[0]} × {s[1]}", "Windowed play") for s in sizes], sizes.index((w, h)))
        self.vsync_row = Row("VSync", [(1, "On", "No tearing"), (0, "Off", "Lowest latency; may tear")],
                             0 if ini.get_int("Video", "VSync", 1) else 1)
        caps = [(-1, "Auto", "Matches your display"), (30, "30 FPS", ""), (60, "60 FPS", "The original's rate"),
                (90, "90 FPS", "Smoothed between game frames"), (120, "120 FPS", "Smoothed between game frames"),
                (144, "144 FPS", "Smoothed between game frames"), (165, "165 FPS", "Smoothed between game frames"),
                (240, "240 FPS", "Smoothed between game frames")]
        cap = ini.get_int("Video", "FpsCap", -1)
        self.cap_row = Row("Frame Rate", caps, next((i for i, c in enumerate(caps) if c[0] == cap), 0))
        aa = [(1, "Off", ""), (2, "2×", ""), (4, "4×", ""), (8, "8×", ""), (16, "16×", "")]
        self.aa_row = Row("Anti-Aliasing", [(v, l, "Smooths edges") for v, l, _ in aa], nearest(aa, ini.get_int("Video", "MSAA", 2)))
        fov = [(v, f"{v}%", "100% is the original view") for v in range(80, 135, 5)]
        self.fov_row = Row("Field of View", fov, nearest(fov, ini.get_int("Video", "FovScale", 100)))
        hud = [(v, f"{v}%", "Size of the on-screen displays") for v in (75, 85, 100, 115, 130, 150)]
        self.hud_row = Row("HUD Size", hud, nearest(hud, ini.get_int("Game", "HudScale", 100)))
        display = Section("Display", [self.screen_row, self.size_row, self.vsync_row, self.cap_row, self.aa_row,
                                      self.fov_row, self.hud_row],
                          summary=lambda: (self.screen_row.label if self.screen_row.value != "window" else self.size_row.label)
                          + f" · {self.cap_row.label} · AA {self.aa_row.label}")

        onoff = lambda on, a="On", b="Off": 0 if on else 1   # noqa: E731
        self.invpad_row = Row("Invert Look", [(1, "On", "Controller: push up to look down"), (0, "Off", "Controller: push up to look up")],
                              onoff(ini.get_int("Input", "PadLookInvertY", 0)))
        self.invmouse_row = Row("Invert Mouse", [(1, "On", "Mouse: push forward to look down"), (0, "Off", "Mouse: push forward to look up")],
                                onoff(ini.get_int("Input", "MouseInvertY", 0)))
        sens = [(v, f"{v}%", "Mouse look speed") for v in range(40, 310, 10)]
        self.msens_row = Row("Mouse Speed", sens, nearest(sens, ini.get_int("Input", "MouseSensitivity", 100)))
        psens = [(v, f"{v}%", "Controller look speed") for v in range(50, 210, 10)]
        self.psens_row = Row("Stick Speed", psens, nearest(psens, ini.get_int("Input", "PadLookSensX", 100)))
        self.crouch_row = Row("Crouch", [(1, "Toggle", "Press to crouch, press again to stand"), (0, "Hold", "Crouch while held")],
                              0 if ini.get_int("Input", "CrouchMode", 1) else 1)
        self.scheme_row = Row("Controls", [(0, "Modern", "Two sticks, or keyboard and mouse"),
                                           (1, "Original", "The N64's own control styles (network games use Modern)")],
                              1 if ini.get_int("Input", "ControlScheme", 0) else 0)
        controls = Section("Controls", [self.invpad_row, self.invmouse_row, self.msens_row, self.psens_row, self.crouch_row,
                                        self.scheme_row],
                           summary=lambda: f"Invert {self.invpad_row.label} · Mouse {self.msens_row.label} · {self.scheme_row.label}")

        vol = [(v, f"{v}%", "Overall volume") for v in range(0, 110, 10)]
        self.vol_row = Row("Volume", vol, nearest(vol, ini.get_int("Audio", "MasterVolume", 100)))
        self.intro_row = Row("Intro", [(0, "Play", "The opening logos and gun barrel"), (1, "Skip", "Straight to the menu")],
                             1 if ini.get_int("Game", "SkipIntro", 0) else 0)
        self.fps_row = Row("FPS Counter", [(0, "Off", ""), (1, "On", "Shown in a corner")], 1 if ini.get_int("Video", "DisplayFPS", 0) else 0)
        game = Section("Game", [self.vol_row, self.intro_row, self.fps_row],
                       summary=lambda: f"Volume {self.vol_row.label} · Intro {self.intro_row.label.lower()}")
        files = Section("Files", [Row("Game Folder", [("", "Open in Explorer", "The game, its settings and saves")], activate=self.open_files),
                                  Row("Last Log", [("", "Open", "What the game wrote the last time it ran")], activate=self.open_log),
                                  TextRow("Server", self.prefs.get("relay", DEFAULT_RELAY), "The online match server (address:port)", 60)],
                        summary=lambda: "Settings · Saves · Log")
        self.relay_row = files.rows[2]
        self.sections = [display, controls, game, files]
        self._as_read = {id(r): r.index for sec in self.sections for r in sec.rows}   # what the ini said

    def write_settings(self):
        """Write the rows the player changed into the ini; everything else in it is left as it is."""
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
        ini.save()
        self._as_read = {id(r): r.index for sec in self.sections for r in sec.rows}

    # ------------------------------------------------------------ preferences
    def _read_prefs(self):
        try:
            return json.loads(self.prefs_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_prefs(self):
        self.prefs.update(mode=self.mode_row.value, where=self.where_row.value, join=self.join_row.text.strip(),
                          name=self.name_row.text.strip(), relay=self.relay_row.text.strip() or DEFAULT_RELAY)
        try:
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
        """Download the missing artwork once, on a background thread; failures leave the drawn banner."""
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

    def _icon(self):
        if self.hero:
            w, h = self.hero.width(), self.hero.height()
            face = self.hero.copy(round(ART_FACE[0] * w), round(ART_FACE[1] * h),
                                  round((ART_FACE[2] - ART_FACE[0]) * w), round((ART_FACE[3] - ART_FACE[1]) * h))
            return QIcon(face.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                     Qt.TransformationMode.SmoothTransformation))
        pix = QPixmap(128, 128)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(INK)
        p.setPen(QPen(GOLD, 6))
        p.drawEllipse(QRectF(8, 8, 112, 112))
        p.setPen(QPen(GOLD, 5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(38, 38, 52, 52))
        p.setBrush(GOLD)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(56, 56, 16, 16))
        p.end()
        return QIcon(pix)

    def refresh_ready(self):
        missing = [n for n in ((GAME_EXE, "SDL2.dll") if IS_WIN else (GAME_EXE,)) if not (self.root / n).exists()]
        no_rom = not list(self.data.glob("*.z64"))
        if no_rom and not IS_MAC:
            missing.append("the game file (data/*.z64)")
        self.play_enabled = not missing
        if no_rom and IS_MAC and not missing:
            self.note = "Press Play and choose your GoldenEye 007 (US) game file (.z64): it is copied into this folder once."
        elif missing:
            self.note = "Missing " + ", ".join(missing) + ". Put the launcher in the game's folder."
        elif self.mode_row.value == "solo":
            self.note = "F10 in the game opens every setting. Changes made here are saved when you press Play."
        elif self.mode_row.value == "host":
            self.note = "Each player uses their own PC and sees only their own view, full screen."
        else:
            self.note = "Ask the host for their room code (online) or their address (same network)."

    # ------------------------------------------------------------ rows and geometry
    @property
    def top(self):
        mode = self.mode_row.value
        if mode == "host":
            return [self.mode_row, self.where_row, self.name_row]
        if mode == "join":
            return [self.mode_row, self.join_row, self.name_row]
        return [self.mode_row, self.screen_row, self.invpad_row]

    @property
    def rows(self):
        if self.view == "lobby":
            return self.lobby_rows()
        return self.sections[self.open].rows if self.open >= 0 else self.top

    @property
    def items(self):
        if self.view == "lobby":
            return len(self.rows)
        return len(self.rows) + (0 if self.open >= 0 else len(self.sections))

    ROW_H, ROW_GAP = 56, 8

    def fly_rect(self):
        n = len(self.sections[self.open].rows) if self.open >= 0 else 0
        h = min(max(96 + (self.ROW_H + self.ROW_GAP) * n, 280), self.H - 150)
        return QRectF(40, self.H - 104 - h, self.W - 80, h)

    def row_rect(self, k):
        if self.view == "lobby":
            pitch = 36 if len(self.lobby_rows()) <= 9 else 33
            return QRectF(70, self.TOP_Y + 220 + pitch * k, self.W - 140, pitch - 3)
        y = self.fly_rect().top() + 70 if self.open >= 0 else self.TOP_Y + 14
        return QRectF(70, y + (self.ROW_H + self.ROW_GAP) * k, self.W - 140, self.ROW_H)

    def arrow_rect(self, k, right):
        r = self.row_rect(k)
        return QRectF(r.right() - 34 if right else r.right() - 66, r.center().y() - 15, 30, 30)

    def value_rect(self, k):
        r = self.row_rect(k)
        return QRectF(r.left() + 200, r.top(), r.width() - 280, r.height())

    def section_rect(self, i):
        w, g = 306, 28
        x0 = (self.W - (2 * w + g)) / 2
        return QRectF(x0 + (i % 2) * (w + g), self.TOP_Y + 14 + (self.ROW_H + self.ROW_GAP) * 3 + 26 + (i // 2) * 96, w, 62)

    def play_rect(self):
        return QRectF(self.W / 2 + 12, self.H - 82, 250, 54)

    def quit_rect(self):
        return QRectF(self.W / 2 - 262, self.H - 82, 250, 54)

    def hit(self, p: QPointF):
        if self.view == "connecting":
            return ("back",) if self.quit_rect().contains(p) else None
        if self.play_rect().contains(p):
            return ("play",)
        if self.quit_rect().contains(p):
            return ("back",) if (self.open >= 0 or self.view == "lobby") else ("quit",)
        if self.view == "main" and self.open < 0:
            for i in range(len(self.sections)):
                if self.section_rect(i).contains(p):
                    return ("section", i)
        for k, row in enumerate(self.rows):
            if row.locked:
                continue
            if isinstance(row, TextRow) or row.activate:
                if self.row_rect(k).contains(p):
                    return ("row", k, 0)
                continue
            if self.arrow_rect(k, False).contains(p):
                return ("row", k, -1)
            if self.arrow_rect(k, True).contains(p):
                return ("row", k, 1)
            if self.value_rect(k).contains(p):
                return ("row", k, 1)
        if self.open >= 0 and not self.fly_rect().contains(p):
            return ("back",)
        return None

    # ------------------------------------------------------------ input
    def mouseMoveEvent(self, e):
        h = self.hit(e.position())
        if h != self.hover:
            self.hover = h
            self.update()

    def mousePressEvent(self, e):
        self.pressed = self.hit(e.position())
        self.update()

    def mouseReleaseEvent(self, e):
        h, p = self.hit(e.position()), self.pressed
        self.pressed = None
        self.update()
        if h != p or h is None:
            self.stop_editing()
            return
        if h[0] != "row" or self.rows[h[1]] is not self.editing:
            self.stop_editing()
        if h[0] == "play":
            self.play()
        elif h[0] == "quit":
            self.close()
        elif h[0] == "back":
            self.back()
        elif h[0] == "section":
            self.open_section(h[1])
        else:
            k = h[1]
            self.focus = k
            row = self.rows[k]
            if isinstance(row, TextRow):
                self.editing = row
                self.caret_on = True
            elif row.activate:
                row.activate()
            else:
                self.step(k, h[2] or 1)
        self.update()

    def keyPressEvent(self, e):
        key = e.key()
        if self.editing is not None:
            row = self.editing
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape, Qt.Key.Key_Tab, Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.stop_editing()
                if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    self.keyPressEvent(e)
            elif key == Qt.Key.Key_Backspace:
                row.text = row.text[:-1]
            elif key == Qt.Key.Key_V and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                clip = QGuiApplication.clipboard().text().strip().splitlines()
                if clip:
                    row.text = (row.text + clip[0])[:row.limit]
            elif e.text() and e.text().isprintable():
                row.text = (row.text + e.text())[:row.limit]
            self.caret_on = True
            self.update()
            return
        n, rc = max(self.items, 1), len(self.rows)
        if self.view == "connecting":
            if key == Qt.Key.Key_Escape:
                self.back()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.focus >= rc:
                self.open_section(self.focus - rc)
                return
            row = self.rows[self.focus] if rc else None
            if isinstance(row, TextRow) and not row.locked:
                self.editing = row
            elif row is not None and row.activate:
                row.activate()
            elif self.open >= 0:
                self.back()
            else:
                self.play()
        elif key == Qt.Key.Key_Escape:
            if self.open >= 0 or self.view == "lobby":
                self.back()
            else:
                self.close()
        elif key == Qt.Key.Key_Up:
            self.focus = (self.focus + n - 1) % n
        elif key == Qt.Key.Key_Down:
            self.focus = (self.focus + 1) % n
        elif key == Qt.Key.Key_Left:
            self.step(self.focus, -1)
        elif key == Qt.Key.Key_Right:
            self.step(self.focus, 1)
        else:
            super().keyPressEvent(e)
            return
        self.update()

    def stop_editing(self):
        if self.editing is None:
            return
        row, self.editing = self.editing, None
        row.text = row.text.strip()
        if row is self.name_row and self.link and self.view == "lobby":
            self.link.send({"t": "me", "name": row.text or "Player"})
        self.update()

    def _blink(self):
        if self.art_state == "ready":       # the download thread finished: show what it brought
            self.art_state = "done"
            self.load_art()
            self.setWindowIcon(self._icon())
            self.update()
        if self.editing is not None:
            self.caret_on = not self.caret_on
            self.update()
        elif self.view == "connecting":
            self.update()

    def step(self, k, d):
        if k >= len(self.rows):
            if self.view == "main":
                self.focus = (self.focus + d + self.items) % self.items
            return
        row = self.rows[k]
        if row.locked or isinstance(row, TextRow):
            return
        if row.activate:
            row.activate()
            return
        row.index = (row.index + d) % len(row.choices)
        if row is self.mode_row:
            self.refresh_ready()
        if self.view == "lobby":
            self.lobby_row_changed(row)

    def open_section(self, i):
        s = self.sections[i]
        self.focus = len(self.top) + i
        if s.activate:
            s.activate()
            return
        self.open, self.focus, self.hover = i, 0, None
        self.update()

    def back(self):
        self.stop_editing()
        if self.view in ("lobby", "connecting"):
            self.leave_lobby()
        elif self.open >= 0:
            self.focus = len(self.top) + self.open
            self.open = -1
            self.hover = None
        self.update()

    # ------------------------------------------------------------ actions
    def open_files(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.root)))

    def open_log(self):
        log = self.data / "ge007.log"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log if log.exists() else self.data)))

    def play(self):
        if self.view == "lobby":
            self.start_pressed()
            return
        if not self.play_enabled or self.process or self.view != "main":
            return
        if IS_MAC and not list(self.data.glob("*.z64")) and not self.choose_rom():
            return
        self.stop_editing()
        self.open = -1
        self._save_prefs()
        try:
            self.write_settings()
        except OSError as e:
            QMessageBox.critical(self, "GoldenEye 007", f"Couldn't save the settings: {e}")
            return
        mode = self.mode_row.value
        if mode == "solo":
            self.start_game({})
        elif mode == "host":
            self.host_game()
        else:
            self.join_game()

    def game_environment(self, extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GE_")}
        env.update(extra)
        for pair in os.environ.get("GE007_LAUNCHER_GAMEENV", "").split(";"):     # development: extra settings for the game
            k, eq, v = pair.partition("=")
            if eq:
                env[k] = v
        return env

    def choose_rom(self) -> bool:
        """macOS has no installer step that copies the game file in: ask for it once, check it is the US
        version (the one rooms play), copy it into data/."""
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
        except OSError as e:
            QMessageBox.critical(self, "GoldenEye 007", f"Couldn't copy the game file: {e}")
            return False
        self.refresh_ready()
        self.update()
        return True

    def start_game(self, extra, args=()):
        try:
            self.log_handle = open(self.data / "ge007.log", "w", encoding="utf-8", errors="replace")
            self.process = subprocess.Popen([str(self.exe), *args], cwd=str(self.root), env=self.game_environment(extra),
                                            stdin=subprocess.DEVNULL, stdout=self.log_handle, stderr=subprocess.STDOUT,
                                            creationflags=CREATE_NO_WINDOW)
        except OSError as e:
            self.process = None
            if self.log_handle:
                self.log_handle.close()
                self.log_handle = None
            QMessageBox.critical(self, "GoldenEye 007", f"Couldn't start the game: {e}")
            return False
        self.started = time.time()
        self.hide()
        self.watch.start()
        return True

    def check_game(self):
        if self.process and self.process.poll() is None:
            return
        self.watch.stop()
        code = self.process.returncode if self.process else 0
        self.process = None
        if self.log_handle:
            self.log_handle.close()
            self.log_handle = None
        was_match, self.match = self.match, None
        self.ini.reload()
        self._build_settings()              # the game may have changed its own settings (F10)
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
        elif code not in (0, None) and time.time() - self.started < 600:
            QMessageBox.warning(self, "GoldenEye 007 stopped unexpectedly",
                                "Open Files, Last Log to see what the game wrote before it stopped.")
        self.update()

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
        e.accept()

    # ------------------------------------------------------------ hosting and joining
    def identity(self):
        rom = next(iter(sorted(self.data.glob("*.z64"))))
        return {"name": self.name_row.text.strip() or "Player", "build": build_identity(self.exe), "rom": sha16(rom)}

    def relay(self):
        text = self.relay_row.text.strip() or DEFAULT_RELAY
        host, _, port = text.rpartition(":")
        return (host, int(port)) if host and port.isdigit() else (text, LAN_PORT)

    def host_game(self):
        first = {"t": "host", **self.identity()}
        if self.where_row.value == "lan":
            try:
                port, self.stop_server = ge7server.run_in_thread(LAN_PORT, "0.0.0.0", single=True)
            except OSError as e:
                QMessageBox.critical(self, "GoldenEye 007", f"Couldn't open port {LAN_PORT} on this PC: {e}")
                return
            addrs = lan_addresses()
            self.lan_text = " or ".join(addrs[:2]) if addrs else "this PC's address"
            self.server_addr = ("127.0.0.1", port)
        else:
            self.lan_text = ""
            self.server_addr = self.relay()
            first["code"] = self.prefs.get("room", "")
        self.connect_lobby(first)

    def join_game(self):
        target = self.join_row.text.strip()
        if not target:
            self.editing = self.join_row
            self.focus = 1
            self.update()
            return
        code = ge7server.clean_code(target)
        looks_like_address = "." in target or ":" in target or target.lower() == "localhost"
        if not looks_like_address and len(code) == ge7server.CODE_LEN:
            self.server_addr = self.relay()
            first = {"t": "join", "code": code, **self.identity()}
        elif looks_like_address:
            host, _, port = target.partition(":")
            self.server_addr = (host.strip(), int(port) if port.strip().isdigit() else LAN_PORT)
            first = {"t": "join", "code": "", **self.identity()}
        else:
            QMessageBox.information(self, "GoldenEye 007",
                                    "A room code has six letters or digits, like K7Q-M4X.\n"
                                    "An address looks like 192.168.1.20.")
            return
        self.lan_text = ""
        self.connect_lobby(first)

    def connect_lobby(self, first):
        self.view, self.lobby, self.lobby_note, self.focus = "connecting", None, "", 0
        self.link = LobbyLink(self)
        self.link.connect_to(self.server_addr[0], self.server_addr[1], first)
        self.connect_started = time.time()
        self.update()

    def leave_lobby(self):
        if self.link:
            self.link.close()
            self.link = None
        if self.stop_server:
            try:
                self.stop_server()
            except Exception:
                pass
            self.stop_server = None
        self.view, self.lobby, self.focus = "main", None, 0

    def lobby_closed(self, why):
        if self.link is None:
            return
        self.leave_lobby()
        self.update()
        if not (self.process and self.process.poll() is None):
            QMessageBox.information(self, "GoldenEye 007", why)

    def lobby_message(self, msg):
        kind = msg.get("t")
        if kind == "lobby":
            first = self.lobby is None
            self.lobby = msg
            self.view = "lobby"
            if first:
                self.focus = 0
                self._lobby_rows = None
                if msg["you"] == 0 and not self.lan_text:
                    self.prefs["room"] = msg["code"]
                    self._save_prefs()
                if self.link:
                    self.link.send({"t": "me", "char": self.prefs.get("char", -1), "handicap": self.prefs.get("handicap", 5)})
                    if msg["you"] == 0 and isinstance(self.prefs.get("match"), dict):
                        self.link.send({"t": "config", "config": self.prefs["match"]})
            self.sync_lobby_rows()
        elif kind == "error":
            if self.view == "connecting":
                self.leave_lobby()
                QMessageBox.information(self, "GoldenEye 007", msg.get("msg", "The server refused."))
            else:
                self.lobby_note = msg.get("msg", "")
        elif kind == "closed":
            self.lobby_closed(msg.get("msg", "The room was closed."))
            return
        elif kind == "start":
            self.start_match(msg)
        self.update()

    # ------------------------------------------------------------ the lobby's rows
    def lobby_rows(self):
        if getattr(self, "_lobby_rows", None) is None:
            host = bool(self.lobby and self.lobby["you"] == 0)
            lock = not host
            self.l_mode = Row("Game", [(0, "Deathmatch", "The multiplayer game: two to four players"),
                                       (1, "Co-op Mission", "A story mission, two players together")], locked=lock)
            self.l_mission = Row("Mission", [(num, name, "") for num, name in MISSIONS], locked=lock)
            self.l_diff = Row("Difficulty", [(i, n, "") for i, n in enumerate(DIFFICULTIES)], locked=lock)
            self.l_stage = Row("Stage", [(i, n, f"Up to {m} players") for i, n, m in STAGES], locked=lock)
            self.l_scen = Row("Scenario", [(i, n, note) for i, n, note, _, _ in SCENARIOS], locked=lock)
            self.l_len = Row("Length", [(i, n, "") for i, n in enumerate(LENGTHS)], locked=lock)
            self.l_weap = Row("Weapons", [(i, n, "") for i, n in enumerate(WEAPONS)], locked=lock)
            self.l_aim = Row("Aiming", [(i, n, "") for i, n in enumerate(AIMS)], locked=lock)
            self.l_aspect = Row("Picture", [(a, a, "Everyone's picture has this shape") for a in ASPECTS], locked=lock)
            self.l_fov = Row("Field of View", [(v, f"{v}%", "The same for everyone") for v in range(80, 135, 5)], locked=lock)
            self.l_char = Row("Your Character", [(-1, "Any", "The first one free")] + [(i, n, "") for i, n in enumerate(CHARACTERS)])
            self.l_hcap = Row("Your Health", [(i, n, "Handicap") for i, n in enumerate(HANDICAPS)])
            self._lobby_rows = [self.l_mode, self.l_mission, self.l_diff, self.l_stage, self.l_scen, self.l_len, self.l_weap,
                                self.l_aim, self.l_aspect, self.l_fov, self.l_char, self.l_hcap]
        # a co-op mission has its own rows; both players are Bond, on the mission's own terms
        if self.l_mode.value == 1:
            return [self.l_mode, self.l_mission, self.l_diff, self.l_aspect, self.l_fov]
        return [self.l_mode, self.l_stage, self.l_scen, self.l_len, self.l_weap, self.l_aim, self.l_aspect, self.l_fov,
                self.l_char, self.l_hcap]

    def sync_lobby_rows(self):
        rows = self.lobby_rows()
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
        self.focus = min(self.focus, len(self.lobby_rows()) - 1)

    def lobby_row_changed(self, row):
        if row in (self.l_char, self.l_hcap):
            self.prefs.update(char=self.l_char.value, handicap=self.l_hcap.value)
            self.link.send({"t": "me", "char": self.l_char.value, "handicap": self.l_hcap.value})
            return
        cfg = {"stage": self.l_stage.value, "scenario": self.l_scen.value, "length": self.l_len.value,
               "weapons": self.l_weap.value, "aim": self.l_aim.value, "aspect": self.l_aspect.value, "fov": self.l_fov.value,
               "coop": self.l_mode.value, "mission": self.l_mission.value, "difficulty": self.l_diff.value}
        self.focus = min(self.focus, len(self.lobby_rows()) - 1)
        self.prefs["match"] = cfg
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
            return None if n == 2 else "A co-op mission takes exactly two players"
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
            # a story mission with two players: the solo stage and difficulty on the command line
            env["GE_NETOPTS"] += ",coop=1"
            env["GE_COOP"] = "1"
            args = [f"-level_{cfg.get('mission', 33):02d}"] + ([f"-hard{cfg['difficulty']}"] if cfg.get("difficulty") else [])
        else:
            env["GE_STARTMP"] = f"{st['players']},{cfg['stage']},{cfg['scenario']}"
        self.match = st
        if not self.start_game(env, args):
            self.match = None

    # ------------------------------------------------------------ drawing
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        b = QRectF(self.rect())
        p.fillRect(b, INK)
        g = QRadialGradient(QPointF(b.width() / 2, b.height() * 0.55), b.height() * 0.8)
        g.setColorAt(0, QColor.fromRgbF(0.075, 0.078, 0.09))
        g.setColorAt(1, INK)
        p.fillRect(b, g)
        if self.hero:                       # the key art, very faint, behind the whole page
            self.cover(p, self.hero, b, 0.045, (0.5, 0.5))
        self.draw_banner(p, QRectF(0, 0, b.width(), self.BANNER))
        if self.view == "main":
            self.draw_main(p, b)
        elif self.view == "connecting":
            dots = "." * (1 + int(time.time() * 2) % 3)
            self.text(p, "CONNECTING" + dots, din(34), GOLD, QRectF(0, 380, b.width(), 44), Qt.AlignmentFlag.AlignHCenter, kern=5)
            self.text(p, f"{self.server_addr[0]} : {self.server_addr[1]}", body(15), DIM, QRectF(0, 430, b.width(), 22),
                      Qt.AlignmentFlag.AlignHCenter)
            self.button(p, self.quit_rect().translated(137, 0), "CANCEL", ("back",), False)
        else:
            self.draw_lobby(p, b)

    def draw_main(self, p, b):
        fly = self.open
        saved = (self.focus, self.hover)
        self.open = -1
        if fly >= 0:
            self.focus = self.hover = None
        self.draw_panel(p, QRectF(54, self.TOP_Y, b.width() - 108, (self.ROW_H + self.ROW_GAP) * len(self.top) + 20))
        self.draw_rows(p)
        for i, s in enumerate(self.sections):
            r = self.section_rect(i)
            focused = fly < 0 and self.focus == len(self.top) + i
            self.section_tile(p, r, s, ("section", i), focused)
        if self.note:
            last = self.section_rect(len(self.sections) - 1)
            self.text(p, self.note, body(13.5), DIM, QRectF(54, last.bottom() + 30, b.width() - 108, 40), Qt.AlignmentFlag.AlignHCenter)
        self.open = fly
        self.focus, self.hover = saved
        if self.open >= 0:
            p.fillRect(b, QColor(0, 0, 0, 165))
            f = self.fly_rect()
            p.fillRect(f, QColor.fromRgbF(0.05, 0.052, 0.06, 0.99))
            p.setPen(QPen(GOLD_DIM, 1))
            p.drawRect(f.adjusted(0.5, 0.5, -0.5, -0.5))
            self.brackets(p, f.adjusted(-5, -5, 5, 5), 22, 3, GOLD)
            self.text(p, self.sections[self.open].title.upper(), din(30), GOLD, QRectF(f.left(), f.top() + 16, f.width(), 36),
                      Qt.AlignmentFlag.AlignHCenter, kern=5)
            p.fillRect(QRectF(f.left() + 30, f.top() + 58, f.width() - 60, 1), with_alpha(GOLD_DIM, 0.6))
            self.draw_rows(p)
        back = self.open >= 0
        self.button(p, self.quit_rect(), "BACK" if back else "QUIT", ("back",) if back else ("quit",), False)
        label = {"solo": "PLAY", "host": "OPEN ROOM", "join": "JOIN"}[self.mode_row.value]
        self.button(p, self.play_rect(), label, ("play",), True, self.play_enabled)

    def draw_lobby(self, p, b):
        lob = self.lobby
        host = lob["you"] == 0
        y = self.TOP_Y
        if self.lan_text:
            head, big = "LOCAL NETWORK GAME · FRIENDS JOIN WITH THIS ADDRESS", self.lan_text
        elif lob.get("code") and (host or len(ge7server.clean_code(self.join_row.text)) == ge7server.CODE_LEN):
            head, big = ("YOUR ROOM CODE · GIVE IT TO YOUR FRIENDS" if host else "ROOM CODE"), ge7server.show_code(lob["code"])
        else:
            head, big = "LOCAL NETWORK GAME", f"{self.server_addr[0]}"
        self.text(p, head, din(15), DIM, QRectF(0, y, b.width(), 20), Qt.AlignmentFlag.AlignHCenter, kern=3)
        self.text(p, big, din(44), QColor("white"), QRectF(0, y + 18, b.width(), 52), Qt.AlignmentFlag.AlignHCenter, kern=6)

        # the four seats
        w, gap = 157, 10
        x0 = (b.width() - (4 * w + 3 * gap)) / 2
        for i in range(4):
            r = QRectF(x0 + i * (w + gap), y + 80, w, 84)
            pl = lob["players"][i] if i < len(lob["players"]) else None
            p.fillRect(r, QColor(0, 0, 0, 150) if pl else QColor(0, 0, 0, 70))
            p.setPen(QPen(GOLD if pl and i == lob["you"] else with_alpha(GOLD_DIM, 0.8 if pl else 0.4), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
            self.text(p, f"PLAYER {i + 1}" + ("  ·  HOST" if i == 0 else ""), din(14), GOLD if pl else GOLD_DIM,
                      QRectF(r.left() + 10, r.top() + 8, r.width() - 20, 18), Qt.AlignmentFlag.AlignLeft, kern=2, shadow=False)
            if pl:
                self.text(p, pl["name"], body(19, True), QColor("white"), QRectF(r.left() + 10, r.top() + 27, r.width() - 20, 26),
                          Qt.AlignmentFlag.AlignLeft)
                who = CHARACTERS[pl["char"]] if 0 <= pl["char"] < len(CHARACTERS) else "Any character"
                if self.lobby["config"].get("coop"):
                    who = "Bond"                      # a mission: everyone plays Bond
                ping = "" if pl.get("ping") is None else f" · {pl['ping']} ms"
                self.text(p, who + ping, body(12.5), DIM, QRectF(r.left() + 10, r.top() + 56, r.width() - 20, 18),
                          Qt.AlignmentFlag.AlignLeft, shadow=False)
            else:
                unused = bool(lob["config"].get("coop")) and i >= 2      # a mission takes two players
                self.text(p, "Not used" if unused else "Open", body(17), with_alpha(DIM, 0.35 if unused else 0.6), QRectF(r.left() + 10, r.top() + 30, r.width() - 20, 24),
                          Qt.AlignmentFlag.AlignLeft, shadow=False)

        rows = self.lobby_rows()
        top = self.row_rect(0).top() - 10
        self.draw_panel(p, QRectF(54, top, b.width() - 108, (36 if len(rows) <= 9 else 33) * len(rows) + 17))
        what = "MISSION" if lob["config"].get("coop") else "MATCH"
        self.text(p, what if host else what + " · THE HOST CHOOSES", din(14), DIM, QRectF(70, top - 24, 400, 18),
                  Qt.AlignmentFlag.AlignLeft, kern=3, shadow=False)
        self.draw_rows(p, compact=True)

        problem = self.start_problem()
        note = self.lobby_note or (problem if problem else ("Ready. Press Start when everyone is in." if host else "Ready. Waiting for the host to start."))
        if lob["state"] != "lobby":
            note = "Match in progress."
        self.text(p, note, body(14), GOLD if not problem and not self.lobby_note else DIM,
                  QRectF(54, self.H - 113, b.width() - 108, 22), Qt.AlignmentFlag.AlignHCenter)
        self.button(p, self.quit_rect(), "LEAVE", ("back",), False)
        if host:
            self.button(p, self.play_rect(), "START MISSION" if self.lobby["config"].get("coop") else "START MATCH",
                        ("play",), True, problem is None)
        else:
            self.button(p, self.play_rect(), "WAITING FOR HOST", ("play",), False, False)

    def text(self, p, s, font, color, r, align, shadow=True, kern=0.0):
        if kern:
            font = QFont(font)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, kern)
        p.setFont(font)
        flags = align | Qt.AlignmentFlag.AlignTop
        if "\n" not in s:
            s = QFontMetricsF(font).elidedText(s, Qt.TextElideMode.ElideRight, r.width())
        if shadow:
            p.setPen(QColor(0, 0, 0, 220))
            p.drawText(r.translated(0, 1.5), int(flags), s)
        p.setPen(color)
        p.drawText(r, int(flags), s)

    def brackets(self, p, r, length, width, color):
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
        for pts in (((x0, y0 + length), (x0, y0), (x0 + length, y0)), ((x1 - length, y0), (x1, y0), (x1, y0 + length)),
                    ((x1, y1 - length), (x1, y1), (x1 - length, y1)), ((x0 + length, y1), (x0, y1), (x0, y1 - length))):
            path = QPainterPath(QPointF(*pts[0]))
            path.lineTo(QPointF(*pts[1]))
            path.lineTo(QPointF(*pts[2]))
            p.drawPath(path)

    def button(self, p, r, title, code, primary, enabled=True):
        hot = enabled and self.hover == code
        down = enabled and self.pressed == code
        fill = (with_alpha(GOLD, 0.50) if down else with_alpha(GOLD, 0.32) if hot
                else with_alpha(GOLD_DIM, 0.42) if primary and enabled else QColor(0, 0, 0, 150))
        p.fillRect(r, fill)
        line = GOLD if enabled and (primary or hot) else GOLD_DIM
        p.setPen(QPen(line, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        self.brackets(p, r.adjusted(-4, -4, 4, 4), 10, 2, line)
        color = with_alpha(DIM, 0.75) if not enabled else QColor("white") if hot or primary else TEXT
        size = 28 if len(title) < 12 else 22
        self.text(p, title, din(size), color, r.adjusted(0, (r.height() - size - 6) / 2, 0, 0), Qt.AlignmentFlag.AlignHCenter, kern=4)

    def section_tile(self, p, r, s, code, focused):
        hot = self.hover == code
        p.fillRect(r, with_alpha(GOLD, 0.20) if hot or focused else QColor(0, 0, 0, 140))
        p.setPen(QPen(GOLD if hot or focused else with_alpha(GOLD_DIM, 0.8), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        p.fillRect(QRectF(r.left(), r.top(), 3, r.height()), GOLD)
        self.text(p, s.title.upper(), din(24), GOLD, QRectF(r.left() + 16, r.top() + 8, r.width() - 30, 28), Qt.AlignmentFlag.AlignLeft, kern=3)
        summary = s.summary() if s.summary else " · ".join(row.label for row in s.rows)
        self.text(p, summary, body(13), DIM, QRectF(r.left() + 16, r.top() + 37, r.width() - 30, 18), Qt.AlignmentFlag.AlignLeft, shadow=False)

    def draw_arrow(self, p, r, right, lit):
        x0, x1, y0, y1, ym = r.left() + 10, r.right() - 10, r.top() + 8, r.bottom() - 8, r.center().y()
        path = QPainterPath()
        if right:
            path.moveTo(x0, y0)
            path.lineTo(x1, ym)
            path.lineTo(x0, y1)
        else:
            path.moveTo(x1, y0)
            path.lineTo(x0, ym)
            path.lineTo(x1, y1)
        path.closeSubpath()
        p.fillPath(path, QColor("white") if lit else GOLD)

    def draw_rows(self, p, compact=False):
        for k, row in enumerate(self.rows):
            r = self.row_rect(k)
            focused = k == self.focus
            if focused:
                p.fillRect(r.adjusted(-8, 0, 8, 0), with_alpha(GOLD, 0.12))
                p.fillRect(QRectF(r.left() - 8, r.top(), 3, r.height()), GOLD)
            v = self.value_rect(k)
            if compact:
                self.text(p, row.title.upper(), din(18), GOLD if not row.locked else GOLD_DIM, QRectF(r.left() + 6, r.top() + 6, 190, 22),
                          Qt.AlignmentFlag.AlignLeft, kern=2)
                self.text(p, row.label, body(17, True), TEXT, QRectF(v.left(), r.top() + 5, v.width(), 24),
                          Qt.AlignmentFlag.AlignLeft)
            else:
                self.text(p, row.title.upper(), din(23), GOLD, QRectF(r.left() + 6, r.top() + 14, 190, 28), Qt.AlignmentFlag.AlignLeft, kern=2)
                if isinstance(row, TextRow):
                    editing = row is self.editing
                    box = QRectF(v.left() - 8, r.top() + 5, v.width() + 78, 28)
                    p.fillRect(box, QColor(0, 0, 0, 170))
                    p.setPen(QPen(GOLD if editing else with_alpha(GOLD_DIM, 0.9), 1))
                    p.drawRect(box.adjusted(0.5, 0.5, -0.5, -0.5))
                    shown = row.text + ("|" if editing and self.caret_on else "")
                    self.text(p, shown if (row.text or editing) else "Click to type", body(18, True),
                              QColor("white") if row.text or editing else with_alpha(DIM, 0.7),
                              QRectF(box.left() + 8, box.top() + 3, box.width() - 16, 24), Qt.AlignmentFlag.AlignLeft, shadow=False)
                else:
                    self.text(p, row.label, body(19, True), QColor("white") if self.hover and self.hover[:2] == ("row", k) else TEXT,
                              QRectF(v.left(), r.top() + 7, v.width(), 26), Qt.AlignmentFlag.AlignLeft)
                self.text(p, row.note, body(12.5), DIM, QRectF(v.left(), r.top() + 35, v.width() + 70, 18), Qt.AlignmentFlag.AlignLeft, shadow=False)
            if not row.activate and not isinstance(row, TextRow) and not row.locked:
                self.draw_arrow(p, self.arrow_rect(k, False), False, self.hover == ("row", k, -1))
                self.draw_arrow(p, self.arrow_rect(k, True), True, self.hover == ("row", k, 1))
            if k + 1 < len(self.rows) and not compact:
                p.fillRect(QRectF(r.left(), r.bottom() + self.ROW_GAP / 2, r.width(), 1), with_alpha(GOLD_DIM, 0.30))

    def draw_panel(self, p, r):
        p.fillRect(r, QColor(0, 0, 0, 150))
        p.setPen(QPen(with_alpha(GOLD_DIM, 0.8), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        self.brackets(p, r.adjusted(-5, -5, 5, 5), 18, 2.5, GOLD)

    def cover(self, p, img, r, opacity, focus=(0.5, 0.5)):
        """Draw `img` filling `r`, cropped around `focus` (fractions of the image)."""
        s = img.size()
        sc = max(r.width() / s.width(), r.height() / s.height())
        w, h = r.width() / sc, r.height() / sc
        x = min(max(s.width() * focus[0] - w / 2, 0), s.width() - w)
        y = min(max(s.height() * focus[1] - h / 2, 0), s.height() - h)
        p.setOpacity(opacity)
        p.drawPixmap(r, img, QRectF(x, y, w, h))
        p.setOpacity(1)

    def draw_banner(self, p, br):
        p.save()
        p.setClipRect(br)
        p.fillRect(br, QColor("black"))
        if self.hero:
            # the game's key art across the banner: the part with the two faces and the gun, set to the
            # right so the logo has the darkened left side to itself
            iw, ih = self.hero.width(), self.hero.height()
            sw = ART_BANNER[2] * iw
            src = QRectF(ART_BANNER[0] * iw, ART_BANNER[1] * ih, sw, sw * br.height() / br.width())
            p.drawPixmap(br, self.hero, src)
            g = QLinearGradient(0, 0, br.width(), 0)
            for stop, a in ((0, 0.96), (0.34, 0.88), (0.50, 0.40), (0.64, 0.0), (1, 0.0)):
                g.setColorAt(stop, QColor.fromRgbF(0, 0, 0, a))
            p.fillRect(br, g)
            fade = QLinearGradient(0, br.height() - 44, 0, br.height())
            fade.setColorAt(0, QColor(0, 0, 0, 0))
            fade.setColorAt(1, QColor(0, 0, 0, 200))
            p.fillRect(QRectF(0, br.height() - 44, br.width(), 44), fade)
            if self.logo:
                lw = 344.0
                lh = lw * self.logo.height() / self.logo.width()
                p.drawPixmap(QRectF(28, 38, lw, lh), self.logo, QRectF(self.logo.rect()))
                sub_y = 38 + lh + 16
            else:
                self.text(p, "GOLDENEYE", din(60), QColor("white"), QRectF(36, 34, 400, 70), Qt.AlignmentFlag.AlignLeft, kern=7)
                sub_y = 112
            self.text(p, "PC PORT  ·  NETWORK PLAY EDITION", din(15), TEXT, QRectF(34, sub_y, 420, 20),
                      Qt.AlignmentFlag.AlignLeft, kern=3.5)
            p.restore()
            p.fillRect(QRectF(0, self.BANNER, br.width(), 1.5), GOLD_DIM)
            return
        # a rifled barrel seen from inside, drawn by code: spiral grooves running out from a bright bore
        c = QPointF(br.width() - 170, br.height() / 2 + 2)
        wall = QRadialGradient(c, 330)
        wall.setColorAt(0.0, QColor(96, 98, 106))
        wall.setColorAt(0.35, QColor(40, 41, 46))
        wall.setColorAt(1.0, QColor(0, 0, 0))
        p.fillRect(br, wall)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(8):
            path = QPainterPath()
            a0 = i * (2 * math.pi / 8)
            for s in range(0, 81):
                t = s / 80.0
                rad = 50 + t * 330
                ang = a0 + t * 1.15
                pt = QPointF(c.x() + rad * math.cos(ang), c.y() + rad * math.sin(ang))
                if s == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            pen = QPen(QColor(0, 0, 0, 165), 26)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawPath(path)
            p.setPen(QPen(QColor(150, 152, 160, 40), 1.5))
            p.drawPath(path.translated(-9, 9))
        bore = QRadialGradient(QPointF(c.x() - 8, c.y() - 8), 60)
        bore.setColorAt(0.0, QColor(255, 255, 255))
        bore.setColorAt(1.0, QColor(214, 214, 208))
        p.setBrush(bore)
        p.setPen(QPen(QColor(0, 0, 0), 5))
        p.drawEllipse(c, 46, 46)
        p.setBrush(Qt.BrushStyle.NoBrush)
        g = QLinearGradient(0, 0, br.width(), 0)
        for stop, a in ((0, 0.96), (0.42, 0.82), (0.70, 0.20), (1, 0.0)):
            g.setColorAt(stop, QColor.fromRgbF(0, 0, 0, a))
        p.fillRect(br, g)
        self.text(p, "GOLDENEYE", din(74), QColor("white"), QRectF(36, 24, 520, 84), Qt.AlignmentFlag.AlignLeft, kern=9)
        self.text(p, "007", din(74), GOLD, QRectF(36 + self._width("GOLDENEYE", din(74), 9) + 22, 24, 200, 84), Qt.AlignmentFlag.AlignLeft, kern=9)
        self.text(p, "PC PORT  ·  NETWORK PLAY EDITION", din(16), TEXT, QRectF(40, 120, 520, 22), Qt.AlignmentFlag.AlignLeft, kern=3.5)
        p.restore()
        p.fillRect(QRectF(0, self.BANNER, br.width(), 1.5), GOLD_DIM)

    def _width(self, s, font, kern):
        font = QFont(font)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, kern)
        return QFontMetricsF(font).horizontalAdvance(s)


def dark_title_bar(window):
    try:
        import ctypes
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


def game_root() -> Path:
    env = os.environ.get("GE007_DIR")
    if env:
        return Path(env)
    here = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else HERE
    # Windows: beside the program. macOS: the launcher is "GoldenEye Launcher.app" in the game folder, so the
    # frozen program is three folders down (.app/Contents/MacOS).
    for folder in (here, *list(here.parents)[:4]):
        if (folder / GAME_EXE).exists():
            return folder
    return here


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("GoldenEye 007")
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Joshspeakman.GoldenEye007Launcher")
    except (AttributeError, OSError):
        pass
    view = LaunchView(game_root())
    shot = os.environ.get("GE007_LAUNCHER_SHOT")
    if shot and not os.environ.get("GE007_LAUNCHER_AUTO"):   # development: the window as an image
        want = os.environ.get("GE007_LAUNCHER_VIEW", "")
        if want.startswith("section:"):
            view.open = next((i for i, s in enumerate(view.sections) if s.title.lower() == want[8:].lower()), -1)
            view.focus = 0
        elif want in ("host", "join"):
            view.mode_row.select(want)
            view.refresh_ready()
        elif want.startswith("lobby"):
            view.server_addr = ("203.0.113.7", 2360)
            view.lan_text = "192.168.1.20" if want == "lobby-lan" else ""
            view.lobby_message({"t": "lobby", "code": "K7QM4X", "you": 0 if want != "lobby-guest" else 1, "state": "lobby", "result": None,
                                "players": [{"name": "the maintainer", "char": 0, "handicap": 5, "ping": 12},
                                            {"name": "Sam", "char": 10, "handicap": 5, "ping": 48},
                                            {"name": "Alex", "char": -1, "handicap": 5, "ping": 61}][:2 if want == "lobby-coop" else 3],
                                "config": dict(ge7server.DEFAULT_CONFIG, coop=1 if want == "lobby-coop" else 0)})
            view.link = None
        QTimer.singleShot(500, lambda: (view.grab().save(shot), app.quit()))
    auto = os.environ.get("GE007_LAUNCHER_AUTO")
    if auto:                                             # development: host or join without a hand on the mouse
        kind, _, arg = auto.partition(":")
        view.mode_row.select(kind)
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
        driver = QTimer(view)
        driver.setInterval(700)
        driver.timeout.connect(drive)
        driver.start()
    dark_title_bar(view)
    view.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
