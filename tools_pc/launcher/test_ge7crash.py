"""The crash log's text: nothing personal survives, the issue link fits and escapes '+', the folder keeps 20.
    python3 tools_pc/launcher/test_ge7crash.py"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ge7crash as crash  # noqa: E402


class CrashLogTest(unittest.TestCase):
    def test_scrub(self):
        # invented values stand in for the player's: home, account, full name, computer name
        t = crash.scrub("open /Users/mpatel/Games/a.dat by mpatel (Mira Patel) on Miras-MacBook-Pro.local; join 192.168.1.20 and 127.0.0.1; "
                        "/Volumes/Mira's Disk/x; mira@example.com; a4:83:e7:12:34:56; 1B4E28BA-2FA1-11D2-883F-0016D3CCA427; "
                        r"C:\Users\mpatel2\AppData; metal mpatelx",
                        home="/Users/mpatel", user="mpatel", full_name="Mira Patel", host="Miras-MacBook-Pro.local")
        for bad in ("/Users/mpatel", "by mpatel", "Mira Patel", "Miras-MacBook", "192.168.1.20", "Mira's Disk", "mira@example.com",
                    "a4:83:e7", "1B4E28BA", "mpatel2"):
            self.assertNotIn(bad, t)
        for kept in ("~/Games/a.dat", "127.0.0.1", "mpatelx"):
            self.assertIn(kept, t)

    def test_compose_has_no_home(self):
        text = crash.compose("abc", "Window", crash.ended(-11), ["Crash: x"], None, f"loading {os.path.expanduser('~')}/x\nlast line")
        self.assertNotIn(os.path.expanduser("~"), text)
        self.assertIn("SIGSEGV", text)
        self.assertIn("last line", text)

    def test_issue_url(self):
        u = crash.issue_url("Crash: a + b", "  frame + 0x10 & more text here\n" * 400)
        self.assertLessEqual(len(u), crash.URL_MAX)
        self.assertIn("title=Crash%3A%20a%20%2B%20b", u)
        self.assertIn("%2B%200x10%20%26", u)

    def test_keeps_twenty(self):
        d = Path(tempfile.mkdtemp(dir=os.environ.get("CRASHLOG_TEST_DIR")))
        try:
            (d / "crash-logs").mkdir()
            for k in range(25):
                (d / "crash-logs" / f"crash-2020-01-01_00-00-{k:02d}.txt").write_text("old")
            self.assertIsNotNone(crash.save("new", d))
            left = os.listdir(d / "crash-logs")
            self.assertEqual(len(left), crash.KEPT)
            self.assertNotIn("crash-2020-01-01_00-00-05.txt", left)
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
