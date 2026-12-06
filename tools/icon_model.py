#!/usr/bin/env python3
"""
The model of the bitmap icons of src/dd_sprite.c (counter, terminal, files, audio, system, clock, logo,
generic, info), from the rules there: the 32 x 32 bitmap in a box at least 32 x 32, else the 16 x 16 one,
centred in the box (offset (w - S) / 2, or -((S - w) / 2) when the box is smaller), cut to the box and the
image, and blended by surf_blit_masked: per channel (src * a + dst * (255 - a) + 127) // 255, a pixel of
alpha 0 left alone. The pixels are read from src/dd_icons.c itself, so the model and C use the same data.
Not a test by itself: test_doldoc's sprite model and test_window's dock model call draw().
"""
import os
import re

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ICONS_C = os.path.join(ROOT, "src", "dd_icons.c")

COUNTER, TORUS, TERMINAL, FILES, AUDIO, SYSTEM, CLOCK, LOGO, GENERIC, INFO = 1, 2, 7, 8, 9, 10, 11, 12, 13, 14
NAMES = {COUNTER: "counter", TORUS: "torus", TERMINAL: "terminal", FILES: "files", AUDIO: "audio", SYSTEM: "system",
         CLOCK: "clock", LOGO: "logo", GENERIC: "generic", INFO: "info"}
BIG, SMALL = 32, 16


def _load():
    """{(name, size): (rgb (S, S) int64, alpha (S, S) int64)} parsed from the arrays of src/dd_icons.c."""
    with open(ICONS_C) as f:
        text = f.read()
    arrays = {}
    for m in re.finditer(r"static const (?:U32|U8) (ic_\w+)\[(\d+)\] = \{(.*?)\};", text, re.S):
        vals = [int(v, 0) for v in m.group(3).replace(",", " ").split()]
        assert len(vals) == int(m.group(2)), m.group(1)
        arrays[m.group(1)] = np.array(vals, dtype=np.int64)
    out = {}
    for name in NAMES.values():
        for s in (BIG, SMALL):
            out[(name, s)] = (arrays[f"ic_{name}{s}_rgb"].reshape(s, s), arrays[f"ic_{name}{s}_a"].reshape(s, s))
    return out


BITS = _load()


def is_icon(sid, w=0, h=0):
    """Does dd_sprite draw a bitmap for this id (whatever the box)?"""
    return sid in NAMES


def draw(img, sid, x, y, w, h, fg=None):
    """The icon on img ((h, w, 3) uint8) in the box (x, y, w, h); fg is not used."""
    w, h = min(w, 4096), min(h, 4096)
    if w < 1 or h < 1:
        return
    H, W = img.shape[:2]
    bx0, by0, bx1, by1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    if bx1 <= bx0 or by1 <= by0:
        return
    S = BIG if w >= BIG and h >= BIG else SMALL
    rgb, alpha = BITS[(NAMES[sid], S)]
    ix = x + ((w - S) // 2 if w >= S else -((S - w) // 2))      # the bitmap's corner on img
    iy = y + ((h - S) // 2 if h >= S else -((S - h) // 2))
    cx0, cy0, cx1, cy1 = max(bx0, ix), max(by0, iy), min(bx1, ix + S), min(by1, iy + S)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    a = alpha[cy0 - iy:cy1 - iy, cx0 - ix:cx1 - ix][..., None]
    src = rgb[cy0 - iy:cy1 - iy, cx0 - ix:cx1 - ix]
    src = np.stack([(src >> 16) & 255, (src >> 8) & 255, src & 255], axis=-1)
    dst = img[cy0:cy1, cx0:cx1].astype(np.int64)
    out = (src * a + dst * (255 - a) + 127) // 255
    img[cy0:cy1, cx0:cx1] = np.where(a > 0, out, dst).astype(np.uint8)
