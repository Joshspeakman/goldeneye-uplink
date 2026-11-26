"""What the launcher knows about the game: its settings file, the setting rows, the stages, scenarios,
missions and characters a room offers, and the identity a room compares."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

US_ROM_SHA1 = "abe01e4aeb033b6c0836819f549c791b26cfde83"     # GoldenEye 007 (US), the version rooms play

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
MISSION_PLACE = {33: "Arkhangelsk", 34: "Arkhangelsk", 35: "Arkhangelsk", 36: "Severnaya", 9: "Severnaya",
                 20: "Kirghizstan", 26: "Monte Carlo", 43: "Severnaya", 27: "Severnaya", 22: "St. Petersburg",
                 24: "St. Petersburg", 29: "St. Petersburg", 30: "St. Petersburg", 25: "St. Petersburg", 37: "Cuba",
                 23: "Cuba", 39: "Cuba", 41: "Cuba", 28: "Teotihuacan", 32: "Cairo"}
DIFFICULTIES = ["Agent", "Secret Agent", "00 Agent"]
CHARACTERS = ["Bond", "Natalya", "Trevelyan", "Xenia", "Ourumov", "Boris", "Valentin", "Mishkin", "May Day", "Jaws",
              "Oddjob", "Baron Samedi", "Russian Soldier", "Russian Infantry", "Scientist", "Scientist (F)",
              "Russian Commandant", "Janus Marine", "Naval Officer", "Helicopter Pilot", "St. Petersburg Guard",
              "Civilian (F)", "Civilian", "Civilian 2", "Civilian 3", "Siberian Guard", "Arctic Commando",
              "Siberian Guard 2", "Siberian Special Forces", "Jungle Commando", "Janus Special Forces",
              "Moonraker Elite", "Moonraker Elite (F)"]
# the game's default controls (README "Controls"; F10 in the game rebinds every one)
CONTROLS = [("Move / strafe", "W A S D", "Left stick (or D-pad)"),
            ("Move / turn", "Arrow keys", "—"),
            ("Aim / look", "Mouse", "Right stick"),
            ("Fire", "Left mouse button", "Right trigger"),
            ("Aim mode", "Right mouse / Left Shift", "Left trigger / LB"),
            ("Use / interact", "E", "A"),
            ("Reload", "R", "X"),
            ("Crouch (toggles)", "Left Ctrl", "Either stick click"),
            ("Cycle gadgets", "Watch inventory", "B"),
            ("Next weapon", "Wheel down / Q", "Y"),
            ("Previous weapon", "Wheel up", "—"),
            ("Start (the watch)", "Enter / Tab", "Start"),
            ("Options menu", "F10", "Select")]
HANDICAPS = ["-10", "-8", "-6", "-4", "-2", "Normal", "+2", "+4", "+6", "+8", "+10"]


def build_identity(exe: Path) -> str:
    """What the room compares between players: the game-code identity packaging wrote beside the program
    (tools_pc/netplay/buildid.py: the same on Windows, macOS and Linux builds of the same code), else the
    program's own hash (installs made before that file existed)."""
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
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".ini.tmp")
        tmp.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)


class Row:
    """A setting with a list of choices: (value, label, note)."""

    def __init__(self, key, title, choices, index=0, activate=None, locked=False):
        self.key, self.title, self.choices, self.activate, self.locked = key, title, choices, activate, locked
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

    def step(self, d):
        self.index = (self.index + d) % len(self.choices)


class TextRow(Row):
    """A typed value."""

    def __init__(self, key, title, text, note, limit=24, placeholder=""):
        super().__init__(key, title, [("", "", note)])
        self.text, self.limit, self.placeholder = text, limit, placeholder

    @property
    def label(self):
        return self.text


class Section:
    def __init__(self, title, rows=(), summary=None, headline=None):
        self.title, self.rows, self.summary, self.headline = title, list(rows), summary, headline


def nearest(choices, value):
    """index of the choice whose value is closest to `value`"""
    return min(range(len(choices)), key=lambda i: abs(choices[i][0] - value))
