"""The game's own character photos (its multiplayer character select), for the room's seats.

Nothing from the game is kept in this repository or frozen into the launcher: the photos are decoded once
from the player's own game file (data/*.z64, the GoldenEye 007 US version every room plays) into
<game folder>/art/agents/photo-NN.png, as the key art is fetched into <game folder>/art.

Where they are in the game file (US): the global image table (ROM 0x29D160) holds `mpcharselimages` at
+0x102C, four sImageTableEntry records (u32 texture number + 8 bytes) per photo, in the order of
assets/oddtextures.h MPCHRSELIMAGES. Each photo is four 65x65 4-bit grey tiles, drawn by
frontRenderCharacterPortrait (src/game/front.c) as a 2x2 quad flipped vertically. The textures use Rare's
huffman/RLE codecs with a "blur" predictor (src/game/image.c texInflateHuffman, texInflateRle, texBlur;
tools_pc/texdecode.py ports the same functions for its own use).
"""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

US_ROM_SHA1 = "abe01e4aeb033b6c0836819f549c791b26cfde83"
TABLE = 0x29D160 + 0x102C           # mpcharselimages in the US game file
PHOTOS = 16                         # MPCHRSELIMAGES: Brosnan .. Mishkin
# texture number -> (offset, size) in the US game file (imagelist.u.csv), for the 64 tiles of the 16 photos
TEXTURES = {2602: (0xBC79DE, 1407), 2603: (0xBC7F5D, 1533), 2604: (0xBC855A, 1226), 2605: (0xBC8A24, 1547),
            2606: (0xBC902F, 1382), 2607: (0xBC9595, 1452), 2608: (0xBC9B41, 1157), 2609: (0xBC9FC6, 1764),
            2610: (0xBCA6AA, 1290), 2611: (0xBCABB4, 1384), 2612: (0xBCB11C, 1558), 2613: (0xBCB732, 1439),
            2614: (0xBCBCD1, 1428), 2615: (0xBCC265, 1214), 2616: (0xBCC723, 1356), 2617: (0xBCCC6F, 1299),
            2632: (0xBD20AB, 1208), 2633: (0xBD2563, 1315), 2634: (0xBD2A86, 1319), 2635: (0xBD2FAD, 1530),
            2636: (0xBD35A7, 1556), 2637: (0xBD3BBB, 1289), 2638: (0xBD40C4, 1432), 2639: (0xBD465C, 1467),
            2640: (0xBD4C17, 1255), 2641: (0xBD50FE, 1261), 2642: (0xBD55EB, 1043), 2643: (0xBD59FE, 1074),
            2644: (0xBD5E30, 1242), 2645: (0xBD630A, 1300), 2646: (0xBD681E, 1195), 2647: (0xBD6CC9, 1231),
            2648: (0xBD7198, 1362), 2649: (0xBD76EA, 1212), 2650: (0xBD7BA6, 1334), 2651: (0xBD80DC, 1551),
            2652: (0xBD86EB, 1347), 2653: (0xBD8C2E, 1358), 2654: (0xBD917C, 1213), 2655: (0xBD9639, 1219),
            2656: (0xBD9AFC, 1235), 2657: (0xBD9FCF, 1161), 2658: (0xBDA458, 1687), 2659: (0xBDAAEF, 1602),
            2660: (0xBDB131, 1383), 2661: (0xBDB698, 1308), 2662: (0xBDBBB4, 1341), 2663: (0xBDC0F1, 1389),
            2664: (0xBDC65E, 1374), 2665: (0xBDCBBC, 1115), 2666: (0xBDD017, 1445), 2667: (0xBDD5BC, 1451),
            2668: (0xBDDB67, 1364), 2669: (0xBDE0BB, 1302), 2670: (0xBDE5D1, 1407), 2671: (0xBDEB50, 1212),
            2682: (0xBE1998, 947), 2683: (0xBE1D4B, 948), 2684: (0xBE20FF, 705), 2685: (0xBE23C0, 708),
            2691: (0xBE4FEA, 1348), 2692: (0xBE552E, 1299), 2693: (0xBE5A41, 1282), 2694: (0xBE5F43, 1252)}
RANDOM = 14                         # the "?" photo the game shows for every character without one of its own
# the room's character number (ge7data.CHARACTERS, = mp_chr_setup order) -> photo (src/game/front.c)
PHOTO_OF_CHARACTER = [0, 9, 6, 8, 5, 4, 7, 15, 12, 11, 13, 10] + [RANDOM] * 21


def photo_for(char: int) -> int:
    return PHOTO_OF_CHARACTER[char] if 0 <= char < len(PHOTO_OF_CHARACTER) else RANDOM


class _Bits:
    """texReadBits: MSB first."""

    def __init__(self, data, pos):
        self.d, self.p, self.acc, self.n = data, pos, 0, 0

    def read(self, count):
        while self.n < count:
            self.acc = (self.d[self.p] | (self.acc << 8)) & 0xFFFFFFFFFFFF
            self.p += 1
            self.n += 8
        self.n -= count
        return (self.acc >> self.n) & ((1 << count) - 1)


def _huffman(bs, count, chansize):
    """texInflateHuffman (image.c), branch for branch."""
    freq = [0] * 2048
    nodes = [[-1, -1] for _ in range(2048)]
    for i in range(chansize):
        freq[i] = bs.read(8)

    def two_smallest():
        f1 = f2 = 9999
        i1 = i2 = -1
        for i in range(chansize):
            if freq[i] < f1:
                if f2 < f1:
                    f1, i1 = freq[i], i
                else:
                    f2, i2 = freq[i], i
            elif freq[i] < f2:
                f2, i2 = freq[i], i
        return f1, i1, f2, i2

    f1, i1, f2, i2 = two_smallest()
    root = 0
    while not (f1 == 9999 or f2 == 9999):
        s = freq[i1] + freq[i2] or 1
        freq[i1] = freq[i2] = 9999
        leaf1 = nodes[i1][0] < 0 and nodes[i1][1] < 0
        leaf2 = nodes[i2][0] < 0 and nodes[i2][1] < 0
        if leaf1:
            nodes[i1][0] = i1 + 10000
            root = i1
            freq[i1] = s
            nodes[i1][1] = (i2 + 10000) if leaf2 else i2
        elif leaf2:
            nodes[i2][0] = i2 + 10000
            root = i2
            freq[i2] = s
            nodes[i2][1] = (i1 + 10000) if leaf1 else i1
        else:
            root = 0
            while nodes[root][0] >= 0 or nodes[root][1] >= 0 or freq[root] < 9999:
                root += 1
            freq[root] = s
            nodes[root] = [i1, i2]
        f1, i1, f2, i2 = two_smallest()
    out = []
    for _ in range(count):
        v = root
        while v < 10000:
            v = nodes[v][bs.read(1)]
        out.append(v - 10000)
    return out


def _rle(bs, count):
    """texInflateRle (image.c)."""
    btsize, rlsize, blocksize = bs.read(3), bs.read(3), bs.read(4)
    cost = btsize + rlsize + blocksize + 1
    fudge = 0
    while cost > 0:
        cost -= blocksize + 1
        fudge += 1
    out = []
    guard = count * 4 + 64
    while len(out) < count and guard > 0:
        guard -= 1
        if bs.read(1) == 0:
            out.append(bs.read(blocksize))
        else:
            start = len(out) - bs.read(btsize) - 1
            for k in range(bs.read(rlsize) + fudge):
                out.append(out[start + k] if 0 <= start + k < len(out) else 0)
            out.append(bs.read(blocksize))
    return out[:count]


def _blur(px, w, h, method, cs):
    """texBlur (image.c): undo the predictor. C's integer division truncates toward zero."""
    def half(v):
        return int(v / 2)
    for y in range(h):
        row, up = y * w, (y - 1) * w
        for x in range(w):
            cur = px[row + x] + cs * 2
            left = px[row + x - 1] if x > 0 else 0
            above = px[up + x] if y > 0 else 0
            al = px[up + x - 1] if x > 0 and y > 0 else 0
            if method == 0:
                v = cur + left
            elif method == 1:
                v = cur + above
            elif method == 2:
                v = cur + al
            elif method == 3:
                v = cur + left + above - al
            elif method == 4:
                v = cur + half(above - al) + left
            elif method == 5:
                v = cur + half(left - al) + above
            else:
                v = cur + (left + above) // 2
            px[row + x] = v % cs
    return px


def _tile(rom: bytes, texnum: int):
    """The first (largest) image of a 4-bit grey texture: (width, height, values 0-15), top row first."""
    off, size = TEXTURES[texnum]
    bs = _Bits(rom[off:off + size], 1)           # byte 0 is the control byte (lods, zlib)
    fmt, w, h, method = bs.read(4), bs.read(8), bs.read(8), bs.read(4)
    if fmt != 8:
        raise ValueError(f"texture {texnum}: format {fmt}, not 4-bit grey")
    if method == 8:                               # HUFFMANBLUR
        m = bs.read(3)
        px = _blur(_huffman(bs, w * h, 16), w, h, m, 16)
    elif method == 9:                             # RLEBLUR
        m = bs.read(3)
        px = _blur(_rle(bs, w * h), w, h, m, 16)
    elif method == 2:
        px = _huffman(bs, w * h, 16)
    elif method == 4:
        px = _rle(bs, w * h)
    else:
        raise ValueError(f"texture {texnum}: method {method}")
    rows = [px[y * w:(y + 1) * w] for y in range(h)]
    return w, h, rows[::-1]                       # stored upside down: the game draws it flipped


def photo(rom: bytes, n: int):
    """Photo n as (width, height, bytes of 8-bit grey)."""
    tiles = [_tile(rom, struct.unpack_from(">I", rom, TABLE + 12 * (n * 4 + k))[0]) for k in range(4)]
    w0, h0 = tiles[0][0], tiles[0][1]
    W, H = (w0 - 1) * 2 + 1, (h0 - 1) * 2 + 1   # the tiles share their middle row and column
    out = bytearray(W * H)
    for k, (w, h, rows) in enumerate(tiles):
        ox, oy = (k % 2) * (w0 - 1), (k // 2) * (h0 - 1)
        for y in range(min(h, H - oy)):
            line = rows[y]
            base = (oy + y) * W + ox
            for x in range(min(w, W - ox)):
                out[base + x] = line[x] * 17
    return W, H, bytes(out)


def is_us_rom(path: Path) -> bool:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == US_ROM_SHA1


def extract(rom_path: Path, out_dir: Path) -> int:
    """Decode the photos into out_dir/photo-NN.png (8-bit grey); returns how many were written."""
    from PySide6.QtGui import QImage
    if not is_us_rom(rom_path):
        return 0
    rom = rom_path.read_bytes()
    out_dir.mkdir(parents=True, exist_ok=True)
    done = 0
    for n in range(PHOTOS):
        target = out_dir / f"photo-{n:02d}.png"
        if target.exists():
            done += 1
            continue
        w, h, grey = photo(rom, n)
        img = QImage(grey, w, h, w, QImage.Format.Format_Grayscale8).copy()
        tmp = target.with_suffix(".part.png")
        if img.save(str(tmp), "PNG"):
            tmp.replace(target)
            done += 1
    return done
