"""Freeze the launcher into "GoldenEye Launcher.exe" (Windows), "GoldenEye Launcher" (Linux) or the .app (macOS).

Run with a Python that has PySide6, PyInstaller and Pillow:

    python tools_pc/launcher/build_launcher.py --out <folder>

The result is <folder>/GoldenEye Launcher.exe (no extension on Linux) and <folder>/launcher-files/. Copy both
next to the game program. Nothing from the game is bundled. The icon is drawn here, unless --icon-image names the
key art (the launcher's art/hero.jpg): then the same square the window icon uses is put on the exe.
"""
from __future__ import annotations

import argparse
import os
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
    if sys.platform == "darwin":
        return build_mac(out, work, Path(args.icon_image) if args.icon_image else None)
    icon = work / "launcher.ico"
    make_icon(icon, Path(args.icon_image) if args.icon_image else None)
    dist = work / "dist"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
                    "--name", NAME, "--icon", str(icon), "--contents-directory", "launcher-files",
                    "--paths", str(HERE.parent / "netplay"), "--hidden-import", "ge7server", "--hidden-import", "edgegap",
                    "--add-data", f"{HERE / 'fonts'}{os.pathsep}fonts",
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
    program = NAME + (".exe" if os.name == "nt" else "")        # Linux: the same folder layout, no extension
    for item in (out / program, out / "launcher-files"):
        if item.is_dir():
            shutil.rmtree(item)
        elif item.exists():
            item.unlink()
    shutil.copy2(built / program, out / program)
    shutil.copytree(built / "launcher-files", out / "launcher-files", symlinks=True)
    size = sum(f.stat().st_size for f in (out / "launcher-files").rglob("*") if f.is_file()) / 1e6
    print(f"built {out / program} (+ launcher-files, {size:.0f} MB)")


def build_mac(out: Path, work: Path, image: Path | None):
    """macOS: <out>/GoldenEye Launcher.app, to sit in the game folder beside ge007.aarch64 (game_root() looks
    three folders up from the frozen program). Ad-hoc signed by PyInstaller; not notarized."""
    from PIL import Image
    ico = work / "launcher.ico"
    make_icon(ico, image)
    icns = work / "launcher.icns"
    Image.open(ico).save(icns, format="ICNS")
    dist = work / "dist"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
                    "--name", NAME, "--icon", str(icns), "--osx-bundle-identifier", "io.github.joshspeakman.ge007launcher",
                    "--paths", str(HERE.parent / "netplay"), "--hidden-import", "ge7server", "--hidden-import", "edgegap",
                    "--add-data", f"{HERE / 'fonts'}{os.pathsep}fonts",
                    "--exclude-module", "tkinter", "--exclude-module", "PySide6.QtQml", "--exclude-module", "PySide6.QtQuick",
                    "--distpath", str(dist), "--workpath", str(work / "build"), "--specpath", str(work),
                    str(HERE / "ge007_launcher.py")], check=True)
    app = dist / f"{NAME}.app"
    # Qt parts a plain painted window never loads (QML/Quick, PDF, the virtual keyboard, TLS), then the
    # bundle is signed again (ad hoc), since removing files breaks PyInstaller's signature.
    qt = app / "Contents" / "Frameworks" / "PySide6" / "Qt"
    for extra in ("lib/QtPdf.framework", "lib/QtQuick.framework", "lib/QtQml.framework", "lib/QtQmlModels.framework",
                  "lib/QtQmlMeta.framework", "lib/QtQmlWorkerScript.framework", "lib/QtVirtualKeyboard.framework",
                  "lib/QtVirtualKeyboardQml.framework", "plugins/tls", "plugins/platforminputcontexts",
                  "plugins/imageformats/libqpdf.dylib", "translations"):
        target = qt / extra
        real = target.resolve() if target.is_symlink() else None     # PyInstaller links some parts into Resources
        if target.is_symlink():
            target.unlink()
        for t in (target, real):
            if t is not None and t.is_dir() and not t.is_symlink():
                shutil.rmtree(t)
            elif t is not None and (t.is_file() or t.is_symlink()):
                t.unlink()
    for link in [p for p in app.rglob("*") if p.is_symlink() and not p.exists()]:
        link.unlink()                                                   # links to the parts removed above
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
    out.mkdir(parents=True, exist_ok=True)
    target = out / app.name
    if target.exists():
        shutil.rmtree(target)
    subprocess.run(["ditto", str(app), str(target)], check=True)          # keeps the bundle's links and signature
    size = subprocess.run(["du", "-sh", str(target)], capture_output=True, text=True).stdout.split()[0]
    print(f"built {target} ({size})")


if __name__ == "__main__":
    main()
