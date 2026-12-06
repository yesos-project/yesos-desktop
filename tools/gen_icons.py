#!/usr/bin/env python3
"""
Makes src/dd_icons.c from the SVG sources in art/icons/: each icon rendered by rsvg-convert at 32 x 32 and
16 x 16, kept as packed RGB (U32 0x00RRGGBB, straight, not premultiplied) and a U8 alpha mask, the data
dd_sprite blends with surf_blit_masked. A fully transparent pixel is stored as RGB 0.

Run it by hand after changing an SVG (`python3 tools/gen_icons.py`) and commit the result; the build only
compiles the generated file, so it needs neither rsvg-convert nor any Python imaging. The output depends
only on the SVGs and rsvg-convert: running it again gives the same file. `--check` writes nothing and
exits non-zero if the committed file differs from what the SVGs give.
"""
import os
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ART = os.path.join(ROOT, "art", "icons")
OUT = os.path.join(ROOT, "src", "dd_icons.c")

# (file name without .svg, the sprite id's name in doldoc.h), in the table's order.
ICONS = [("terminal", "DD_SP_TERMINAL"), ("files", "DD_SP_FILES"), ("audio", "DD_SP_AUDIO"),
         ("system", "DD_SP_SYSTEM"), ("clock", "DD_SP_CLOCK"), ("logo", "DD_SP_LOGO"),
         ("generic", "DD_SP_GENERIC"), ("counter", "DD_SP_COUNTER"), ("info", "DD_SP_INFO"), ("torus", "DD_SP_TORUS")]
SIZES = (32, 16)


def png_rgba(data):
    """The pixels of an 8-bit RGBA, non-interlaced PNG (what rsvg-convert writes) as rows of (r, g, b, a)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    pos, idat, w = 8, b"", 0
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", body)
            assert depth == 8 and ctype == 6 and inter == 0, "expected 8-bit RGBA, not interlaced"
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    raw, stride, prev, rows, at = zlib.decompress(idat), w * 4, bytearray(w * 4), [], 0
    for _ in range(h):
        f, line = raw[at], bytearray(raw[at + 1:at + 1 + stride])
        at += 1 + stride
        for i in range(stride):
            a = line[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[k:k + 4]) for k in range(0, stride, 4)])
        prev = line
    return rows


def render(name, size):
    """The icon at size x size: (rgb list, alpha list), row by row."""
    png = subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), "-f", "png",
                          os.path.join(ART, name + ".svg")], check=True, capture_output=True).stdout
    rows = png_rgba(png)
    assert len(rows) == size and all(len(r) == size for r in rows), f"{name}: not {size} x {size}"
    rgb, alpha = [], []
    for row in rows:
        for r, g, b, a in row:
            rgb.append((r << 16 | g << 8 | b) if a else 0)
            alpha.append(a)
    return rgb, alpha


def table(ctype, cname, values, per_line, fmt):
    lines = [f"static const {ctype} {cname}[{len(values)}] = {{"]
    for k in range(0, len(values), per_line):
        lines.append("    " + ", ".join(fmt % v for v in values[k:k + per_line]) + ",")
    lines.append("};")
    return "\n".join(lines)


def generate():
    out = ["// ============================================================================",
           "// YesOS Desktop - the app icons as bitmaps (see dd_icons.h).",
           "// GENERATED FILE, do not edit: made by `python3 tools/gen_icons.py` from the",
           "// SVG sources in art/icons/ (rsvg-convert at 32 x 32 and 16 x 16). Each icon",
           "// is packed RGB (0x00RRGGBB, straight) and an alpha mask, row by row.",
           "// ============================================================================",
           "",
           '#include "dd_icons.h"',
           ""]
    for name, _ in ICONS:
        for s in SIZES:
            rgb, alpha = render(name, s)
            out.append(table("U32", f"ic_{name}{s}_rgb", rgb, 8, "0x%06X"))
            out.append(table("U8", f"ic_{name}{s}_a", alpha, 16, "%3d"))
            out.append("")
    out.append("const DdIcon dd_icons[DD_ICON_COUNT] = {")
    for name, sid in ICONS:
        out.append(f"    {{ {sid}, ic_{name}32_rgb, ic_{name}32_a, ic_{name}16_rgb, ic_{name}16_a }},")
    out.append("};")
    return "\n".join(out) + "\n"


def main():
    text = generate()
    if "--check" in sys.argv[1:]:
        with open(OUT) as f:
            same = f.read() == text
        print("src/dd_icons.c is up to date" if same else "src/dd_icons.c differs from art/icons (run tools/gen_icons.py)")
        return 0 if same else 1
    with open(OUT, "w") as f:
        f.write(text)
    print(f"wrote {os.path.relpath(OUT, ROOT)}: {len(ICONS)} icons at {SIZES}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
