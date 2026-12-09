"""Controllers in the launcher, through the SDL2 the game already ships beside it (SDL2.dll on Windows,
libSDL2-2.0.0.dylib on macOS, the system's libSDL2 on Linux). Qt 6 has no gamepad module; nothing new is
bundled. Without the library the launcher simply has no controller support.

poll() returns what happened since the last call, as words: up, down, left, right (with key repeat),
accept (A), back (B), play (Start), quit (View and Menu held together for a second). Only while the
launcher is the window in front: poll(in_front=False) keeps the state current and returns nothing, and a
button that was down then is ignored until it is released (a pad used in another program never reaches the
launcher, not even when its window comes to the front mid-press).
"""
from __future__ import annotations

import ctypes
import ctypes.util
import sys
import time
from pathlib import Path

SDL_INIT_JOYSTICK, SDL_INIT_GAMECONTROLLER = 0x200, 0x2000
A, B, X, Y, BACK, GUIDE, START = 0, 1, 2, 3, 4, 5, 6
UP, DOWN, LEFT, RIGHT = 11, 12, 13, 14
LEFTX, LEFTY = 0, 1
REPEAT_FIRST, REPEAT_NEXT = 0.42, 0.11
QUIT_HOLD = 1.0


def _library(folder: Path):
    names = []
    if sys.platform == "win32":
        names = [folder / "SDL2.dll"]
    elif sys.platform == "darwin":
        names = [folder / "libSDL2-2.0.0.dylib", folder / "libSDL2.dylib"]
    else:
        names = [folder / "libSDL2-2.0.so.0"]
    for n in names:
        if n.exists():
            try:
                return ctypes.CDLL(str(n))
            except OSError:
                pass
    found = ctypes.util.find_library("SDL2")
    for n in ([found] if found else []) + ["libSDL2-2.0.so.0", "libSDL2-2.0.0.dylib", "SDL2.dll"]:
        try:
            return ctypes.CDLL(n)
        except OSError:
            continue
    return None


class Pad:
    def __init__(self, folder: Path):
        self.sdl = None
        self.pads = {}                   # instance id -> controller pointer
        self.held = {}                   # word -> (first time, last repeat)
        self.both_since = None
        self.prev = set()
        self.blocked = set()             # held while the launcher was behind: ignored until released
        try:
            self.sdl = _library(folder)
            if self.sdl is not None:
                self._bind()
                self.sdl.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
                self.sdl.SDL_SetHint(b"SDL_MAC_BACKGROUND_APP", b"1")
                if self.sdl.SDL_Init(SDL_INIT_GAMECONTROLLER | SDL_INIT_JOYSTICK) != 0:
                    self.sdl = None
        except (OSError, AttributeError):
            self.sdl = None
        self.active = self.sdl is not None

    def _bind(self):
        s = self.sdl
        s.SDL_Init.argtypes = [ctypes.c_uint32]
        s.SDL_QuitSubSystem.argtypes = [ctypes.c_uint32]
        s.SDL_SetHint.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        s.SDL_NumJoysticks.restype = ctypes.c_int
        s.SDL_IsGameController.argtypes = [ctypes.c_int]
        s.SDL_GameControllerOpen.argtypes = [ctypes.c_int]
        s.SDL_GameControllerOpen.restype = ctypes.c_void_p
        s.SDL_GameControllerClose.argtypes = [ctypes.c_void_p]
        s.SDL_GameControllerGetAttached.argtypes = [ctypes.c_void_p]
        s.SDL_GameControllerGetButton.argtypes = [ctypes.c_void_p, ctypes.c_int]
        s.SDL_GameControllerGetButton.restype = ctypes.c_uint8
        s.SDL_GameControllerGetAxis.argtypes = [ctypes.c_void_p, ctypes.c_int]
        s.SDL_GameControllerGetAxis.restype = ctypes.c_int16
        s.SDL_JoystickGetDeviceInstanceID.argtypes = [ctypes.c_int]
        s.SDL_JoystickGetDeviceInstanceID.restype = ctypes.c_int32

    def suspend(self):
        """Let go of the controllers while the game runs (it opens them itself)."""
        if not self.active:
            return
        for ptr in self.pads.values():
            self.sdl.SDL_GameControllerClose(ptr)
        self.pads.clear()
        self.sdl.SDL_QuitSubSystem(SDL_INIT_GAMECONTROLLER | SDL_INIT_JOYSTICK)
        self.active = False

    def resume(self):
        if self.sdl is not None and not self.active:
            self.active = self.sdl.SDL_Init(SDL_INIT_GAMECONTROLLER | SDL_INIT_JOYSTICK) == 0
            self.held.clear()
            self.prev = set()
            self.blocked = set()
            self.both_since = None

    def poll(self, in_front: bool = True) -> list[str]:
        if not self.active:
            return []
        s = self.sdl
        s.SDL_GameControllerUpdate()
        for i in range(s.SDL_NumJoysticks()):
            iid = s.SDL_JoystickGetDeviceInstanceID(i)
            if iid not in self.pads and s.SDL_IsGameController(i):
                ptr = s.SDL_GameControllerOpen(i)
                if ptr:
                    self.pads[iid] = ptr
        for iid, ptr in list(self.pads.items()):
            if not s.SDL_GameControllerGetAttached(ptr):
                s.SDL_GameControllerClose(ptr)
                del self.pads[iid]
        down = set()
        for ptr in self.pads.values():
            btn = lambda b: s.SDL_GameControllerGetButton(ptr, b)    # noqa: E731
            if btn(UP):
                down.add("up")
            if btn(DOWN):
                down.add("down")
            if btn(LEFT):
                down.add("left")
            if btn(RIGHT):
                down.add("right")
            x, y = s.SDL_GameControllerGetAxis(ptr, LEFTX), s.SDL_GameControllerGetAxis(ptr, LEFTY)
            if abs(x) > 16000 or abs(y) > 16000:
                if abs(x) > abs(y):
                    down.add("right" if x > 0 else "left")
                else:
                    down.add("down" if y > 0 else "up")
            for b, word in ((A, "accept"), (B, "back"), (START, "play"), (BACK, "view")):
                if btn(b):
                    down.add(word)
        now = time.monotonic()
        if not in_front:                 # behind another window: nothing acts, and what is held now waits
            self.blocked |= down
            self.held.clear()
            self.both_since = None
            self.prev = set()
            return []
        self.blocked &= down             # released buttons count again
        down = down - self.blocked
        out = []
        # the quit chord: View and Menu held together
        if "view" in down and "play" in down:
            self.both_since = self.both_since or now
            if now - self.both_since >= QUIT_HOLD:
                self.both_since = now + 60
                out.append("quit")
            self.prev = down
            return out
        self.both_since = None
        for word in ("up", "down", "left", "right"):
            if word in down:
                first, last = self.held.get(word, (None, None))
                if first is None:
                    self.held[word] = (now, now)
                    out.append(word)
                elif now - first >= REPEAT_FIRST and now - last >= REPEAT_NEXT:
                    self.held[word] = (first, now)
                    out.append(word)
            else:
                self.held.pop(word, None)
        for word in ("accept", "back"):
            if word in self.prev and word not in down:          # on release, so a held button doesn't repeat
                out.append(word)
        if "play" in self.prev and "play" not in down and "view" not in self.prev:
            out.append("play")
        self.prev = down
        return out

    SOURCES = {"a": A, "b": B, "x": X, "y": Y, "leftshoulder": 9, "rightshoulder": 10, "leftstick": 7,
               "rightstick": 8, "start": START, "dpup": UP, "dpdown": DOWN, "dpleft": LEFT, "dpright": RIGHT}

    def held_sources(self) -> tuple[set, bool]:
        """Keys and Buttons: the game's names of the buttons held on any controller (triggers past a quarter, as
        the game reads them), and whether Back (View) is held."""
        if not self.active:
            return set(), False
        s = self.sdl
        s.SDL_GameControllerUpdate()
        held, view = set(), False
        for ptr in self.pads.values():
            for name, b in self.SOURCES.items():
                if s.SDL_GameControllerGetButton(ptr, b):
                    held.add(name)
            for name, axis in (("lefttrigger", 4), ("righttrigger", 5)):
                if s.SDL_GameControllerGetAxis(ptr, axis) > 25 * 327:
                    held.add(name)
            view = view or bool(s.SDL_GameControllerGetButton(ptr, BACK))
        return held, view

    def block_held(self):
        """Whatever is held now is ignored until it is released (a press that was a binding doesn't navigate)."""
        held, view = self.held_sources()
        words = {"a": "accept", "b": "back", "start": "play", "dpup": "up", "dpdown": "down", "dpleft": "left",
                 "dpright": "right"}
        self.blocked |= {words[h] for h in held if h in words} | ({"view"} if view else set())
        self.prev = set()

    def connected(self) -> bool:
        return bool(self.pads)
