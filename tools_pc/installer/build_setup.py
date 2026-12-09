"""Build the portable installer, GoldenEye-007-Netplay-Setup.exe (Windows).

Run with a Python that has PyInstaller and Pillow:

    python tools_pc/installer/build_setup.py --from <installed game folder> --out <folder> [--work <scratch>]

<installed game folder> is a working install: the game exe and its DLLs, GoldenEye Launcher.exe with
launcher-files\\, prepare-assets\\ and licenses\\. Its program files are packed as they are, so every machine
set up from one installer runs the same build (the room refuses a different one). Nothing personal is packed:
no data\\ (game file, settings, saves, logs), no art\\ (the launcher fetches its artwork itself). The match
server's four files are added from this repo as tools\\netplay\\ (the launcher's Files, Your Own Server).
"""
from __future__ import annotations

import argparse
import os
import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "GoldenEye-007-Netplay-Setup"
FILES = ("ge007.x86_64.exe", "SDL2.dll", "zlib1.dll", "libgcc_s_seh-1.dll", "libstdc++-6.dll", "libwinpthread-1.dll",
         "GoldenEye Launcher.exe", "netplay-build.txt")   # the build identity rooms compare (tools_pc/netplay/buildid.py)
FOLDERS = ("launcher-files", "prepare-assets", "licenses")
SERVER = ("ge7server.py", "Dockerfile", "fly.toml", "edgegap.json", "SERVER.md")      # packed from this repo as tools/netplay/
NEVER = (".z64", ".v64", ".n64", ".eep", ".ini", ".log", ".json")     # nothing of the player's, whatever folder it sits in


def make_icon(path: Path):
    from PIL import Image, ImageDraw
    s = 4
    im = Image.new("RGBA", (256 * s, 256 * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    gold, ink = (222, 178, 82, 255), (9, 9, 11, 255)
    d.ellipse((12 * s, 12 * s, 244 * s, 244 * s), fill=ink, outline=gold, width=12 * s)
    d.ellipse((76 * s, 76 * s, 180 * s, 180 * s), outline=gold, width=10 * s)
    d.ellipse((112 * s, 112 * s, 144 * s, 144 * s), fill=gold)
    im.resize((256, 256), Image.LANCZOS).save(path, sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="source", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None)
    ap.add_argument("--release", default=os.environ.get("UPLINK_RELEASE", ""),
                    help="the release tag (uplink-YYYY-MM-DD), written as release.txt: the launcher's Update compares it")
    args = ap.parse_args()
    source, out = Path(args.source).resolve(), Path(args.out).resolve()
    work = Path(args.work).resolve() if args.work else out / "setup-build"
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    payload = work / "payload.zip"
    count = 0
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in FILES:
            z.write(source / name, name)
            count += 1
        for folder in FOLDERS:
            for f in sorted((source / folder).rglob("*")):
                if f.is_file() and f.suffix.lower() not in NEVER[:4]:
                    z.write(f, f.relative_to(source).as_posix())
                    count += 1
        if args.release:                     # which release this is (the launcher's Update, ge7update.py)
            z.writestr("release.txt", args.release.strip() + "\n")
            count += 1
        else:
            print("note: no --release given: the launcher will offer every release as an update")
        for name in SERVER:                  # a match server of your own: the launcher's Files, Your Own Server
            z.write(HERE.parent / "netplay" / name, f"tools/netplay/{name}")
            count += 1
        z.writestr("READ ME.txt",
                   "GoldenEye 007 PC port, network play build\n\n"
                   "Open \"GoldenEye Launcher\" to play, change settings, or host or join a network game.\n"
                   "Your game file, settings and saves are in the data folder. This folder is the whole\n"
                   "install: move it or delete it as you like.\n")
    with zipfile.ZipFile(payload) as z:
        bad = [n for n in z.namelist() if n.lower().startswith(("data/", "art/")) or n.lower().endswith(NEVER[:4])]
    if bad:
        raise SystemExit(f"refusing to pack personal files: {bad[:5]}")
    icon = work / "setup.ico"
    make_icon(icon)
    sep = ";"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onefile",
                    "--name", NAME, "--icon", str(icon),
                    "--add-data", f"{payload}{sep}.", "--add-data", f"{icon}{sep}.",
                    "--distpath", str(work / "dist"), "--workpath", str(work / "build"), "--specpath", str(work),
                    str(HERE / "ge007_setup.py")], check=True)
    built = work / "dist" / f"{NAME}.exe"
    shutil.copy2(built, out / built.name)
    game = hashlib.sha256((source / "ge007.x86_64.exe").read_bytes()).hexdigest()[:16]
    print(f"built {out / built.name}: {built.stat().st_size / 1e6:.0f} MB, {count} files, game build {game}")


if __name__ == "__main__":
    main()
