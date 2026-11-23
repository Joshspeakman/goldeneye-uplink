"""The build identity a network-play room compares between players.

A room only lets in players whose game computes the same match. A hash of the game program can't say that
across platforms (a macOS program never hashes like a Windows one), so packaging writes `netplay-build.txt`
beside the program: the commit that last changed the game's own code (src/, port/, include/, CMakeLists.txt),
with "-dirty" when those files had uncommitted changes. Two builds of the same game code get the same
identity on every platform; launcher or test-script changes don't change it.

    python buildid.py <repo> <out folder>      writes <out folder>/netplay-build.txt and prints the identity

The launcher reads the file (`read_build_id`) and falls back to the program's hash when it's missing, so
copies installed before this change still meet each other.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

FILE = "netplay-build.txt"
GAME_CODE = ("src", "port", "include", "CMakeLists.txt")


def build_id(repo: Path) -> str:
    git = ["git", "-C", str(repo)]
    commit = subprocess.run(git + ["log", "-1", "--format=%H", "--", *GAME_CODE], capture_output=True, text=True, check=True).stdout.strip()
    if not commit:
        raise SystemExit("buildid: no commit touches the game code (is this the repository?)")
    dirty = subprocess.run(git + ["status", "--porcelain", "--untracked-files=no", "--", *GAME_CODE], capture_output=True, text=True, check=True).stdout.strip()
    return "game-" + commit[:12] + ("-dirty" if dirty else "")


def write_build_id(repo: Path, out: Path) -> str:
    ident = build_id(repo)
    (out / FILE).write_text(ident + "\n", encoding="ascii")
    return ident


def read_build_id(game_folder: Path) -> str | None:
    """The identity packaging wrote beside the program, or None (then the caller hashes the program)."""
    try:
        text = (game_folder / FILE).read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return None
    return text[:32] or None


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(write_build_id(Path(sys.argv[1]), Path(sys.argv[2])))
