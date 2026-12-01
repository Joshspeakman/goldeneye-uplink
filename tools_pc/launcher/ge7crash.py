"""The crash log (Files, "Keep a crash log": on unless the player turns it off).

When the game stops unexpectedly the launcher writes a short text report, saves it in the data folder's crash-logs
folder (the newest 20 kept), shows it, and offers to send it. What goes in is what helps find the fault and nothing
about the player: the game and its build, how it ended, the system's crash summary (the faulting thread's first frames,
macOS) when it died on a signal, the system and machine, the display options, and the end of the game's log. The home
folder, the account and full name, the computer's name, drive names, network and hardware addresses are replaced
wherever they appear. Nothing leaves the computer by itself: Send report opens a GitHub issue page with the text filled
in, which the player reads and submits (or closes) in the browser.
"""
from __future__ import annotations

import datetime
import getpass
import json
import os
import platform
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

REPOSITORY = "Joshspeakman/goldeneye-uplink"   # where Send report files the report (GitHub issues)
GAME = "GoldenEye 007"
KEPT, FRAMES, LOG_LINES, URL_MAX = 20, 14, 30, 7600
TOGGLE = "Keep a crash log"
NOTE = "Nothing personal; sent only if you press Send report"
CAPTION = ("If the game stops unexpectedly, a short log is saved and shown to you, with a button to send it as a report. "
           "It holds the game and its version, the error and where it stopped, your system version and computer model. "
           "Nothing personal is collected: no name, no files, no game media. Nothing is sent unless you press Send report.")


def _full_name():
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0]
    except Exception:
        return ""


def _word(w):
    return r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])"


def scrub(text, home=None, user=None, full_name=None, host=None):
    """Everything that could say who or where the player is, replaced (the real values by default)."""
    home = os.path.expanduser("~") if home is None else home
    user = getpass.getuser() if user is None else user
    full_name = _full_name() if full_name is None else full_name
    host = socket.gethostname() if host is None else host
    s = text
    if len(home) > 1:
        s = s.replace(home, "~")
        if os.sep == "\\":
            s = s.replace(home.replace("\\", "/"), "~")
    if len(user) > 1:
        s = re.sub(re.escape("/Users/" + user), "~", s, flags=re.I)
        s = re.sub(re.escape("/home/" + user), "~", s, flags=re.I)
        s = re.sub(_word(user), "user", s, flags=re.I)
    if len(full_name) > 2:
        s = re.sub(_word(full_name), "user", s, flags=re.I)
    if len(host) > 1:
        s = re.sub(_word(host), "this-computer", s, flags=re.I)
        bare = host[:-6] if host.endswith(".local") else host
        if len(bare) > 2:
            s = re.sub(_word(bare), "this-computer", s, flags=re.I)
    s = re.sub(r"(/Users|/home)/[^/\s]+", r"\1/someone", s)
    s = re.sub(r"[A-Za-z]:\\Users\\[^\\\s]+", r"C:\\Users\\someone", s)
    s = re.sub(r"/Volumes/[^/\n]+", "/Volumes/drive", s)
    s = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "(e-mail)", s)
    s = re.sub(r"(?<![0-9.])(?!(?:127\.0\.0\.1|0\.0\.0\.0)(?![0-9.]))(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9.])", "(address)", s)
    s = re.sub(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])", "(hardware address)", s)
    s = re.sub(r"(?<![<0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}", "(id)", s)   # (a binary image's <uuid> is kept)
    return s


def system_summary(process, since):
    """macOS: the exception and the faulting thread's first frames from the diagnostic report the system wrote for
    `process` after `since` (seconds since the epoch). Nothing else of that file is used."""
    folder = Path.home() / "Library/Logs/DiagnosticReports"
    if sys.platform != "darwin" or not folder.is_dir():
        return None
    files = [f for f in folder.glob(process + "-*.ips") if f.stat().st_mtime >= since - 2]
    if not files:
        return None
    try:
        text = max(files, key=lambda f: f.name).read_text(encoding="utf-8", errors="replace")
        body = json.loads(text[text.index("\n"):])
    except (OSError, ValueError):
        return None
    lines = []
    ex = body.get("exception") or {}
    if ex:
        lines.append("Exception: " + " ".join(str(ex[k]) for k in ("type", "signal", "subtype") if isinstance(ex.get(k), str)))
    term = body.get("termination") or {}
    if isinstance(term.get("indicator"), str):
        lines.append("Termination: " + term["indicator"])
    images = [i.get("name", "?") for i in body.get("usedImages", [])]
    threads = body.get("threads", [])
    fault = body.get("faultingThread")
    if not isinstance(fault, int):
        fault = next((k for k, t in enumerate(threads) if t.get("triggered")), 0)
    if 0 <= fault < len(threads):
        lines.append(f"Faulting thread {fault}:")
        for i, fr in enumerate(threads[fault].get("frames", [])[:FRAMES]):
            ii = fr.get("imageIndex", -1)
            image = images[ii] if isinstance(ii, int) and 0 <= ii < len(images) else "?"
            sym = fr.get("symbol") or hex(fr.get("imageOffset", 0))
            sym = sym if len(sym) <= 96 else sym[:96] + "…"      # (C++ names can run to thousands)
            lines.append(f"  {i}  {image}  {sym} + {fr.get('symbolLocation', 0)}")
    return "\n".join(lines) or None


def wait_for_summary(process, since, seconds=12.0):
    end = time.time() + seconds
    while time.time() < end:
        s = system_summary(process, since)
        if s:
            return s
        time.sleep(0.5)
    return None


def ips_path(process, since, pid=0):
    """macOS: the newest report the system wrote (.ips) for `process` (and `pid`, when not 0) since `since`."""
    folder = Path.home() / "Library/Logs/DiagnosticReports"
    if sys.platform != "darwin" or not folder.is_dir():
        return None
    best = None
    for f in folder.glob(process + "-*.ips"):
        if f.stat().st_mtime < since - 5 or (best and f.stat().st_mtime <= best.stat().st_mtime):
            continue
        if pid and (_ips_body(f) or {}).get("pid") != pid:
            continue
        best = f
    return best


def _ips_body(f):
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
        return json.loads(text[text.index("\n"):])
    except (OSError, ValueError):
        return None


def apple_text(f, version):
    """The .ips as Apple shows it: the process, the exception, every thread's backtrace, the crashed thread's registers
    and the binary images. Returns (the whole text, its start up to the crashed thread's backtrace); the machine's
    identifiers in the file (the crash reporter key, boot and sleep ids) are left out."""
    b = _ips_body(f)
    if not b:
        return None
    s = lambda v: "" if v is None else str(v)   # noqa: E731
    L = []

    def kv(k, v):
        if v:
            L.append(f"{k + ':':<23}{v}")
    bi, osv = b.get("bundleInfo") or {}, b.get("osVersion") or {}
    kv("Process", f"{s(b.get('procName'))} [{s(b.get('pid'))}]"); kv("Path", s(b.get("procPath")))
    kv("Identifier", s(bi.get("CFBundleIdentifier")) or s(b.get("procName"))); kv("Version", version or s(bi.get("CFBundleShortVersionString")))
    kv("Code Type", f"{s(b.get('cpuType'))} ({'Translated' if b.get('translated') else 'Native'})")
    kv("Parent Process", f"{s(b.get('parentProc'))} [{s(b.get('parentPid'))}]"); kv("Date/Time", s(b.get("captureTime"))); kv("Launch Time", s(b.get("procLaunch")))
    kv("OS Version", f"{s(osv.get('train'))} ({s(osv.get('build'))})"); kv("Hardware Model", s(b.get("modelCode"))); L.append("")
    ex = b.get("exception") or {}
    kv("Exception Type", f"{s(ex.get('type'))} ({s(ex.get('signal'))})"); kv("Exception Codes", s(ex.get("codes"))); kv("Exception Subtype", s(ex.get("subtype")))
    te = b.get("termination")
    if te:
        kv("Termination Reason", f"Namespace {s(te.get('namespace'))}, Code {s(te.get('code'))} {s(te.get('indicator'))}")
    for _, msgs in (b.get("asi") or {}).items():
        for m in msgs if isinstance(msgs, list) else []:
            L.append("Application Specific Information: " + s(m))
    images, threads = b.get("usedImages", []), b.get("threads", [])
    fault = b.get("faultingThread")
    if not isinstance(fault, int):
        fault = next((k for k, t in enumerate(threads) if t.get("triggered")), -1)
    L.append(""); kv("Triggered by Thread", str(fault)); L.append("")
    start_end = len(L)
    for t, th in enumerate(threads):
        extra = ("  Dispatch queue: " + th["queue"]) if th.get("queue") else (" " + th["name"]) if th.get("name") else ""
        L.append(f"Thread {t}{' Crashed' if t == fault else ''}::{extra}")
        for i, fr in enumerate(th.get("frames", [])):
            ii = fr.get("imageIndex", -1)
            im = images[ii] if isinstance(ii, int) and 0 <= ii < len(images) else {}
            base, off = im.get("base", 0), fr.get("imageOffset", 0)
            sym = s(fr.get("symbol"))
            sym = sym if len(sym) <= 96 else sym[:96] + "…"      # (C++ names can run to thousands)
            where = f"{sym} + {fr.get('symbolLocation', 0)}" if sym else f"{base:#x} + {off}"
            L.append(f"{i:<4}{(s(im.get('name')) or '???'):<30}\t0x{base + off:016x} {where}")
        L.append("")
        if t == fault:
            start_end = len(L)
    ts = threads[fault].get("threadState") if 0 <= fault < len(threads) else None
    if ts:
        L.append(f"Thread {fault} crashed with ARM Thread State (64-bit):")
        x, row = ts.get("x", []), ""
        for i, r in enumerate(x):
            row += f"{'x' + str(i):>6}: 0x{r.get('value', 0):016x}"
            if i % 4 == 3 or i + 1 == len(x):
                L.append("  " + row); row = ""
        r2 = "".join(f"{k:>6}: 0x{ts[k].get('value', 0):016x}" for k in ("fp", "lr", "sp", "pc", "cpsr") if isinstance(ts.get(k), dict))
        if r2:
            L.append("  " + r2)
        r3 = ""
        if isinstance(ts.get("far"), dict):
            r3 += f"   far: 0x{ts['far'].get('value', 0):016x}"
        if isinstance(ts.get("esr"), dict):
            r3 += f"  esr: 0x{ts['esr'].get('value', 0):016x} {s(ts['esr'].get('description'))}"
        if r3:
            L.append("  " + r3)
        L.append("")
    L.append("Binary Images:")
    for im in images:
        base, size = im.get("base", 0), im.get("size", 0)
        L.append(f"{base:>#18x} - {base + max(size - 1, 0):>#18x} {s(im.get('name')) or '???'} ({s(im.get('CFBundleShortVersionString')) or '*'}) <{s(im.get('uuid'))}> {s(im.get('path'))}")
    return "\n".join(L), "\n".join(L[:start_end])


def report(build, options, end, details, apple, log):
    """The report: our head, the macOS report in Apple's layout, the end of the game's log. Returns (whole, start)."""
    os_line, mac = _machine()
    head = [f"{GAME}: crash report", "", f"Game: {GAME}", f"Build: {build}", f"System: {os_line}", f"Computer: {mac}",
            f"Options: {options}", "", f"Ended: {end}"] + ["  " + d for d in details if d]
    full, start = list(head), list(head)
    if apple:
        full += ["", "---- The report macOS wrote for this crash ----", "", apple[0]]
        start += ["", "---- The report macOS wrote for this crash (its start) ----", "", apple[1]]
    tail = [l for l in log.splitlines() if l.strip()][-LOG_LINES:]
    if tail:
        full += ["", "Session log (last lines):"] + tail
    full += ["", "Nothing personal is in this report: no name, no files, no game media."]
    return scrub("\n".join(full)), scrub("\n".join(start))


def _machine():
    if sys.platform == "darwin":
        def ctl(name):
            try:
                return subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, timeout=5).stdout.strip()
            except Exception:
                return "?"
        return f"macOS {platform.mac_ver()[0]}", f"{ctl('hw.model')} ({ctl('machdep.cpu.brand_string')})"
    return f"{platform.system()} {platform.release()}", f"{platform.machine()} ({platform.processor() or '?'})"


def ended(code):
    """How the run ended, from the game's exit code (negative: the signal that ended it)."""
    if code is not None and code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = "signal"
        return f"crashed on signal {-code} ({name})"
    if code is not None and code >= 0xC0000000:
        return f"ended with exception {code:#010x}"
    return f"exit status {code}"


def compose(build, options, end, details, system, log):
    os_line, mac = _machine()
    lines = [f"{GAME}: crash report", "", f"Game: {GAME}", f"Build: {build}", f"System: {os_line}", f"Computer: {mac}",
             f"Options: {options}", "", f"Ended: {end}"]
    lines += ["  " + d for d in details if d]
    if system:
        lines += ["", system]
    tail = [l for l in log.splitlines() if l.strip()][-LOG_LINES:]
    if tail:
        lines += ["", "Session log (last lines):"] + tail
    lines += ["", "Nothing personal is in this report: no name, no files, no game media."]
    return scrub("\n".join(lines))


def save(text, data: Path):
    """Saved in <data>/crash-logs, the newest KEPT kept."""
    folder = data / "crash-logs"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / ("crash-" + datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + ".txt")
        f.write_text(text, encoding="utf-8")
        old = sorted((p for p in folder.glob("*.txt")), key=lambda p: p.name[-23:], reverse=True)
        for extra in old[KEPT:]:
            try:
                extra.unlink()
            except OSError:
                pass
        return f
    except OSError:
        return None


def _escape(s):
    return urllib.parse.quote(s, safe="-._~")      # '+', '&' and '=' escaped too ('+' would read as a space)


def issue_url(title, text):
    """The GitHub page that files the report: a new issue with the title and text filled in, for the player to submit,
    kept under the length GitHub accepts by cutting the log."""
    base = f"https://github.com/{REPOSITORY}/issues/new?labels=crash&title={_escape(title)}&body="
    tail = "\n```\n\nThe full report is on your clipboard (Send report copied it): paste it here.\n\nWhat were you doing when it stopped? (optional)\n"
    body, keep = "```\n" + text + tail, len(text)
    while len(base) + len(_escape(body)) > URL_MAX and keep > 200:
        keep = keep * 4 // 5
        body = "```\n" + text[:keep] + "\n… (cut: the whole log is in the game's crash-logs folder)" + tail
    return base + _escape(body)


def title(why):
    why = why if len(why) <= 90 else why[:90] + "…"
    return scrub(f"Crash: {GAME}: {why}")


def present(parent, heading, text, why, file, start=None):
    """The window a crash brings up: the log as saved, and what to do with it."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices, QFont, QGuiApplication
    from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout
    d = QDialog(parent)
    d.setWindowTitle(f"{GAME} crash log")
    d.resize(640, 520)
    lay = QVBoxLayout(d)
    h = QLabel(heading)
    f = h.font(); f.setBold(True); f.setPointSize(f.pointSize() + 4); h.setFont(f)
    lay.addWidget(h)
    about = QLabel("This is the crash log that was saved: the game, the error, and (on macOS) the report the system wrote for this "
                   "crash, with every thread. Nothing personal is in it: no name, no files, no game media.")
    about.setWordWrap(True); lay.addWidget(about)
    box = QPlainTextEdit(text); box.setReadOnly(True)
    mono = QFont("Menlo" if sys.platform == "darwin" else "Consolas" if os.name == "nt" else "monospace"); mono.setStyleHint(QFont.Monospace)
    box.setFont(mono); lay.addWidget(box, 1)
    send_note = QLabel("Send report copies the whole report to your clipboard and opens a GitHub page with its start filled in: "
                       "paste the rest there, read it, and choose whether to submit it. Nothing is sent before that.")
    send_note.setWordWrap(True); lay.addWidget(send_note)
    row = QHBoxLayout(); lay.addLayout(row)
    copy = QPushButton("Copy"); copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(text)); row.addWidget(copy)
    if file:
        show = QPushButton("Show the file")
        show.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(file.parent))))
        row.addWidget(show)
    row.addStretch(1)
    close = QPushButton("Close"); close.clicked.connect(d.accept); row.addWidget(close)
    send = QPushButton("Send report…"); send.setDefault(True)
    def do_send():
        QGuiApplication.clipboard().setText(text)                # the whole report, to paste on the issue page
        url = issue_url(title(why), start or text)
        if os.environ.get("CRASHLOG_TEST_SEND"):                 # (tests: the link written to that file, not opened)
            Path(os.environ["CRASHLOG_TEST_SEND"]).write_text(url)
        else:
            QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii")))
    send.clicked.connect(do_send)
    row.addWidget(send)
    d.exec()


def ask(parent, on):
    """The option, asked with its wording in full: returns the choice."""
    from PySide6.QtWidgets import QCheckBox, QMessageBox
    m = QMessageBox(parent)
    m.setWindowTitle("Crash Log"); m.setText("Crash Log"); m.setInformativeText(CAPTION)
    box = QCheckBox(TOGGLE); box.setChecked(on); m.setCheckBox(box)
    m.addButton("Done", QMessageBox.AcceptRole)
    m.exec()
    return box.isChecked()
