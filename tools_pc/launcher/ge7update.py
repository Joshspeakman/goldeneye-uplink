"""Updates: the newest GoldenEye Uplink release, downloaded and installed over this one.

The launcher asks GitHub for the repository's latest release (only when the player chooses Check for Updates;
nothing is sent otherwise) and compares its tag with release.txt, which packaging writes beside the game.
The download for this system is checked against its SHA-256 (GitHub's digest of the asset, or the .sha256 file
published beside it) before anything is run or unpacked.

* macOS and Linux: the archive is unpacked next to the game folder, and each thing in it replaces the one of
  the same name in the folder (the old one is kept until every move has worked, and put back if one fails).
  data/ (the player's game file, settings, saves, logs) and art/ are never touched. Then the launcher starts
  again from the new files.
* Windows: a running program can't be replaced, so the launcher starts the downloaded installer with
  --dir <this folder> --silent --wait-pid <the launcher's id> and quits; the installer waits for it to close,
  copies the new files over (it keeps data\\ too) and opens the launcher again.

GE007_UPDATE_FEED=<url> reads the release from another address (tests: a local server with a made-up release).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

REPO = "Joshspeakman/goldeneye-uplink"
FEED = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
RELEASE_FILE = "release.txt"
KEEP = {"data", "art"}                       # the player's own: never replaced
AGENT = "GoldenEye-Uplink-Launcher"
IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"
SUFFIX = "-Setup.exe" if IS_WIN else ("-macOS.tar.gz" if IS_MAC else "-linux-x86_64.tar.gz")


class UpdateError(Exception):
    pass


def installed(root: Path) -> str | None:
    """The release this folder was installed from (release.txt), or None (a build of one's own, or one made
    before release.txt existed)."""
    try:
        text = (root / RELEASE_FILE).read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return None
    return text[:64] or None


def tag_key(tag: str | None):
    """uplink-2026-12-09 or uplink-2026-12-09-2 -> a sortable key; anything else -> None."""
    m = re.fullmatch(r"uplink-(\d{4})-(\d{2})-(\d{2})(?:-(\d+))?", tag or "")
    return tuple(int(g) for g in m.groups(default="1")) if m else None


def newer(latest: str, have: str | None) -> bool:
    if have is None:
        return True
    a, b = tag_key(latest), tag_key(have)
    if a is None or b is None:
        return latest != have
    return a > b


def _get(url: str, timeout: float = 20.0):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def check(root: Path, feed: str | None = None) -> dict:
    """The latest release, as {tag, name, page, have, newer, asset: {name, url, size, sha256}}. Raises UpdateError."""
    feed = feed or os.environ.get("GE007_UPDATE_FEED") or FEED
    try:
        with _get(feed) as r:
            rel = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError) as err:
        raise UpdateError(f"Couldn't reach GitHub ({getattr(err, 'reason', err)}).") from err
    tag = str(rel.get("tag_name") or "")
    if not tag:
        raise UpdateError("GitHub didn't say which release is the latest.")
    assets = rel.get("assets") or []
    asset = next((a for a in assets if str(a.get("name", "")).endswith(SUFFIX)), None)
    have = installed(root)
    out = {"tag": tag, "name": rel.get("name") or tag, "page": rel.get("html_url") or PAGE, "have": have,
           "newer": newer(tag, have), "asset": None}
    if asset is None:
        return out                               # a release without a download for this system: say so, offer the page
    sha = str(asset.get("digest") or "")
    sha = sha[7:] if sha.startswith("sha256:") else ""
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        side = next((a for a in assets if a.get("name") == f"{asset['name']}.sha256"), None)
        if side is not None:
            try:
                with _get(side["browser_download_url"]) as r:
                    m = re.search(r"\b[0-9a-fA-F]{64}\b", r.read(4096).decode("ascii", "replace"))
                sha = m.group(0).lower() if m else ""
            except OSError:
                sha = ""
    out["asset"] = {"name": asset["name"], "url": asset["browser_download_url"], "size": int(asset.get("size") or 0),
                    "sha256": sha}
    return out


def download(asset: dict, dest: Path, progress=lambda done, total: None, cancelled=lambda: False) -> Path:
    """Download the asset to dest (a folder) and check its SHA-256. Raises UpdateError."""
    if not re.fullmatch(r"[0-9a-f]{64}", asset.get("sha256") or ""):
        raise UpdateError("The release has no checksum for this download, so it isn't installed.")
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / asset["name"]
    part = path.with_name(path.name + ".part")
    h = hashlib.sha256()
    try:
        with _get(asset["url"], timeout=60) as r, open(part, "wb") as out:
            total = int(r.headers.get("Content-Length") or asset.get("size") or 0)
            done = 0
            while True:
                if cancelled():
                    raise UpdateError("Cancelled.")
                block = r.read(1 << 16)
                if not block:
                    break
                out.write(block)
                h.update(block)
                done += len(block)
                progress(done, total)
    except OSError as err:
        part.unlink(missing_ok=True)
        raise UpdateError(f"The download stopped ({getattr(err, 'reason', err)}).") from err
    if h.hexdigest() != asset["sha256"]:
        part.unlink(missing_ok=True)
        raise UpdateError("The download doesn't match the release's checksum, so it isn't installed.")
    os.replace(part, path)
    return path


def _safe_extract(tarball: Path, into: Path) -> Path:
    """Unpack, refusing anything that would land outside `into` (absolute paths, .., links leading out).
    Returns the archive's one top folder."""
    into = into.resolve()
    with tarfile.open(tarball, "r:gz") as t:
        members = t.getmembers()
        tops = set()
        for m in members:
            name = m.name[2:] if m.name.startswith("./") else m.name
            target = (into / name).resolve()
            if os.path.isabs(m.name) or ".." in Path(m.name).parts or not str(target).startswith(str(into) + os.sep):
                raise UpdateError(f"The archive has an unsafe path ({m.name}).")
            if m.issym() or m.islnk():
                if os.path.isabs(m.linkname):
                    raise UpdateError(f"The archive has a link leading outside it ({m.name}).")
                link = (target.parent / m.linkname).resolve() if m.issym() else (into / m.linkname).resolve()
                if not str(link).startswith(str(into) + os.sep):
                    raise UpdateError(f"The archive has a link leading outside it ({m.name}).")
            if not (m.isfile() or m.isdir() or m.issym() or m.islnk()):
                raise UpdateError(f"The archive has an unexpected entry ({m.name}).")
            tops.add(Path(name).parts[0])
        if len(tops) != 1:
            raise UpdateError("The archive isn't one folder.")
        t.extractall(into, members=members)
    return into / tops.pop()


def install_archive(root: Path, tarball: Path, game_exe: str) -> None:
    """macOS and Linux: put the release's files in place of these, keeping data/ and art/. Raises UpdateError."""
    stage = root.parent / f".{root.name}.update"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    moved: list[tuple[Path, Path | None]] = []        # (in the folder now, the old one kept aside or None)
    old = stage / "old"
    try:
        new = _safe_extract(tarball, stage / "new")
        if not (new / game_exe).is_file() or not (new / "netplay-build.txt").is_file():
            raise UpdateError("The download isn't a GoldenEye Uplink folder for this system.")
        old.mkdir()
        for entry in sorted(new.iterdir()):
            if entry.name in KEEP:
                continue
            here = root / entry.name
            kept = None
            if here.exists() or here.is_symlink():
                kept = old / entry.name
                os.replace(here, kept)
            os.replace(entry, here)
            moved.append((here, kept))
    except (OSError, tarfile.TarError, UpdateError) as err:
        for here, kept in reversed(moved):           # put the old files back
            try:
                if here.is_dir() and not here.is_symlink():
                    shutil.rmtree(here)
                else:
                    here.unlink(missing_ok=True)
                if kept is not None:
                    os.replace(kept, here)
            except OSError:
                pass
        shutil.rmtree(stage, ignore_errors=True)
        raise err if isinstance(err, UpdateError) else UpdateError(f"Couldn't install the update ({err}).") from err
    shutil.rmtree(stage, ignore_errors=True)


def run_installer(setup: Path, root: Path) -> None:
    """Windows: start the downloaded installer over this folder; it waits for the launcher to close."""
    flags = 0x00000008 | 0x00000200       # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(setup), "--dir", str(root), "--silent", "--no-shortcuts", "--wait-pid", str(os.getpid())],
                     cwd=str(setup.parent), creationflags=flags, close_fds=True)


def relaunch(root: Path) -> None:
    """macOS and Linux: start the launcher again from the folder's (new) files."""
    if getattr(sys, "frozen", False):
        if IS_MAC:
            subprocess.Popen(["open", "-n", str(root / "GoldenEye Launcher.app")])
        else:
            subprocess.Popen([str(root / "GoldenEye Launcher")], cwd=str(root), start_new_session=True)
    else:                                   # run from source: the same script again
        subprocess.Popen([sys.executable] + sys.argv, cwd=os.getcwd(), start_new_session=True)
