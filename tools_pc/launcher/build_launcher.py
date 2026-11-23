"""Freeze the launcher into "GoldenEye Launcher.exe" (Windows).

Run with a Python that has PySide6, PyInstaller and Pillow:

    python tools_pc/launcher/build_launcher.py --out <folder>

The result is <folder>/GoldenEye Launcher.exe and <folder>/launcher-files/. Copy both next to
ge007.x86_64.exe. Nothing from the game is bundled. The icon is drawn here, unless --icon-image names the
key art (the launcher's art/hero.jpg): then the same square the window icon uses is put on the exe.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "GoldenEye Launcher"


def make_icon(path: Path, image: Path | None = None):
    from PIL import Image, ImageDraw
    size = 256
    if image is not None:
        art = Image.open(image).convert("RGB")
        w, h = art.size
        face = art.crop((round(0.365 * w), round(0.083 * h), round(0.656 * w), round(0.602 * h)))     # ART_FACE in ge007_launcher.py
        side = min(face.size)
        face = face.crop((0, 0, side, side)).resize((size, size), Image.LANCZOS)
        face.save(path, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
        return
    im = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    gold, ink = (222, 178, 82, 255), (9, 9, 11, 255)
    s = 4
    d.ellipse((12 * s, 12 * s, 244 * s, 244 * s), fill=ink, outline=gold, width=12 * s)
    d.ellipse((76 * s, 76 * s, 180 * s, 180 * s), outline=gold, width=10 * s)
    d.ellipse((112 * s, 112 * s, 144 * s, 144 * s), fill=gold)
    im = im.resize((size, size), Image.LANCZOS)
    im.save(path, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None, help="scratch folder for the build (default: <out>/../launcher-build)")
    ap.add_argument("--icon-image", default=None, help="the key art (art/hero.jpg) to cut the exe icon from")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    work = Path(args.work).resolve() if args.work else out.parent / "launcher-build"
    work.mkdir(parents=True, exist_ok=True)
    icon = work / "launcher.ico"
    make_icon(icon, Path(args.icon_image) if args.icon_image else None)
    dist = work / "dist"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
                    "--name", NAME, "--icon", str(icon), "--contents-directory", "launcher-files",
                    "--paths", str(HERE.parent / "netplay"), "--hidden-import", "ge7server",
                    "--exclude-module", "tkinter", "--exclude-module", "PySide6.QtQml", "--exclude-module", "PySide6.QtQuick",
                    "--distpath", str(dist), "--workpath", str(work / "build"), "--specpath", str(work),
                    str(HERE / "ge007_launcher.py")], check=True)
    built = dist / NAME
    # Qt parts a plain painted window never loads: the software OpenGL fallback, translations, TLS and spare platforms
    qt = built / "launcher-files" / "PySide6"
    for extra in ("opengl32sw.dll", "translations", "plugins/tls", "plugins/platforms/qdirect2d.dll",
                  "plugins/platforms/qminimal.dll", "plugins/platforms/qoffscreen.dll", "plugins/generic",
                  "plugins/networkinformation", "Qt6Pdf.dll", "Qt6Svg.dll", "plugins/imageformats/qpdf.dll",
                  "plugins/imageformats/qsvg.dll", "plugins/iconengines"):
        target = qt / extra
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    out.mkdir(parents=True, exist_ok=True)
    for item in (out / f"{NAME}.exe", out / "launcher-files"):
        if item.is_dir():
            shutil.rmtree(item)
        elif item.exists():
            item.unlink()
    shutil.copy2(built / f"{NAME}.exe", out / f"{NAME}.exe")
    shutil.copytree(built / "launcher-files", out / "launcher-files")
    size = sum(f.stat().st_size for f in (out / "launcher-files").rglob("*") if f.is_file()) / 1e6
    print(f"built {out / (NAME + '.exe')} (+ launcher-files, {size:.0f} MB)")


if __name__ == "__main__":
    main()
