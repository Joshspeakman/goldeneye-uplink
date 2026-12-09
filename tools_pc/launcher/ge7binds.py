"""Keys and Buttons: the game's own key and controller bindings, edited in the launcher.

The game keeps them in data/ge007.ini, the same entries its F10 menu edits (port/src/input.c):

* [Input.Bind] <Action> = up to two keys or mouse buttons, SDL scancode names joined by a comma
  ("W,Up", "Mouse 3,Left Shift"). An empty first slot is written NONE ("NONE,Q"); NONE alone unbinds.
  The names are physical key positions (SDL scancodes), so a key is read from the keyboard's scan code,
  not from the letter the layout puts on it: on any layout the key pressed here is the key the game reads.
* [Input.Pad] <Action> = up to two controller sources ("lefttrigger,leftshoulder", "none"). They apply only
  while [Input] PadPreset = 3 (Custom); every other preset uses the default buttons, so changing one here
  switches the player's controller to Custom, starting from the buttons they had.

Only the first player's entries are edited (the launcher is one player's). Network matches use these too.
"""
from __future__ import annotations

import sys

# (label shown, [Input.Bind] key or None, [Input.Pad] key or None): the game's actions, keyboard and controller
# side by side where they are the same action (the F10 menu's names, port/src/optionsoverlay.c)
ACTIONS = [
    ("Move forward", "Forward", None),
    ("Move back", "Back", None),
    ("Strafe left", "StrafeLeft", None),
    ("Strafe right", "StrafeRight", None),
    ("Turn left", "TurnLeft", None),
    ("Turn right", "TurnRight", None),
    ("Fire", "Fire", "Fire"),
    ("Aim", "Aim", "Aim"),
    ("Use / back", "Cancel", "Use"),
    ("Next weapon", "Action", "NextWeapon"),
    ("Previous weapon", None, "PrevWeapon"),
    ("Reload", "Reload", "Reload"),
    ("Crouch", "Crouch", "Crouch"),
    ("Cycle gadget", None, "Gadget"),
    ("Lean left", "LeanLeft", None),
    ("Pause / watch", "Start", "Start"),
]

# what a fresh ini holds (kBindDefs with the PC layout kGepdPreset over it; kPadAct)
KEY_DEFAULTS = {"Forward": "W,Up", "Back": "S,Down", "StrafeLeft": "A", "StrafeRight": "D", "TurnLeft": "Left",
                "TurnRight": "Right", "Fire": "Mouse 1", "Aim": "Mouse 3,Left Shift", "Action": "Q", "Cancel": "E",
                "LeanLeft": "", "Start": "Return,Tab", "Reload": "R", "Crouch": "Left Ctrl"}
PAD_DEFAULTS = {"Fire": "righttrigger", "Aim": "lefttrigger,leftshoulder", "Use": "a", "Reload": "x",
                "Crouch": "leftstick,rightstick", "NextWeapon": "y", "PrevWeapon": "none", "Gadget": "b", "Start": "start"}
CUSTOM = 3                      # [Input] PadPreset: the per-action [Input.Pad] entries
BINDINGS_VERSION = 3            # [Input] BindingsVersion: the keys are in the game's current form (bindsVersion)
SLOTS = 2                       # INPUT_BIND_SLOTS
RESERVED = {"F10", "F12", "Escape"}   # the options menu, screenshots; Escape cancels here and opens the menu in the game

# SDL scancode (USB HID usage) -> the name SDL prints and reads back (checked against SDL 2.32's table)
NAMES = {**{4 + i: chr(ord("A") + i) for i in range(26)}, **{30 + i: str(i + 1) for i in range(9)}, 39: "0",
         40: "Return", 41: "Escape", 42: "Backspace", 43: "Tab", 44: "Space", 45: "-", 46: "=", 47: "[", 48: "]",
         49: "\\", 50: "#", 51: ";", 52: "'", 53: "`", 54: ",", 55: ".", 56: "/", 57: "CapsLock",
         **{58 + i: f"F{i + 1}" for i in range(12)}, 70: "PrintScreen", 71: "ScrollLock", 72: "Pause", 73: "Insert",
         74: "Home", 75: "PageUp", 76: "Delete", 77: "End", 78: "PageDown", 79: "Right", 80: "Left", 81: "Down",
         82: "Up", 83: "Numlock", 84: "Keypad /", 85: "Keypad *", 86: "Keypad -", 87: "Keypad +", 88: "Keypad Enter",
         **{89 + i: f"Keypad {i + 1}" for i in range(9)}, 98: "Keypad 0", 99: "Keypad .", 101: "Application",
         103: "Keypad =", **{104 + i: f"F{13 + i}" for i in range(12)},
         224: "Left Ctrl", 225: "Left Shift", 226: "Left Alt", 227: "Left GUI", 228: "Right Ctrl",
         229: "Right Shift", 230: "Right Alt", 231: "Right GUI"}

# PC scan codes (set 1; Qt's nativeScanCode on Windows, with 0x100 for the extended keys) -> SDL scancode.
# Linux key codes are the same numbers for this block (evdev = set 1), and X11/Wayland add 8.
_SET1 = {0x01: 41, **{0x02 + i: 30 + i for i in range(9)}, 0x0B: 39, 0x0C: 45, 0x0D: 46, 0x0E: 42, 0x0F: 43,
         0x10: 20, 0x11: 26, 0x12: 8, 0x13: 21, 0x14: 23, 0x15: 28, 0x16: 24, 0x17: 12, 0x18: 18, 0x19: 19,
         0x1A: 47, 0x1B: 48, 0x1C: 40, 0x1D: 224, 0x1E: 4, 0x1F: 22, 0x20: 7, 0x21: 9, 0x22: 10, 0x23: 11,
         0x24: 13, 0x25: 14, 0x26: 15, 0x27: 51, 0x28: 52, 0x29: 53, 0x2A: 225, 0x2B: 49, 0x2C: 29, 0x2D: 27,
         0x2E: 6, 0x2F: 25, 0x30: 5, 0x31: 17, 0x32: 16, 0x33: 54, 0x34: 55, 0x35: 56, 0x36: 229, 0x37: 85,
         0x38: 226, 0x39: 44, 0x3A: 57, **{0x3B + i: 58 + i for i in range(10)}, 0x46: 71, 0x47: 95, 0x48: 96,
         0x49: 97, 0x4A: 86, 0x4B: 92, 0x4C: 93, 0x4D: 94, 0x4E: 87, 0x4F: 89, 0x50: 90, 0x51: 91, 0x52: 98,
         0x53: 99, 0x56: 100, 0x57: 68, 0x58: 69}
WINDOWS = {**_SET1, 0x45: 72, 0x145: 83, 0x11C: 88, 0x11D: 228, 0x135: 84, 0x137: 70, 0x138: 230, 0x147: 74,
           0x148: 82, 0x149: 75, 0x14B: 80, 0x14D: 79, 0x14F: 77, 0x150: 81, 0x151: 78, 0x152: 73, 0x153: 76,
           0x15B: 227, 0x15C: 231, 0x15D: 101}
LINUX = {**{k + 8: v for k, v in _SET1.items()}, 69 + 8: 83, 96 + 8: 88, 97 + 8: 228, 98 + 8: 84, 99 + 8: 70,
         100 + 8: 230, 102 + 8: 74, 103 + 8: 82, 104 + 8: 75, 105 + 8: 80, 106 + 8: 79, 107 + 8: 77, 108 + 8: 81,
         109 + 8: 78, 110 + 8: 73, 111 + 8: 76, 117 + 8: 103, 119 + 8: 72, 125 + 8: 227, 126 + 8: 231, 127 + 8: 101}
# macOS virtual key codes (kVK_*; Qt's nativeVirtualKey there) -> SDL scancode
MAC = {0x00: 4, 0x01: 22, 0x02: 7, 0x03: 9, 0x04: 11, 0x05: 10, 0x06: 29, 0x07: 27, 0x08: 6, 0x09: 25, 0x0A: 100,
       0x0B: 5, 0x0C: 20, 0x0D: 26, 0x0E: 8, 0x0F: 21, 0x10: 28, 0x11: 23, 0x12: 30, 0x13: 31, 0x14: 32, 0x15: 33,
       0x16: 35, 0x17: 34, 0x18: 46, 0x19: 38, 0x1A: 36, 0x1B: 45, 0x1C: 37, 0x1D: 39, 0x1E: 48, 0x1F: 18, 0x20: 24,
       0x21: 47, 0x22: 12, 0x23: 19, 0x24: 40, 0x25: 15, 0x26: 13, 0x27: 52, 0x28: 14, 0x29: 51, 0x2A: 49, 0x2B: 54,
       0x2C: 56, 0x2D: 17, 0x2E: 16, 0x2F: 55, 0x30: 43, 0x31: 44, 0x32: 53, 0x33: 42, 0x35: 41, 0x36: 231,
       0x37: 227, 0x38: 225, 0x39: 57, 0x3A: 226, 0x3B: 224, 0x3C: 229, 0x3D: 230, 0x3E: 228, 0x40: 108, 0x41: 99,
       0x43: 85, 0x45: 87, 0x47: 83, 0x4B: 84, 0x4C: 88, 0x4E: 86, 0x4F: 109, 0x50: 110, 0x51: 103, 0x52: 98,
       0x53: 89, 0x54: 90, 0x55: 91, 0x56: 92, 0x57: 93, 0x58: 94, 0x59: 95, 0x5A: 111, 0x5B: 96, 0x5C: 97,
       0x60: 62, 0x61: 63, 0x62: 64, 0x63: 60, 0x64: 65, 0x65: 66, 0x67: 68, 0x69: 104, 0x6A: 107, 0x6B: 105,
       0x6D: 67, 0x6F: 69, 0x71: 106, 0x72: 73, 0x73: 74, 0x74: 75, 0x75: 76, 0x76: 61, 0x77: 77, 0x78: 59,
       0x79: 78, 0x7A: 58, 0x7B: 80, 0x7C: 79, 0x7D: 81, 0x7E: 82}

# controller sources the game reads (kPadSrc), in the order a button press is looked for
PAD_SOURCES = ["a", "b", "x", "y", "leftshoulder", "rightshoulder", "lefttrigger", "righttrigger", "leftstick",
               "rightstick", "start", "dpup", "dpdown", "dpleft", "dpright"]
PAD_NAMES = {"a": "A", "b": "B", "x": "X", "y": "Y", "leftshoulder": "LB", "rightshoulder": "RB",
             "lefttrigger": "LT", "righttrigger": "RT", "leftstick": "Left stick press", "rightstick": "Right stick press",
             "start": "Start", "dpup": "D-pad up", "dpdown": "D-pad down", "dpleft": "D-pad left", "dpright": "D-pad right"}
MOUSE_NAMES = {1: "Left mouse button", 2: "Middle mouse button", 3: "Right mouse button", 4: "Mouse button 4",
               5: "Mouse button 5"}
_SHOWN = {"Return": "Enter", "Left GUI": "Left Command" if sys.platform == "darwin" else "Left Windows",
          "Right GUI": "Right Command" if sys.platform == "darwin" else "Right Windows",
          "Left Alt": "Left Option" if sys.platform == "darwin" else "Left Alt",
          "Right Alt": "Right Option" if sys.platform == "darwin" else "Right Alt"}


# macOS sends a modifier key on its own with no key code (nativeVirtualKey 0, which is also A's): which one it
# was is in the device bits of the event's modifier flags (QKeyEvent.nativeModifiers), by Qt's key for it
_QT_SHIFT, _QT_CONTROL, _QT_META, _QT_ALT, _QT_CAPS, _QT_A = 0x01000020, 0x01000021, 0x01000022, 0x01000023, 0x01000024, 0x41
_MAC_SIDES = {_QT_SHIFT: ((0x2, 225), (0x4, 229)),          # Shift
              _QT_META: ((0x1, 224), (0x2000, 228)),         # Control (Qt calls it Meta on a Mac)
              _QT_ALT: ((0x20, 226), (0x40, 230)),           # Option
              _QT_CONTROL: ((0x8, 227), (0x10, 231))}        # Command (Qt calls it Control on a Mac)


def key_token(native_scan: int, native_virtual: int, qt_key: int = 0, native_mods: int = 0,
              platform: str = sys.platform) -> str | None:
    """The game's name for a key, from the event's native codes (QKeyEvent.nativeScanCode, nativeVirtualKey,
    key and nativeModifiers)."""
    if platform == "darwin":
        if qt_key in _MAC_SIDES:
            sides = [code for bit, code in _MAC_SIDES[qt_key] if native_mods & bit]
            code = sides[0] if len(sides) == 1 else _MAC_SIDES[qt_key][0][1]
        elif qt_key == _QT_CAPS:
            code = 57
        elif native_virtual == 0 and qt_key not in (_QT_A, 0):
            code = None                                     # no key code and not A: a key the table doesn't know
        else:
            code = MAC.get(native_virtual)
    elif platform == "win32":
        if native_scan & 0xFF00 == 0xE000:              # Qt 6 marks an extended key 0xE0xx (Right Ctrl 0xE01D)
            native_scan = 0x100 | (native_scan & 0xFF)
        code = WINDOWS.get(native_scan)
    else:
        code = LINUX.get(native_scan)
    if code is None:
        return None
    return NAMES.get(code, f"SC:{code}")


def mouse_token(button: int) -> str | None:
    """SDL's mouse button number (1 left, 2 middle, 3 right, 4 and 5 the side buttons) as the game writes it."""
    return f"Mouse {button}" if 1 <= button <= 5 else None


def show_key(token: str | None) -> str:
    if not token:
        return ""
    if token.startswith("Mouse ") and token[6:].isdigit():
        return MOUSE_NAMES.get(int(token[6:]), token)
    if token.startswith("SC:"):
        return "Key " + token[3:]
    return _SHOWN.get(token, token)


def show_pad(source: str | None) -> str:
    return PAD_NAMES.get(source or "", "")


def split(text: str, pad: bool) -> list[str | None]:
    """'W,Up' -> ['W', 'Up']; 'NONE,Q' -> [None, 'Q']; '' or 'NONE' -> [None, None]. Only the first two count."""
    out: list[str | None] = []
    for part in (text or "").split(","):
        part = part.strip()
        if pad:
            part = part.lower()
        out.append(None if not part or part.lower() == "none" or (pad and part not in PAD_NAMES) else part)
    out = (out + [None, None])[:SLOTS]
    return out


def join(slots: list[str | None], pad: bool) -> str:
    empty = "none" if pad else "NONE"
    if not any(slots):
        return empty
    if slots[1] is None:
        return slots[0]
    return f"{slots[0] or empty},{slots[1]}"


class Bindings:
    """The first player's keys and controller buttons as the ini has them; changed in place, written back by write()."""

    def __init__(self, ini):
        self.load(ini)

    def load(self, ini):
        self.keys = {k: split(ini.get("Input.Bind", k, KEY_DEFAULTS[k]) if self._has(ini, "Input.Bind", k)
                              else KEY_DEFAULTS[k], False) for k in KEY_DEFAULTS}
        self.preset = ini.get_int("Input", "PadPreset", 0)
        custom = self.preset == CUSTOM
        self.pads = {k: split(ini.get("Input.Pad", k, PAD_DEFAULTS[k]) if custom and self._has(ini, "Input.Pad", k)
                              else PAD_DEFAULTS[k], True) for k in PAD_DEFAULTS}
        # no key entries and no BindingsVersion: the game hasn't written its keys yet (a new install)
        self.fresh = (not any(self._has(ini, "Input.Bind", k) for k in KEY_DEFAULTS)
                      and not self._has(ini, "Input", "BindingsVersion"))
        self.keys_changed, self.pads_changed = set(), set()

    @staticmethod
    def _has(ini, section, key):
        return ini._find(section, key)[0] is not None

    # -------------------------------------------------------------- changes
    def set_key(self, action: str, slot: int, token: str | None) -> str | None:
        """Bind a key or mouse button to one slot. A key bound elsewhere moves here; returns a sentence saying so."""
        moved = None
        if token:
            for other, slots in self.keys.items():
                for k, t in enumerate(slots):
                    if t == token and (other, k) != (action, slot):
                        slots[k] = None
                        self.keys_changed.add(other)
                        moved = f"{show_key(token)} was {label_of(other, False)}'s: it is this action's now."
        self.keys[action][slot] = token
        self.keys_changed.add(action)
        return moved

    def set_pad(self, action: str, slot: int, source: str | None) -> str | None:
        moved = None
        if source:
            for other, slots in self.pads.items():
                for k, t in enumerate(slots):
                    if t == source and (other, k) != (action, slot):
                        slots[k] = None
                        self.pads_changed.add(other)
                        moved = f"{show_pad(source)} was {label_of(other, True)}'s: it is this action's now."
        self.pads[action][slot] = source
        self.pads_changed.add(action)
        if action == "Start" and not any(self.pads["Start"]):
            moved = "The game keeps Start on the Start button when nothing else pauses."
        return moved

    def reset(self):
        for k, v in KEY_DEFAULTS.items():
            if self.keys[k] != split(v, False):
                self.keys[k] = split(v, False)
                self.keys_changed.add(k)
        for k, v in PAD_DEFAULTS.items():
            if self.pads[k] != split(v, True):
                self.pads[k] = split(v, True)
                self.pads_changed.add(k)

    @property
    def pad_custom(self) -> bool:
        return self.preset == CUSTOM or bool(self.pads_changed)

    def write(self, ini):
        """Into the ini: only the actions changed here; a controller change also sets PadPreset to Custom.
        Into a new install's ini every key goes in, marked BindingsVersion 3: without that mark the game's
        first start takes the keys for an old ini and adds the mouse buttons back to Fire and Aim
        (inputMigrateBinds, port/src/input.c)."""
        if self.fresh and self.keys_changed:
            self.keys_changed = set(KEY_DEFAULTS)
            ini.set("Input", "BindingsVersion", BINDINGS_VERSION)
            self.fresh = False
        for k in sorted(self.keys_changed):
            ini.set("Input.Bind", k, join(self.keys[k], False))
        if self.pads_changed:
            if self.preset != CUSTOM:
                # Custom starts from the buttons the player had (every other preset uses the defaults)
                for k in PAD_DEFAULTS:
                    ini.set("Input.Pad", k, join(self.pads[k], True))
                ini.set("Input", "PadPreset", CUSTOM)
                self.preset = CUSTOM
            else:
                for k in sorted(self.pads_changed):
                    ini.set("Input.Pad", k, join(self.pads[k], True))
        self.keys_changed, self.pads_changed = set(), set()


def label_of(key: str, pad: bool) -> str:
    return next(label for label, k, p in ACTIONS if (p if pad else k) == key)
