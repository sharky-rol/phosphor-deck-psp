#!/usr/bin/env python3
"""Regenerate the packed UI font tables from the bundled Spleen BDFs."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'src' / 'font_data.h'
ASCII_FIRST, ASCII_LAST = 32, 126
ASCII_COUNT = ASCII_LAST - ASCII_FIRST + 1


def read_bdf(name, width, height, y_offset, rows, out_width):
    path = ROOT / 'vendor' / 'spleen' / name
    data = path.read_text(encoding='ascii')
    expected = f'BBX {width} {height} 0 {y_offset}'
    glyphs = {}
    for block in data.split('STARTCHAR ')[1:]:
        code = int(re.search(r'^ENCODING (\d+)$', block, re.M)[1])
        if not ASCII_FIRST <= code <= ASCII_LAST:
            continue
        assert expected in block.splitlines(), (name, code)
        bitmap = block.split('BITMAP\n', 1)[1].split('ENDCHAR', 1)[0].split()
        assert len(bitmap) == height and code not in glyphs
        glyphs[code] = [[(int(bitmap[y], 16) >> (7 - x)) & 1
                         if x < width else 0 for x in range(out_width)] for y in rows]
    assert len(glyphs) == ASCII_COUNT
    return {'w': out_width, 'h': len(rows),
            'cells': [glyphs[k] for k in range(ASCII_FIRST, ASCII_LAST + 1)]}


TRANSPORT = {
    "play": [
        "............",
        "...##.......",
        "...###......",
        "...####.....",
        "...#####....",
        "...######...",
        "...######...",
        "...#####....",
        "...####.....",
        "...###......",
        "...##.......",
        "............",
    ],
    "pause": [
        "............",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "...###.###..",
        "............",
    ],
    "stop": [
        "............",
        "............",
        "..########..",
        "..########..",
        "..########..",
        "..########..",
        "..########..",
        "..########..",
        "..########..",
        "..########..",
        "............",
        "............",
    ],
    "prev": [
        "............",
        "............",
        "..##.....##.",
        "..##....###.",
        "..##...####.",
        "..##.######.",
        "..##.######.",
        "..##...####.",
        "..##....###.",
        "..##.....##.",
        "............",
        "............",
    ],
    "next": [
        "............",
        "............",
        "....##...##.",
        "....###..##.",
        "....####.##.",
        "....#######.",
        "....#######.",
        "....####.##.",
        "....###..##.",
        "....##...##.",
        "............",
        "............",
    ],
    "eq": [
        "............",
        ".........##.",
        ".........##.",
        ".........##.",
        ".....##..##.",
        ".....##..##.",
        ".....##..##.",
        ".##..##..##.",
        ".##..##..##.",
        ".##..##..##.",
        ".##..##..##.",
        "............",
    ],
    "pl": [
        "............",
        "............",
        ".#.########.",
        "............",
        ".#.########.",
        "............",
        ".#.########.",
        "............",
        ".#.########.",
        "............",
        "............",
        "............",
    ],
    "mn": [
        "............",
        "............",
        "..########..",
        "..#......#..",
        "..########..",
        "..#......#..",
        "..#......#..",
        "..#......#..",
        "..#......#..",
        "..########..",
        "............",
        "............",
    ],
}

TRANSPORT_ORDER = ["play", "pause", "stop", "prev", "next", "eq", "pl", "mn"]


def check_transport():
    for name, art in TRANSPORT.items():
        if len(art) != 12 or any(len(r) != 12 for r in art):
            sys.exit(f"transport glyph '{name}': must be 12 rows of 12 chars")
        if any(c not in ".#" for row in art for c in row):
            sys.exit(f"transport glyph '{name}': only '.' and '#' allowed")


def pack_row(cell_row, cell_w):
    """Bit-pack one 0/1 row: bit7 = leftmost pixel (stride = (w+7)//8 bytes)."""
    stride = (cell_w + 7) // 8
    out = []
    for by in range(stride):
        b = 0
        for k in range(8):
            cx = by * 8 + k
            if cx < cell_w and cell_row[cx]:
                b |= 0x80 >> k
        out.append(b)
    return out


def transport_rows(art):
    out = []
    for row in art:
        b0 = b1 = 0
        for x, c in enumerate(row):
            if c == "#":
                if x < 8:
                    b0 |= 0x80 >> x
                else:
                    b1 |= 0x80 >> (x - 8)
        out.append((b0, b1))
    return out


def c_char_comment(code):
    ch = chr(code)
    if ch == "\\":
        return "backslash"
    if 32 < code < 127:
        return f"'{ch}'"
    return repr(ch)


def emit(selections):
    lines = []
    lines.append("/* GENERATED by tools/gen_fonts.py - do not edit.")
    lines.append(" * ASCII text cells adapted from Spleen (BSD-2-Clause).")
    lines.append(" * Copyright (c) 2018-2026, Frederic Cambus; see vendor/spleen/LICENSE.")
    lines.append(" * Cell tables are bit-packed: stride = (w+7)/8 bytes per row, bit7 = leftmost.")
    lines.append(" * Transport glyphs are hand-drawn 12x12 pixel art (2 bytes per row).")
    lines.append(" */")
    lines.append("#ifndef FONT_DATA_H")
    lines.append("#define FONT_DATA_H")
    lines.append("")
    lines.append("#define FONT_ASCII_FIRST %d" % ASCII_FIRST)
    lines.append("#define FONT_ASCII_LAST  %d" % ASCII_LAST)
    lines.append("#define FONT_ASCII_COUNT %d" % ASCII_COUNT)
    lines.append("")
    lines.append("#define FACE_6X8_W  6")
    lines.append("#define FACE_6X8_H  8")
    lines.append("#define FACE_8X12_W 8")
    lines.append("#define FACE_8X12_H 12")
    lines.append("")
    for fn, sel in selections.items():
        cells = sel["cells"]
        w, h = sel["w"], sel["h"]
        stride = (w + 7) // 8
        arr = "font_" + fn.replace("x", "x")  # font_6x8 / font_8x12
        lines.append(f"static const unsigned char {arr}[{ASCII_COUNT}][{h * stride}] = {{")
        for i, cell in enumerate(cells):
            code = ASCII_FIRST + i
            packed = []
            for row in cell:
                packed.extend(pack_row(row, w))
            body = ",".join("0x%02X" % b for b in packed)
            lines.append(f"    {{{body}}}, /* {c_char_comment(code)} */")
        lines.append("};")
        lines.append("")
    for name in TRANSPORT_ORDER:
        rows = transport_rows(TRANSPORT[name])
        lines.append(f"static const unsigned char glyph_{name}[12][2] = {{")
        for b0, b1 in rows:
            lines.append(f"    {{0x{b0:02X},0x{b1:02X}}},")
        lines.append("};")
        lines.append("")
    lines.append("#endif")
    text = "\n".join(lines) + "\n"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(text.encode("ascii"))
    return text


if __name__ == '__main__':
    check_transport()
    emit({'6x8': read_bdf('spleen-5x8.bdf', 5, 8, -1, tuple(range(8)), 6),
          '8x12': read_bdf('spleen-8x16.bdf', 8, 16, -4,
                          (1, 2, 3, 5, 6, 8, 9, 10, 11, 12, 14, 15), 8)})
