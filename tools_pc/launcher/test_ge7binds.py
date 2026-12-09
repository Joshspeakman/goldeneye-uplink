"""Keys and Buttons: a key's native code gives the game's name for it on each system, and keys set in a new
install's ini stay as set when the game first starts.
    python3 tools_pc/launcher/test_ge7binds.py"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ge7binds as binds  # noqa: E402
from ge7data import Ini  # noqa: E402


def win(scan):
    return binds.key_token(scan, 0, platform="win32")


class WindowsKeys(unittest.TestCase):
    def test_extended_both_forms(self):
        # Qt 6 sends an extended key as 0xE0xx; 0x1xx (the extended bit as bit 8) reads the same
        for e0, name in [(0xE01D, "Right Ctrl"), (0xE038, "Right Alt"), (0xE01C, "Keypad Enter"),
                         (0xE035, "Keypad /"), (0xE048, "Up"), (0xE050, "Down"), (0xE04B, "Left"), (0xE04D, "Right"),
                         (0xE047, "Home"), (0xE04F, "End"), (0xE049, "PageUp"), (0xE051, "PageDown"),
                         (0xE052, "Insert"), (0xE053, "Delete"), (0xE05B, "Left GUI"), (0xE05C, "Right GUI"),
                         (0xE05D, "Application"), (0xE045, "Numlock")]:
            self.assertEqual(win(e0), name, hex(e0))
            self.assertEqual(win(0x100 | (e0 & 0xFF)), name, hex(e0))

    def test_plain_set1(self):
        for scan, name in [(0x1E, "A"), (0x25, "K"), (0x02, "1"), (0x1D, "Left Ctrl"), (0x2A, "Left Shift"),
                           (0x36, "Right Shift"), (0x38, "Left Alt"), (0x39, "Space"), (0x1C, "Return"),
                           (0x4C, "Keypad 5"), (0x52, "Keypad 0"), (0x37, "Keypad *"), (0x45, "Pause"), (0x3B, "F1")]:
            self.assertEqual(win(scan), name, hex(scan))

    def test_unknown(self):
        self.assertIsNone(win(0))
        self.assertIsNone(win(0xE0FF))


class LinuxKeys(unittest.TestCase):
    def test_x11_keycodes(self):
        # X11 key codes as Qt reports them under WSLg (evdev + 8)
        for code, name in [(0x2D, "K"), (0x25, "Left Ctrl"), (0x69, "Right Ctrl"), (0x32, "Left Shift"),
                           (0x3E, "Right Shift"), (0x40, "Left Alt"), (0x6C, "Right Alt"), (0x68, "Keypad Enter"),
                           (0x6A, "Keypad /"), (0x54, "Keypad 5"), (0x6F, "Up"), (0x71, "Left"), (0x6E, "Home"),
                           (0x70, "PageUp"), (0x76, "Insert"), (0x77, "Delete"), (0x73, "End"), (0x75, "PageDown"),
                           (0x87, "Application")]:
            self.assertEqual(binds.key_token(code, 0, platform="linux"), name, hex(code))


class NewInstall(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "ge007.ini"

    def tearDown(self):
        self.dir.cleanup()

    def test_new_ini_gets_every_key_and_the_version(self):
        ini = Ini(self.path)
        b = binds.Bindings(ini)
        self.assertTrue(b.fresh)
        b.set_key("Crouch", 1, "Mouse 1")        # Left mouse button moves from Fire
        b.write(ini)
        ini.save()
        ini = Ini(self.path)
        self.assertEqual(ini.get_int("Input", "BindingsVersion"), binds.BINDINGS_VERSION)
        self.assertEqual(ini.get("Input.Bind", "Fire"), "NONE")
        self.assertEqual(ini.get("Input.Bind", "Crouch"), "Left Ctrl,Mouse 1")
        for k in binds.KEY_DEFAULTS:
            self.assertIsNotNone(ini._find("Input.Bind", k)[0], k)

    def test_ini_the_game_wrote_changes_only_what_changed(self):
        self.path.write_text("[Input]\nBindingsVersion = 3\n\n[Input.Bind]\nFire = Mouse 1\nAim = Mouse 3,Left Shift\n")
        ini = Ini(self.path)
        b = binds.Bindings(ini)
        self.assertFalse(b.fresh)
        b.set_key("Reload", 1, "Mouse 5")
        b.write(ini)
        ini.save()
        text = self.path.read_text()
        self.assertIn("Reload = R,Mouse 5", text)
        self.assertNotIn("Forward", text)

    def test_old_ini_without_version_is_not_new(self):
        # an ini from before BindingsVersion: the game's own migration still runs on it
        self.path.write_text("[Input.Bind]\nFire = Left Ctrl\n")
        ini = Ini(self.path)
        b = binds.Bindings(ini)
        self.assertFalse(b.fresh)
        b.set_key("Reload", 1, "Mouse 5")
        b.write(ini)
        ini.save()
        self.assertNotIn("BindingsVersion", self.path.read_text())


if __name__ == "__main__":
    unittest.main()
