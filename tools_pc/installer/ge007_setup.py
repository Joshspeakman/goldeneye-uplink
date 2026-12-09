"""GoldenEye 007 PC port (network play build): portable installer for Windows.

One exe, no administrator rights, no registry: it unpacks the game and its launcher into a folder of your
choice (by default %LOCALAPPDATA%\\Programs\\GoldenEye 007), copies your own game file (ROM) into it, and
adds shortcuts. The folder is the whole install: move it or delete it as you like. Running the installer
again over an install replaces the program files and keeps data\\ (your game file, settings and saves).

The game file is never part of this installer. Put your GoldenEye 007 (US) .z64 next to the installer and it
is picked up by itself, or browse to it; .v64 and .n64 dumps of the same cartridge are converted.

    GoldenEye-007-Netplay-Setup.exe [--dir <folder>] [--rom <file>] [--silent]
                                    [--no-shortcuts] [--no-launch] [--wait-pid <id>]

--wait-pid: the launcher's Update starts the installer this way and quits; the installer waits (up to a
minute) for that process to end before it replaces the files.

Built by build_setup.py, which packs the program files as payload.zip beside this script.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

APP = "GoldenEye 007"
LAUNCHER = "GoldenEye Launcher.exe"
GAME = "ge007.x86_64.exe"
ROM_NAME = "ge007.ntsc-final.z64"
ROM_SHA1 = "abe01e4aeb033b6c0836819f549c791b26cfde83"       # GoldenEye 007, NTSC-U (docs: tools_pc/dist/README.md.in)
ROM_SIZE = 12 * 1024 * 1024
CREATE_NO_WINDOW = 0x08000000

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
SELF_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def default_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Programs" / APP


def to_z64(data: bytes) -> bytes:
    """A cartridge dump in any of the three byte orders, as .z64 (big-endian)."""
    head = data[:4]
    if head == b"\x80\x37\x12\x40":
        return data
    if head == b"\x37\x80\x40\x12":                      # .v64: bytes swapped in pairs
        out = bytearray(data)
        out[0::2], out[1::2] = data[1::2], data[0::2]
        return bytes(out)
    if head == b"\x40\x12\x37\x80":                      # .n64: little-endian words
        out = bytearray(len(data))
        for i in range(4):
            out[i::4] = data[3 - i::4]
        return bytes(out)
    return data


def read_rom(path: Path):
    """(z64 bytes, None) for the right game file, else (None, why not)."""
    try:
        if path.stat().st_size != ROM_SIZE:
            return None, "That file is not a GoldenEye 007 cartridge dump (wrong size)."
        data = to_z64(path.read_bytes())
    except OSError as e:
        return None, f"Couldn't read the file: {e}"
    if hashlib.sha1(data).hexdigest() != ROM_SHA1:
        return None, "That is not the US (NTSC) version of GoldenEye 007, or the file is modified."
    return data, None


def find_rom(folder: Path):
    """A valid game file in `folder`, if there is one."""
    try:
        names = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".z64", ".v64", ".n64"))
    except OSError:
        return None
    for p in names:
        if read_rom(p)[0] is not None:
            return p
    return None


def wait_for(pid: int, seconds: float = 60.0) -> None:
    """Wait for a process (the launcher that started this update) to end."""
    if sys.platform != "win32" or pid <= 0:
        return
    import ctypes
    SYNCHRONIZE = 0x00100000
    k32 = ctypes.windll.kernel32
    handle = k32.OpenProcess(SYNCHRONIZE, False, pid)
    if handle:
        k32.WaitForSingleObject(handle, int(seconds * 1000))
        k32.CloseHandle(handle)


def running(target: Path) -> bool:
    """Whether the game or its launcher is running (they lock the files to replace)."""
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=15,
                             creationflags=CREATE_NO_WINDOW).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False
    return f'"{GAME.lower()}"' in out or f'"{LAUNCHER.lower()}"' in out


def shortcut(link: Path, target: Path):
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:GE_LINK); "
              "$s.TargetPath = $env:GE_TARGET; $s.WorkingDirectory = $env:GE_DIR; "
              "$s.Description = 'GoldenEye 007 launcher'; $s.Save()")
    env = dict(os.environ, GE_LINK=str(link), GE_TARGET=str(target), GE_DIR=str(target.parent))
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], env=env,
                   capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW)


def install(folder: Path, rom: Path | None, shortcuts: bool, progress=lambda text, part: None) -> str:
    """Unpack into `folder`; returns a short note for the end screen. Raises RuntimeError with a message."""
    payload = HERE / "payload.zip"
    if not payload.exists():
        raise RuntimeError("This installer is incomplete (payload.zip is missing).")
    if running(folder):
        raise RuntimeError("Close GoldenEye and its launcher first, then try again.")
    data_dir = folder / "data"
    have = data_dir / ROM_NAME
    rom_bytes = None
    if not (have.exists() and read_rom(have)[0] is not None):
        if rom is None:
            raise RuntimeError("Choose your GoldenEye 007 game file (.z64) first.")
        rom_bytes, why = read_rom(rom)
        if rom_bytes is None:
            raise RuntimeError(why)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(payload) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            for i, name in enumerate(names):
                if name.split("/")[0].lower() == "data":
                    continue                              # never the player's own files
                dest = folder / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(name) as src, open(dest, "wb") as out:
                    while True:
                        block = src.read(1 << 20)
                        if not block:
                            break
                        out.write(block)
                if i % 20 == 0:
                    progress("Copying files", i / max(len(names), 1))
        data_dir.mkdir(exist_ok=True)
        if rom_bytes is not None:
            progress("Copying your game file", 0.97)
            tmp = have.with_suffix(".part")
            tmp.write_bytes(rom_bytes)
            os.replace(tmp, have)
    except OSError as e:
        raise RuntimeError(f"Couldn't write to {folder}: {e}") from e
    if shortcuts:
        progress("Adding shortcuts", 0.99)
        target = folder / LAUNCHER
        start = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        for place in (start, Path.home() / "Desktop"):
            if place.is_dir():
                try:
                    shortcut(place / f"{APP}.lnk", target)
                except (OSError, subprocess.SubprocessError):
                    pass
    progress("Done", 1.0)
    return "Installed. The first start takes a few seconds longer while the game prepares its files."


# --------------------------------------------------------------------------- window

def window(args):
    import tkinter as tk
    from tkinter import filedialog, ttk

    INK, PANEL, GOLD, TEXT, DIM = "#09090b", "#141418", "#deb252", "#eeebe2", "#9e9b91"
    root = tk.Tk()
    root.title(f"{APP} setup")
    root.configure(bg=INK)
    root.resizable(False, False)
    try:
        root.iconbitmap(default=str(HERE / "setup.ico"))
    except tk.TclError:
        pass
    try:                                                  # dark title bar
        import ctypes
        root.update()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("Gold.Horizontal.TProgressbar", troughcolor=PANEL, background=GOLD, bordercolor=PANEL,
                    lightcolor=GOLD, darkcolor=GOLD)
    big, body, small = ("Bahnschrift SemiBold Condensed", 26), ("Bahnschrift SemiCondensed", 12), ("Bahnschrift SemiCondensed", 10)

    folder_var = tk.StringVar(value=str(args.dir or default_folder()))
    found = Path(args.rom) if args.rom else find_rom(SELF_DIR)
    rom_var = tk.StringVar(value=str(found) if found else "")
    short_var = tk.BooleanVar(value=not args.no_shortcuts)
    status = tk.StringVar(value="")

    tk.Label(root, text="GOLDENEYE 007", font=big, fg="white", bg=INK).grid(row=0, column=0, columnspan=3, sticky="w", padx=26, pady=(22, 0))
    tk.Label(root, text="PC PORT  ·  NETWORK PLAY EDITION  ·  SETUP", font=small, fg=GOLD, bg=INK).grid(row=1, column=0, columnspan=3, sticky="w", padx=28)
    tk.Frame(root, bg=GOLD, height=1, width=640).grid(row=2, column=0, columnspan=3, pady=(14, 18))

    def row(r, label, var, pick, hint):
        tk.Label(root, text=label, font=body, fg=GOLD, bg=INK).grid(row=r, column=0, sticky="w", padx=(28, 10))
        tk.Entry(root, textvariable=var, font=body, width=50, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat",
                 highlightthickness=1, highlightbackground="#5a4a22", highlightcolor=GOLD).grid(row=r, column=1, ipady=4)
        tk.Button(root, text="Browse", font=small, command=pick, bg=PANEL, fg=TEXT, activebackground="#2a2618",
                  activeforeground="white", relief="flat", padx=12).grid(row=r, column=2, padx=(10, 26))
        tk.Label(root, text=hint, font=small, fg=DIM, bg=INK).grid(row=r + 1, column=1, sticky="w", pady=(2, 12))

    def pick_folder():
        chosen = filedialog.askdirectory(title="Where to install", initialdir=str(Path(folder_var.get()).parent))
        if chosen:
            path = Path(chosen)
            folder_var.set(str(path if path.name.lower().startswith("goldeneye") else path / APP))

    def pick_rom():
        chosen = filedialog.askopenfilename(title="Your GoldenEye 007 game file",
                                            filetypes=[("N64 game files", "*.z64 *.v64 *.n64"), ("All files", "*.*")])
        if chosen:
            rom_var.set(chosen)

    row(3, "Install to", folder_var, pick_folder, "No administrator rights needed. Running setup again here keeps your settings and saves.")
    row(5, "Game file", rom_var, pick_rom, "Your own GoldenEye 007 (US) cartridge file, .z64. It is copied, never sent anywhere.")
    tk.Checkbutton(root, text="Start menu and desktop shortcuts", variable=short_var, font=body, fg=TEXT, bg=INK,
                   selectcolor=PANEL, activebackground=INK, activeforeground="white").grid(row=7, column=1, sticky="w")
    bar = ttk.Progressbar(root, style="Gold.Horizontal.TProgressbar", length=640, maximum=1.0)
    bar.grid(row=8, column=0, columnspan=3, pady=(18, 4))
    tk.Label(root, textvariable=status, font=small, fg=DIM, bg=INK, wraplength=620, justify="left").grid(row=9, column=0, columnspan=3, sticky="w", padx=28)
    go = tk.Button(root, text="INSTALL", font=("Bahnschrift SemiBold Condensed", 18), bg="#3a2f14", fg="white",
                   activebackground="#6b5520", activeforeground="white", relief="flat", padx=40, pady=4)
    go.grid(row=10, column=0, columnspan=3, pady=(14, 24))
    state = {"done": False}

    def progress(text, part):
        root.after(0, lambda: (status.set(text), bar.configure(value=part)))

    def finish(note, ok):
        status.set(note)
        go.configure(state="normal")
        if ok:
            state["done"] = True
            go.configure(text="OPEN GOLDENEYE")

    def work(folder, rom, shortcuts):
        try:
            note = install(folder, rom, shortcuts, progress)
            root.after(0, lambda: finish(note, True))
        except RuntimeError as e:
            message = str(e)
            root.after(0, lambda: finish(message, False))

    def pressed():
        folder = Path(folder_var.get().strip())
        if state["done"]:
            subprocess.Popen([str(folder / LAUNCHER)], cwd=str(folder))
            root.destroy()
            return
        rom = Path(rom_var.get().strip()) if rom_var.get().strip() else None
        go.configure(state="disabled")
        status.set("Starting")
        threading.Thread(target=work, args=(folder, rom, short_var.get()), daemon=True).start()

    go.configure(command=pressed)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description=f"{APP} portable installer")
    ap.add_argument("--dir", default=None, help="the folder to install into")
    ap.add_argument("--rom", default=None, help="your GoldenEye 007 (US) game file")
    ap.add_argument("--silent", action="store_true", help="install without a window; exit code 0 = installed")
    ap.add_argument("--no-shortcuts", action="store_true")
    ap.add_argument("--no-launch", action="store_true")
    ap.add_argument("--wait-pid", type=int, default=0, help="wait for this process (the launcher) to end first")
    args = ap.parse_args()
    wait_for(args.wait_pid)
    if not args.silent:
        window(args)
        return 0
    folder = Path(args.dir) if args.dir else default_folder()
    rom = Path(args.rom) if args.rom else find_rom(SELF_DIR)
    log = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        log = open(folder / "setup.log", "w", encoding="utf-8")
    except OSError:
        pass
    try:
        note = install(folder, rom, not args.no_shortcuts)
    except RuntimeError as e:
        if log:
            log.write(f"failed: {e}\n")
        return 1
    if log:
        log.write(note + "\n")
        log.close()
    if not args.no_launch:
        subprocess.Popen([str(folder / LAUNCHER)], cwd=str(folder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
