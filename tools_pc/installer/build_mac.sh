#!/usr/bin/env bash
# The macOS (Apple silicon) network-play download: GoldenEye-007-Netplay-macOS.tar.gz.
#
#     bash tools_pc/installer/build_mac.sh <cmake build dir> <GoldenEye Launcher.app> <out dir>
#
# Run on a Mac after the game build (which writes netplay-build.txt beside the program) and the launcher
# freeze (tools_pc/launcher/build_launcher.py). The release recipe (macOS 11+ for the game; the launcher's Qt
# needs macOS 13+):
#   1. SDL 2 from its source release, built for macOS 11 (Homebrew's sdl2-compat/SDL3 are built for the
#      Mac's own macOS and would set the download's minimum to it):
#        cmake -S SDL2-2.32.10 -B sdl2-build -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 \
#              -DCMAKE_OSX_ARCHITECTURES=arm64 -DSDL_SHARED=ON -DSDL_STATIC=OFF -DSDL_TEST=OFF -DCMAKE_INSTALL_PREFIX=<sdl2>
#        cmake --build sdl2-build -j && cmake --install sdl2-build
#   2. The game against it, GCC's C++ runtime linked in (Homebrew's libstdc++ dylib is built for the Mac's
#      own macOS too):
#        cmake -S . -B <build> -DROMID=ntsc-final -DSDL2_DIR=<sdl2>/lib/cmake/SDL2 -DCMAKE_PREFIX_PATH=<sdl2> \
#              -DCMAKE_EXE_LINKER_FLAGS=-static-libstdc++ && cmake --build <build> -j
#   3. The converter the game runs on first launch (as ci.yml does):
#        python -m PyInstaller --onefile --name ge007-convert --distpath tools_pc/dist/prepare-assets \
#              tools_pc/dist/prepare-assets/prepare-assets.py
#   4. The launcher: python tools_pc/launcher/build_launcher.py --out <launcher out>   (PySide6, PyInstaller, Pillow)
#   5. This script. The folder it packs is the whole install, like the Windows
# one: the game program and its libraries (scripts/package-macos.sh), netplay-build.txt, the first-run
# asset converter, the licenses, and "GoldenEye Launcher.app" beside the program. Nothing personal and
# no game data: the player's own .z64 is copied in by the launcher on first Play (it checks the US
# version), and the converter makes the rest from it.
set -euo pipefail
[ "$(uname -s)" = "Darwin" ] || { echo "error: run this on a Mac" >&2; exit 1; }
[ $# -eq 3 ] || { echo "usage: $0 <build dir> <GoldenEye Launcher.app> <out dir>" >&2; exit 1; }
repo="$(cd "$(dirname "$0")/../.." && pwd)"
build="$(cd "$1" && pwd)"; launcher="$2"; out="$3"
[ -f "$build/netplay-build.txt" ] || { echo "error: $build/netplay-build.txt missing (build the game first)" >&2; exit 1; }
[ -d "$launcher" ] || { echo "error: $launcher not found (tools_pc/launcher/build_launcher.py)" >&2; exit 1; }
mkdir -p "$out"; out="$(cd "$out" && pwd)"

# The real path: mktemp's /var/... is a link to /private/var, and macOS cpio (package-macos.sh) won't extract
# through a linked folder.
stage="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$stage"' EXIT
bash "$repo/scripts/package-macos.sh" "$build" "$stage" netplay > "$stage/package.log" 2>&1 \
  || { cat "$stage/package.log" >&2; exit 1; }
dest="$stage/GoldenEye 007 Netplay"
mv "$stage/goldeneye-pc-port-netplay-macos-arm64" "$dest"
cp "$build/netplay-build.txt" "$dest/"
# which release this is: the launcher's Update compares it with the latest (UPLINK_RELEASE=uplink-YYYY-MM-DD)
if [ -n "${UPLINK_RELEASE:-}" ]; then printf '%s\n' "$UPLINK_RELEASE" > "$dest/release.txt"
else echo "note: UPLINK_RELEASE not set: the launcher will offer every release as an update" >&2; fi
ditto "$launcher" "$dest/GoldenEye Launcher.app"
# a match server of your own (the launcher's Files, Your Own Server opens SERVER.md)
mkdir -p "$dest/tools/netplay"
cp "$repo/tools_pc/netplay/"{ge7server.py,Dockerfile,fly.toml,edgegap.json,SERVER.md} "$dest/tools/netplay/"
cat > "$dest/READ ME.txt" <<'EOF'
GoldenEye 007 PC port, network play build (macOS, Apple silicon)

Keep this folder somewhere of your own, for example ~/Games, and open "GoldenEye Launcher". The first
time, press Play and choose your own GoldenEye 007 (US) game file (.z64): the launcher checks it and
copies it into the data folder here, and the game prepares the rest from it.

Play alone, or host or join a network game: the launcher shows a room code to give to friends, or this
Mac's address for a game on the same network. A Mac and a Windows PC can play together when both use the
same network play release.

Not notarized: the first time, right-click "GoldenEye Launcher" and choose Open, or run
    xattr -dr com.apple.quarantine "<this folder>"
Your game file, settings and saves are in the data folder. This folder is the whole install.
EOF

# Nothing of the player's, whatever folder it would sit in.
if find "$dest" -type f \( -iname '*.z64' -o -iname '*.n64' -o -iname '*.v64' -o -iname '*.eep' -o -iname '*.ini' \) | grep -q .; then
  echo "error: the folder holds a game file, save or settings - refusing to pack" >&2; exit 1
fi
[ ! -e "$dest/data" ] || { echo "error: the folder has a data/ folder - refusing to pack" >&2; exit 1; }

tarball="$out/GoldenEye-007-Netplay-macOS.tar.gz"
COPYFILE_DISABLE=1 tar --uid 0 --gid 0 --uname "" --gname "" -C "$stage" -czf "$tarball" "GoldenEye 007 Netplay"
( cd "$out" && shasum -a 256 "$(basename "$tarball")" > "$(basename "$tarball").sha256" )
echo "built $tarball ($(du -h "$tarball" | cut -f1)), build $(cat "$build/netplay-build.txt")"
