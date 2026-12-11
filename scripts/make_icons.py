"""Draws the app icon (a calendar on the app's green) as PNG files for phones' home screens,
plus a matching SVG. Plain Python, no image libraries. Run: uv run python scripts/make_icons.py"""

import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "icons"
GREEN, WHITE, SOFT, AMBER = (47, 111, 94), (255, 255, 255), (227, 239, 233), (232, 160, 54)
SS = 4  # supersampling for smooth edges

# Shapes on a 100x100 canvas, drawn in order: (x0, y0, x1, y1, corner radius, color)
SHAPES = [(20, 24, 80, 80, 8, WHITE), (20, 24, 80, 38, 0, SOFT)]  # card, then its top band
GRID = [(27 + c * 16, 43 + r * 12) for r in range(3) for c in range(3)]
SHAPES += [(x, y, x + 12, y + 8, 2, AMBER if (x, y) == GRID[4] else GREEN) for x, y in GRID]
RINGS = [(34, 18, 38, 30, 2, GREEN), (62, 18, 66, 30, 2, GREEN)]


def inside(px, py, x0, y0, x1, y1, r):
    if not (x0 <= px < x1 and y0 <= py < y1):
        return False
    cx = min(max(px, x0 + r), x1 - r)
    cy = min(max(py, y0 + r), y1 - r)
    return (px - cx) ** 2 + (py - cy) ** 2 <= r * r


def top_band(px, py):
    # The soft band only shows inside the card's rounded top.
    return inside(px, py, 20, 24, 80, 80, 8) and py < 38


def color_at(px, py):
    c = GREEN
    for x0, y0, x1, y1, r, col in SHAPES[:1] + SHAPES[2:] + RINGS:
        if inside(px, py, x0, y0, x1, y1, r):
            c = col
        if col == WHITE and top_band(px, py):
            c = SOFT
    return c


def render(size):
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            acc = [0, 0, 0]
            for sy in range(SS):
                for sx in range(SS):
                    c = color_at((x + (sx + 0.5) / SS) * 100 / size, (y + (sy + 0.5) / SS) * 100 / size)
                    acc = [a + b for a, b in zip(acc, c)]
            row += bytes(v // (SS * SS) for v in acc)
        rows.append(bytes(row))
    return png(size, b"".join(rows))


def png(size, raw):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def svg():
    def hexc(c):
        return "#%02x%02x%02x" % c

    parts = [f'<rect width="100" height="100" rx="22" fill="{hexc(GREEN)}"/>',
             f'<rect x="20" y="24" width="60" height="56" rx="8" fill="{hexc(WHITE)}"/>',
             f'<path d="M20 32a8 8 0 0 1 8-8h44a8 8 0 0 1 8 8v6H20z" fill="{hexc(SOFT)}"/>']
    for x0, y0, x1, y1, r, col in SHAPES[2:] + RINGS:
        parts.append(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="{r}" fill="{hexc(col)}"/>')
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">' + "".join(parts) + "</svg>\n"


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size in [("icon-180.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)]:
        (OUT / name).write_bytes(render(size))
        print("wrote", OUT / name)
    (OUT / "icon.svg").write_text(svg())
    print("wrote", OUT / "icon.svg")
