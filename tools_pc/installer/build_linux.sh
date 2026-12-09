#!/usr/bin/env bash
# Build the Linux download, GoldenEye-007-Netplay-linux-x86_64.tar.gz: one folder that is the whole install.
#
#     bash tools_pc/installer/build_linux.sh <launcher out folder> <out dir>
#
# Run on Linux after the game build and the launcher freeze. The recipe:
#   1. The game:      bash build-pc.sh ntsc-final        (writes build-pc/netplay-build.txt beside the program)
#   2. The first-run converter the game starts when its converted assets are missing:
#        python -m PyInstaller --onefile --name ge007-convert --distpath tools_pc/dist/prepare-assets \
#              tools_pc/dist/prepare-assets/prepare-assets.py
#   3. The launcher:  python tools_pc/launcher/build_launcher.py --out <launcher out folder>
#                     (PySide6, PyInstaller, Pillow) -> "GoldenEye Launcher" + launcher-files/
#   4. This script. It runs tools_pc/bundle-linux.sh (game program, bundled SDL2 with rpath $ORIGIN, licences,
#      prepare-assets; needs patchelf) and adds what network play needs, like build_mac.sh does on a Mac:
#      netplay-build.txt (the identity rooms compare), the launcher, and tools/netplay (a match server of your
#      own: the launcher's Files, Your Own Server opens SERVER.md).
# Nothing of the player's is packed: no data/, no game file, no artwork (the launcher fetches its own).
set -euo pipefail

launcher="$(cd "$1" && pwd)"; mkdir -p "$2"; out="$(cd "$2" && pwd)"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo"
[ -f build-pc/netplay-build.txt ] || { echo "error: build-pc/netplay-build.txt missing (build the game first)" >&2; exit 1; }
[ -x "$launcher/GoldenEye Launcher" ] && [ -d "$launcher/launcher-files" ] \
  || { echo "error: $launcher has no frozen launcher (tools_pc/launcher/build_launcher.py)" >&2; exit 1; }

name="GoldenEye 007 Netplay"
tarball="GoldenEye-007-Netplay-linux-x86_64.tar.gz"
bash tools_pc/bundle-linux.sh netplay > "$out/bundle.log" 2>&1 || { tail -20 "$out/bundle.log" >&2; exit 1; }
stage="$out/stage"; rm -rf "$stage"; mkdir -p "$stage"
dest="$stage/$name"
cp -a dist/goldeneye-pc-port-netplay-linux-x86_64 "$dest"
rm -rf dist/goldeneye-pc-port-netplay-linux-x86_64 dist/goldeneye-pc-port-netplay-linux-x86_64.tar.gz*
cp build-pc/netplay-build.txt "$dest/"
# which release this is: the launcher's Update compares it with the latest (UPLINK_RELEASE=uplink-YYYY-MM-DD)
if [ -n "${UPLINK_RELEASE:-}" ]; then printf '%s\n' "$UPLINK_RELEASE" > "$dest/release.txt"
else echo "note: UPLINK_RELEASE not set: the launcher will offer every release as an update" >&2; fi
cp -a "$launcher/GoldenEye Launcher" "$launcher/launcher-files" "$dest/"
chmod 755 "$dest/GoldenEye Launcher"
mkdir -p "$dest/tools/netplay"
cp tools_pc/netplay/{ge7server.py,Dockerfile,fly.toml,edgegap.json,SERVER.md} "$dest/tools/netplay/"
cat > "$dest/READ ME.txt" <<'EOF'
GoldenEye 007 PC port, network play build (Linux, x86-64)

Keep this folder somewhere of your own, for example ~/Games, and open "GoldenEye Launcher". Put your own
GoldenEye 007 (US) game file (.z64) in the data folder here; the game prepares the rest from it the first
time it starts.

Play alone, or host or join a network game: the launcher shows a room code to give to friends, or this
computer's address for a game on the same network. Linux, Windows and Mac players can share a room when all
use the same network play release.

SDL2 is in this folder; OpenGL and zlib come from your system. Your game file, settings and saves are in the
data folder. This folder is the whole install: move it or delete it as you like.
EOF

# Nothing of the player's, whatever folder it would sit in.
if find "$dest" -type f \( -iname '*.z64' -o -iname '*.n64' -o -iname '*.v64' -o -iname '*.eep' -o -iname '*.ini' \) | grep -q .; then
  echo "error: the folder holds a game file, save or settings - refusing to pack" >&2; exit 1
fi
[ ! -e "$dest/data" ] && [ ! -e "$dest/art" ] || { echo "error: the folder has a data/ or art/ folder - refusing to pack" >&2; exit 1; }

( cd "$stage" && tar -czf "$out/$tarball" "$name" )
( cd "$out" && sha256sum "$tarball" > "$tarball.sha256" )
rm -rf "$stage"
echo "built $out/$tarball: $(du -h "$out/$tarball" | cut -f1), game build $(cat build-pc/netplay-build.txt)"
cat "$out/$tarball.sha256"
