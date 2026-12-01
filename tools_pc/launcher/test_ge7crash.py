"""The crash log's text: nothing personal survives, the issue link fits and escapes '+', the folder keeps 20.
    python3 tools_pc/launcher/test_ge7crash.py"""
import os
import shutil
import sys
import tempfile
import json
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

    def test_apple_layout(self):
        home = os.path.expanduser("~")
        frames = [{"imageOffset": 4096 + k, "symbol": "long_cpp_name" * 30 if k == 2 else f"fn{k}", "symbolLocation": k, "imageIndex": k % 2} for k in range(30)]
        body = {"procName": "Game", "pid": 4242, "procPath": home + "/Games/Game", "cpuType": "ARM-64", "parentProc": "launchd", "parentPid": 1,
                "captureTime": "2026-01-01 00:00:00", "modelCode": "Mac14,6", "osVersion": {"train": "macOS 27.3", "build": "26C5047e"}, "crashReporterKey": "SECRET-MACHINE-KEY",
                "exception": {"type": "EXC_BAD_ACCESS", "signal": "SIGSEGV", "codes": "0x1, 0x0"}, "termination": {"namespace": "SIGNAL", "code": 11, "indicator": "Segmentation fault: 11"},
                "faultingThread": 1, "threads": [{"queue": "com.apple.main-thread", "frames": frames[:1]},
                                                 {"triggered": True, "frames": frames, "threadState": {"x": [{"value": 1}, {"value": 2}], "pc": {"value": 19}}}],
                "usedImages": [{"base": 4294967296, "size": 65536, "uuid": "1b4e28ba-2fa1-11d2-883f-0016d3cca427", "name": "Game", "path": home + "/Games/Game"},
                               {"base": 6442450944, "size": 4096, "uuid": "0e6b2b51-0000-0000-0000-000000000000", "name": "libsystem_kernel.dylib", "path": "/usr/lib/x"}]}
        d = Path(tempfile.mkdtemp(dir=os.environ.get("CRASHLOG_TEST_DIR")))
        try:
            f = d / "Game-2026.ips"
            f.write_text('{"app_name":"Game"}\n' + json.dumps(body))
            full, start = crash.report("abc", "window", "crashed", [], crash.apple_text(f, "abc"), "last log line")
            for sec in ("Process:", "Path:", "Identifier:", "Version:", "Code Type:", "Date/Time:", "OS Version:", "Hardware Model:", "Exception Type:",
                        "Exception Codes:", "Termination Reason:", "Triggered by Thread:", "Thread 1 Crashed::", "Thread 0::  Dispatch queue: com.apple.main-thread",
                        "Thread 1 crashed with ARM Thread State (64-bit):", "Binary Images:", "<1b4e28ba-2fa1-11d2-883f-0016d3cca427>", "last log line"):
                self.assertIn(sec, full)
            for bad in ("SECRET-MACHINE-KEY", home, "Crashed:::", "long_cpp_name" * 10):
                self.assertNotIn(bad, full)
            self.assertIn("Thread 1 Crashed::", start)
            self.assertNotIn("Binary Images:", start)
            u = crash.issue_url("Crash: x", start)
            self.assertLessEqual(len(u), crash.URL_MAX)
            self.assertIn("clipboard", u)
        finally:
            shutil.rmtree(d)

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
