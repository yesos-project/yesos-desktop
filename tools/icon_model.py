#!/usr/bin/env python3
"""
The model of the 32 x 32 icons of src/dd_sprite.c (terminal, files, audio in a box of 32 x 32 or more;
system, clock, logo, generic always), written from the rules there with the surface primitives' models
of test_surface_host.py: the picture is drawn in a 32 x 32 grid centred in the box (offset (w - 32) / 2,
or -((32 - w) / 2) when the box is smaller), on a view cut to the box and the image. Not a test by itself:
test_doldoc's sprite model and test_window's dock model call draw().
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_surface_host as tsh  # noqa: E402

DEEP, CARD, RAISED, BORDER, TEXT, MUTED, ACCENT = 0x080D1A, 0x0F172A, 0x1E293B, 0x334155, 0xE2E8F0, 0x64748B, 0x38BDF8
RUBY, AMBER, EMERALD = 0xEF4444, 0xF59E0B, 0x10B981
ICON = 32
TERMINAL, FILES, AUDIO, SYSTEM, CLOCK, LOGO, GENERIC = 7, 8, 9, 10, 11, 12, 13


def is_icon(sid, w, h):
    """Does dd_sprite draw the 32 x 32 picture for this id and box?"""
    return sid >= SYSTEM or (sid in (TERMINAL, FILES, AUDIO) and w >= ICON and h >= ICON)


class IPen:
    """A packed view (box cut to the image) and the grid's corner in it (ox, oy)."""

    def __init__(self, surf, ox, oy, fg):
        self.s, self.ox, self.oy, self.fg = surf, ox, oy, fg
        self.sh, self.sw = surf.shape

    def fill(self, x, y, w, h, c):
        b = tsh.clipbox(self.sw, self.sh, x + self.ox, y + self.oy, x + self.ox + w, y + self.oy + h)
        if b:
            self.s[b[1]:b[3], b[0]:b[2]] = c

    def line(self, x0, y0, x1, y1, c):
        """surf_line: one pixel per step of the longer side, the shorter rounded half up."""
        x0, y0, x1, y1 = x0 + self.ox, y0 + self.oy, x1 + self.ox, y1 + self.oy
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx, sy = (1 if x1 >= x0 else -1), (1 if y1 >= y0 else -1)
        pts = ([(x0 + sx * k, y0 + sy * ((2 * dy * k + dx) // (2 * dx) if dx else 0)) for k in range(dx + 1)] if dx >= dy
               else [(x0 + sx * ((2 * dx * k + dy) // (2 * dy)), y0 + sy * k) for k in range(dy + 1)])
        for px, py in pts:
            if 0 <= px < self.sw and 0 <= py < self.sh:
                self.s[py, px] = c

    def grad(self, x, y, w, h, top, bottom):
        tsh.m_gradient(self.sw, self.sh, self.s, x + self.ox, y + self.oy, w, h, top, bottom)

    def disc(self, cx, cy, r, c):
        tsh.m_circle(self.sw, self.sh, self.s, cx + self.ox, cy + self.oy, r, c)

    def shade(self, x, y, w, h, c, a):
        tsh.m_tint(self.sw, self.sh, self.s, x + self.ox, y + self.oy, w, h, c, a)

    def sub(self, x, y, w, h):
        """The view of (x, y, w, h) cut to this one, and where (x, y) lies in it."""
        X, Y = x + self.ox, y + self.oy
        b = tsh.clipbox(self.sw, self.sh, X, Y, X + w, Y + h)
        if not b:
            return None, 0, 0
        return self.s[b[1]:b[3], b[0]:b[2]], min(X, 0), min(Y, 0)


def terminal(p):
    p.fill(1, 3, 30, 24, BORDER)
    p.grad(2, 4, 28, 22, DEEP, CARD)
    for d in range(2):
        p.line(6 + d, 9, 10 + d, 13, ACCENT)
        p.line(10 + d, 13, 6 + d, 17, ACCENT)
    p.fill(14, 16, 8, 2, ACCENT)
    p.fill(12, 27, 8, 2, BORDER)
    p.fill(9, 29, 14, 1, BORDER)


def files(p):
    p.fill(3, 6, 11, 4, AMBER)
    p.fill(3, 9, 26, 18, AMBER)
    p.shade(3, 6, 26, 21, DEEP, 90)
    p.fill(3, 12, 26, 15, AMBER)
    p.shade(3, 12, 26, 1, 0xFFFFFF, 70)


def audio(p):
    p.fill(4, 12, 6, 8, p.fg)
    for c in range(8):
        top, bot = 12 - c * 6 // 7, 20 + c * 6 // 7
        p.fill(10 + c, top, 1, bot - top, p.fg)
    v, sx, sy = p.sub(20, 2, 12, 28)
    if v is not None:
        for r in (7, 11):
            tsh.m_ring(v.shape[1], v.shape[0], v, 14 - 20 + sx, 16 - 2 + sy, r, ACCENT, 255)


def system(p):
    p.fill(8, 8, 16, 16, BORDER)
    p.fill(9, 9, 14, 14, RAISED)
    for i in range(4):
        q = 10 + 4 * i
        p.fill(q, 4, 2, 4, p.fg)
        p.fill(q, 24, 2, 4, p.fg)
        p.fill(4, q, 4, 2, p.fg)
        p.fill(24, q, 4, 2, p.fg)
    p.disc(16, 16, 4, ACCENT)


def clock(p):
    p.disc(16, 16, 14, BORDER)
    p.disc(16, 16, 12, CARD)
    p.fill(15, 5, 2, 3, p.fg)
    p.fill(15, 24, 2, 3, p.fg)
    p.fill(5, 15, 3, 2, p.fg)
    p.fill(24, 15, 3, 2, p.fg)
    p.line(16, 16, 16, 7, p.fg)
    p.line(16, 16, 22, 12, p.fg)
    p.disc(16, 16, 2, ACCENT)


def logo(p):
    p.disc(16, 16, 14, ACCENT)
    for d in (-1, 0, 1):
        p.line(10 + d, 8, 16 + d, 16, DEEP)
        p.line(22 + d, 8, 16 + d, 16, DEEP)
    p.fill(15, 16, 3, 9, DEEP)


def generic(p):
    p.fill(3, 5, 26, 22, BORDER)
    p.fill(4, 6, 24, 20, CARD)
    p.grad(4, 6, 24, 5, RAISED, CARD)
    p.fill(22, 8, 2, 2, AMBER)
    p.fill(25, 8, 2, 2, RUBY)
    p.fill(7, 14, 14, 1, MUTED)
    p.fill(7, 18, 18, 1, MUTED)
    p.fill(7, 22, 10, 1, MUTED)


DRAW = {TERMINAL: terminal, FILES: files, AUDIO: audio, SYSTEM: system, CLOCK: clock, LOGO: logo, GENERIC: generic}


def draw(img, sid, x, y, w, h, fg):
    """The icon on img ((h, w, 3) uint8), in the box (x, y, w, h): the 32 x 32 picture centred, cut to the box."""
    w, h = min(w, 4096), min(h, 4096)
    b = tsh.clipbox(img.shape[1], img.shape[0], x, y, x + w, y + h)
    if not b:
        return
    x0, y0, x1, y1 = b
    region = img[y0:y1, x0:x1]
    surf = (region[..., 0].astype(np.int64) << 16) | (region[..., 1].astype(np.int64) << 8) | region[..., 2].astype(np.int64)
    ox = (x - x0) + ((w - ICON) // 2 if w >= ICON else -((ICON - w) // 2))
    oy = (y - y0) + ((h - ICON) // 2 if h >= ICON else -((ICON - h) // 2))
    DRAW[sid](IPen(surf, ox, oy, fg))
    region[..., 0], region[..., 1], region[..., 2] = (surf >> 16) & 255, (surf >> 8) & 255, surf & 255
