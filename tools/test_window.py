#!/usr/bin/env python3
"""
Window test: boots YesOS Desktop with a display, a virtio keyboard and a
virtio tablet. Stage 1: the console is in a window on the desktop; the test
drags it by its title bar with tablet events sent through QMP, and moves it
from the console. Stage 2 (a second boot): several windows overlap; presses
bring them to the front and give the focus, the close box closes, text
typed into the console while other windows cover it shows only where the
console is visible, at most 8 windows. Every screenshot is compared pixel for pixel with the
picture computed here: the wallpaper, then each window's shadow, its frame with rounded corners
(coverage and shadow derived from the rules below, with test_surface_host's models), title bar,
title and round buttons, the console text (replayed from the serial stream by
test_input.Terminal), the task bar, the pointer on top. Also: a press outside the title bar does
not drag, the window stays whole on the screen with its shadow cut at the edge (Review Focus 1),
a front window's shadow on the back one is put back exactly after moving and closing (2), the
minimum size keeps the title clear of the buttons (3), `desktop off`/`on`, and a mode change.
Non-zero exit status on failure.
"""
import math
import os
import re
import shutil
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_input as ti  # noqa: E402
import test_surface_host as tsh  # noqa: E402     # the models of the surface primitives

harness = ti.harness
failures = []
W, H = 1280, 720
BG, BORDER, TITLE_FG = 0x080D1A, 0x334155, 0xFFFFFF       # THEME_DEEP, THEME_BORDER (include/theme.h)
RAISED, CARD, TEXT, MUTED, ACCENT = 0x1E293B, 0x0F172A, 0xE2E8F0, 0x64748B, 0x38BDF8
RUBY, AMBER, EMERALD = 0xEF4444, 0xF59E0B, 0x10B981
WALL_RING, WALL_RADII, WALL_TEXT, WALL_TOP, WALL_BOTTOM = 0x14243B, (160, 320, 480), "YesOS Desktop", BG, CARD   # THEME_DEEP, THEME_CARD
# The frame (include/frame.h, include/desktop.h): rounded corners of radius 8, a soft shadow 12 pixels wide.
R, S, SHADOW_A = 8, 12, 130                     # FRAME_RADIUS, FRAME_SHADOW, FRAME_SHADOW_ALPHA
B, T = 1, 26                                    # WIN_BORDER, WIN_TITLE_H
TITLE_TOP, TITLE_BOTTOM, TITLE_OFF_TOP, TITLE_OFF_BOTTOM = RAISED, CARD, 0x141C2E, 0x0A0F1D
BORDER_OFF, TITLE_OFF_FG = 0x141C2E, MUTED
HILITE_RGB, HILITE_A, HILITE_INSET = 0xFFFFFF, 40, 8
TITLE_X = 10                                    # the title text, from the window's left edge
BTN_R, BTN_STEP, BTN_RIGHT, BTN_HIT = 6, 18, 20, 14
BTN_CY = B + T // 2                             # the buttons' centre line, from the window's top
MIN_RGB, MAX_RGB, CLOSE_RGB, GLYPH_RGB = EMERALD, AMBER, RUBY, BG
GRIP_INSET = 2                                  # the grip's diagonals, drawn 2 pixels in from the contents' corner
PAPER = CARD
FIT_MARGIN = 32                                 # desktop.c fit(): the text area leaves 16 pixels round the window
TASKBAR_H, TASK_BTN_W, TASK_BTN_H, TASK_GAP = 24, 150, 20, 4
TASKBAR_BG, TASK_BG, TASK_ON_BG, TASK_MIN_BG = BG, RAISED, RAISED, BG
TASK_TEXT, TASK_ON_TEXT, TASK_MIN_TEXT = TEXT, ACCENT, TEXT
START_BTN_W, START_LINE, START_TEXT = 64, ACCENT, ACCENT
TASK_X0 = TASK_GAP + START_BTN_W + TASK_GAP     # the window buttons start after the Start button
COLS = 100
# The console's rows: 40 wanted, as many as fit above the task bar with the margin (desktop.c fit).
ROWS = min(40, (H - TASKBAR_H - 2 * B - T - FIT_MARGIN) // 16)
# The console window is placed at 40,40 and clamped above the task bar (desktop.c clamp).
CON_X, CON_Y = 40, min(40, H - TASKBAR_H - (2 * B + T + ROWS * 16))
TITLE = "YesOS Console"


# ---------------------------------------------------------------- packed pixels

def pack(img):
    """(h, w, 3) uint8 -> (h, w) int64 0xRRGGBB, the form of the surface models (test_surface_host)."""
    return (img[..., 0].astype(np.int64) << 16) | (img[..., 1].astype(np.int64) << 8) | img[..., 2].astype(np.int64)


def unpack(surf):
    img = np.zeros(surf.shape + (3,), np.uint8)
    img[..., 0], img[..., 1], img[..., 2] = (surf >> 16) & 255, (surf >> 8) & 255, surf & 255
    return img


def fill(surf, x, y, w, h, rgb):
    c = tsh.clipbox(surf.shape[1], surf.shape[0], x, y, x + w, y + h)
    if c:
        surf[c[1]:c[3], c[0]:c[2]] = rgb


# ---------------------------------------------------------------- the frame model (from the rules)

def _corner():
    """The corner's coverage, R x R: as surf_circle, 4 x 4 samples, a circle of radius R round the point (R, R);
    row dy, column dx counted from the corner. Opacity = samples inside * 255 / 16."""
    return np.array([[tsh.circle_cover(i, j, R, R, R) * 255 // 16 for i in range(R)] for j in range(R)], np.int64)


CORNER = _corner()


def coverage(w, h):
    """The opacity of each pixel of a w x h rectangle with rounded corners: a pixel whose distances to the nearest
    vertical and horizontal edges, dx and dy, are both below R takes CORNER[dy][dx]; every other pixel 255."""
    dx = np.minimum(np.arange(w), w - 1 - np.arange(w))
    dy = np.minimum(np.arange(h), h - 1 - np.arange(h))
    DX, DY = np.meshgrid(dx, dy)
    cov = np.full((h, w), 255, np.int64)
    m = (DX < R) & (DY < R)
    cov[m] = CORNER[DY[m], DX[m]]
    return cov


def shadow_alpha(cx, cy):
    """The shadow at a pixel cx, cy pixels (along x and y) from the rectangle R inside the window's: its distance
    to the rounded rectangle is d = isqrt(cx^2 + cy^2) - R (0 inside); below S the opacity is
    SHADOW_A * (S - d)^2 / S^2, black, offset 0."""
    d = max(0, math.isqrt(cx * cx + cy * cy) - R)
    return SHADOW_A * (S - d) ** 2 // (S * S) if d < S else 0


SHADOW = np.array([[shadow_alpha(cx, cy) for cx in range(R + S + 1)] for cy in range(R + S + 1)], np.int64)


def m_shadow(surf, x, y, w, h):
    """frame.c wframe_shadow: every pixel within S of the window (x, y, w, h) darkened by shadow_alpha; clipped."""
    c = tsh.clipbox(surf.shape[1], surf.shape[0], x - S, y - S, x + w + S, y + h + S)
    if not c or w <= 0 or h <= 0:
        return
    x0, y0, x1, y1 = c
    px, py = np.arange(x0, x1), np.arange(y0, y1)
    cx = np.maximum(np.maximum(x + R - px, px - (x + w - 1 - R)), 0)
    cy = np.maximum(np.maximum(y + R - py, py - (y + h - 1 - R)), 0)
    CX, CY = np.meshgrid(np.minimum(cx, R + S), np.minimum(cy, R + S))
    surf[y0:y1, x0:x1] = tsh.blend(surf[y0:y1, x0:x1], 0, SHADOW[CY, CX])


def title_colours(focused):
    """The title bar's T rows: the gradient (surf_gradient_v's rule) from top to bottom."""
    col = np.zeros((T, 1), np.int64)
    top, bottom = (TITLE_TOP, TITLE_BOTTOM) if focused else (TITLE_OFF_TOP, TITLE_OFF_BOTTOM)
    tsh.m_gradient(1, T, col, 0, 0, 1, T, top, bottom)
    return col[:, 0]


def m_frame(surf, x, y, w, h, focused, content=None):
    """frame.c wframe_body and wframe_contents: the border colour through the window's rounded rectangle, then
    the inside (the rectangle B in, rounded the same) through its own coverage: the title gradient and the
    contents (packed, (h - 2B - T) x (w - 2B)); then the highlight line along the title's first row, inset
    HILITE_INSET from both sides. Clipped to the surface."""
    c = tsh.clipbox(surf.shape[1], surf.shape[0], x, y, x + w, y + h)
    if not c:
        return
    x0, y0, x1, y1 = c
    dst = np.zeros((h, w), np.int64)
    dst[y0 - y:y1 - y, x0 - x:x1 - x] = surf[y0:y1, x0:x1]
    dst = tsh.blend(dst, BORDER if focused else BORDER_OFF, coverage(w, h))
    iw, ih = w - 2 * B, h - 2 * B
    inner = np.zeros((ih, iw), np.int64)
    inner[:T, :] = title_colours(focused)[:, None]
    cov = coverage(iw, ih)
    if content is not None:
        inner[T:, :] = content
    else:
        cov[T:, :] = 0
    dst[B:B + ih, B:B + iw] = tsh.blend(dst[B:B + ih, B:B + iw], inner, cov)
    if w - 2 * HILITE_INSET > 0:
        dst[B, HILITE_INSET:w - HILITE_INSET] = tsh.blend(dst[B, HILITE_INSET:w - HILITE_INSET], HILITE_RGB, HILITE_A)
    surf[y0:y1, x0:x1] = dst[y0 - y:y1 - y, x0 - x:x1 - x]


def buttons(win):
    """The title bar's buttons, left to right: minimise, maximise (only if the window can resize; else its
    slot stays empty), close when the window has one; centres BTN_STEP apart, the last BTN_RIGHT from the
    right edge. A button that would reach the left corner is left out. [(kind, centre x from the window's left)]"""
    kinds = ["min", "max"] + (["close"] if win.closable else [])
    n = len(kinds)
    out = []
    for k, kind in enumerate(kinds):
        if kind == "max" and not win.resizable:
            continue
        cx = win.w - BTN_RIGHT - BTN_STEP * (n - 1 - k)
        if cx - BTN_R >= R:
            out.append((kind, cx))
    return out


def max_dims():
    """desktop.c max_size: the frame fills the width and the screen above the task bar, in whole characters."""
    return (W - 2 * B) // 8, (H - TASKBAR_H - 2 * B - T) // 16


def title_chars(win):
    """How many characters of the title are drawn: whole ones, ending 4 pixels before the first button's hit box."""
    bt = buttons(win)
    limit = bt[0][1] - BTN_HIT // 2 - 4 if bt else win.w - TITLE_X
    return max(0, limit - TITLE_X) // 8


def button_centre(win, kind):
    """The button's centre on the screen (the middle of its 14 x 14 hit box), or None."""
    for k, cx in buttons(win):
        if k == kind:
            return win.x + cx, win.y + BTN_CY
    return None


def close_box(win):
    return button_centre(win, "close")


def min_box(win):
    return button_centre(win, "min")


def max_box(win):
    return button_centre(win, "max")


def draw_button(surf, kind, cx, cy):
    """A round button of radius BTN_R round the point (cx, cy) and its small dark glyph."""
    tsh.m_circle(surf.shape[1], surf.shape[0], surf, cx, cy, BTN_R, {"min": MIN_RGB, "max": MAX_RGB, "close": CLOSE_RGB}[kind])
    if kind == "min":                               # a bar
        fill(surf, cx - 3, cy - 1, 6, 2, GLYPH_RGB)
    elif kind == "max":                             # a square outline, 6 x 6
        fill(surf, cx - 3, cy - 3, 6, 1, GLYPH_RGB)
        fill(surf, cx - 3, cy + 2, 6, 1, GLYPH_RGB)
        fill(surf, cx - 3, cy - 2, 1, 4, GLYPH_RGB)
        fill(surf, cx + 2, cy - 2, 1, 4, GLYPH_RGB)
    else:                                           # an X
        for i in range(6):
            fill(surf, cx - 3 + i, cy - 3 + i, 1, 1, GLYPH_RGB)
            fill(surf, cx + 2 - i, cy - 3 + i, 1, 1, GLYPH_RGB)


def grip_pixels(X, Y, W_, H_):
    """The resize grip: three diagonals, GRIP_INSET in from the contents' bottom-right corner."""
    gx, gy = X + W_ - B - 1 - GRIP_INSET, Y + H_ - B - 1 - GRIP_INSET
    return [(gx - i, gy - (d - i)) for d in (3, 7, 11) for i in range(d + 1)]


def put_glyph_p(surf, x, y, cp, color):
    g = ti.glyph(cp)
    for r in range(16):
        for c in range(8):
            if g[r] & (0x80 >> c) and 0 <= y + r < surf.shape[0] and 0 <= x + c < surf.shape[1]:
                surf[y + r, x + c] = color


def draw_window(surf, win, focus):
    """desktop.c draw_window: shadow, body, title, buttons, contents, grip."""
    X, Y, W_, H_ = win.x, win.y, win.w, win.h
    on = win.id == focus
    m_shadow(surf, X, Y, W_, H_)
    m_frame(surf, X, Y, W_, H_, on, pack(win.content))
    for i, ch in enumerate(win.title[:title_chars(win)]):
        put_glyph_p(surf, X + TITLE_X + 8 * i, Y + B + (T - 16) // 2, ord(ch), TITLE_FG if on else TITLE_OFF_FG)
    for kind, cx in buttons(win):
        draw_button(surf, kind, X + cx, Y + BTN_CY)
    if win.resizable:
        for gx, gy in grip_pixels(X, Y, W_, H_):
            surf[gy, gx] = BORDER


_wall_cache = {}


def wallpaper(w, h):
    """desktop.c build_wallpaper: the DEEP to CARD gradient over the whole screen, rings of radius 160, 320
    and 480 round the centre, the watermark centred 40 pixels below it. Built from the models of
    surf_gradient_v and surf_ring (test_surface_host.py), so the maths is the one rule."""
    if (w, h) not in _wall_cache:
        surf = np.zeros((h, w), np.int64)
        tsh.m_gradient(w, h, surf, 0, 0, w, h, WALL_TOP, WALL_BOTTOM)
        for r in WALL_RADII:
            tsh.m_ring(w, h, surf, w // 2, h // 2, r, WALL_RING, 255)
        img = unpack(surf)
        x, y = w // 2 - len(WALL_TEXT) * 8 // 2, h // 2 + 40 - 8       # text 8x16, its middle 40 below the centre
        for ch in WALL_TEXT:
            put_glyph(img, x, y, ord(ch), BORDER)
            x += 8
        _wall_cache[(w, h)] = img
    return _wall_cache[(w, h)].copy()


def task_btn_w(screen_w, n):
    """desktop.c task_btn_w: the width of a window button when n windows are open."""
    return min(TASK_BTN_W, (screen_w - START_BTN_W - 2 * TASK_GAP) // n - TASK_GAP) if n else TASK_BTN_W


def taskbar(img, wins, focus):
    """desktop.c draw_taskbar: Start outlined at the left, then a button per window in id order."""
    h, w = img.shape[:2]
    uh = h - TASKBAR_H
    img[uh:h, :] = ti.rgb(TASKBAR_BG)
    shown = [x for x in wins if not getattr(x, "minimized", False)]
    front = shown[-1] if shown else None
    order = sorted(wins, key=lambda x: x.id)
    bw = task_btn_w(w, len(order))
    by = uh + (TASKBAR_H - TASK_BTN_H) // 2
    sx = TASK_GAP                                   # Start: a one-pixel outline, its label centred
    img[by, sx:sx + START_BTN_W] = ti.rgb(START_LINE)
    img[by + TASK_BTN_H - 1, sx:sx + START_BTN_W] = ti.rgb(START_LINE)
    img[by:by + TASK_BTN_H, sx] = ti.rgb(START_LINE)
    img[by:by + TASK_BTN_H, sx + START_BTN_W - 1] = ti.rgb(START_LINE)
    for i, ch in enumerate("Start"):
        put_glyph(img, sx + (START_BTN_W - 40) // 2 + 8 * i, by + 2, ord(ch), START_TEXT)
    for k, win in enumerate(order):
        bx = TASK_X0 + k * (bw + TASK_GAP)
        mini = getattr(win, "minimized", False)
        on = not mini and win is front and win.id == focus
        img[by:by + TASK_BTN_H, bx:bx + bw] = ti.rgb(TASK_MIN_BG if mini else TASK_ON_BG if on else TASK_BG)
        for i, ch in enumerate(win.title[:(bw - 8) // 8]):
            put_glyph(img, bx + 4 + 8 * i, by + 2, ord(ch), TASK_MIN_TEXT if mini else TASK_ON_TEXT if on else TASK_TEXT)


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label, flush=True)
    if not cond:
        failures.append(label)
    return cond


def compare(got, want, label):
    if got.shape != want.shape:
        check(False, f"{label}: screenshot {got.shape[1]}x{got.shape[0]}, expected {want.shape[1]}x{want.shape[0]}")
        return
    diff = np.any(got != want, axis=2)
    bad = int(diff.sum())
    where_ = ""
    if bad:
        ys, xs = np.nonzero(diff)
        where_ = f" (x {xs.min()}..{xs.max()}, y {ys.min()}..{ys.max()})"
    check(bad == 0, f"{label}: {bad} pixel(s) differ{where_}")


def to_abs(p, size):
    """Tablet value that the driver maps to pixel p (v * (size-1) // 32767 == p)."""
    return -(-p * 32767 // (size - 1))


def desktop(w, h, wx, wy, cols, rows, client, ptr):
    """The console alone, focused, at (wx, wy)."""
    con = Win(0, wx, wy, cols, rows, TITLE, closable=False)
    con.content = client
    return compose(w, h, [con], 0, ptr)


class Session:
    """The VM, the replayed terminal and where the window is."""

    def __init__(self, vm, cols=COLS, rows=ROWS):
        self.vm = vm
        self.cut = None
        self.cols, self.rows = cols, rows

    def clear_terminal(self):
        start = len(self.vm.raw())
        self.vm.send("term clear", 1)
        raw = self.vm.raw()
        self.cut = raw.index(b"term clear\n", start) + len(b"term clear\n")

    def client(self):
        t = ti.Terminal(self.cols * 8, self.rows * 16)
        for b in self.vm.raw()[self.cut:]:
            t.put(b)
        return t.picture()

    def point(self, x, y):
        self.vm.pointer(to_abs(x, W), to_abs(y, H))
        self.ptr = (x, y)

    def drag(self, x0, y0, x1, y1, steps=6):
        self.point(x0, y0)
        self.vm.button("left", True)
        for i in range(1, steps + 1):
            self.point(x0 + (x1 - x0) * i // steps, y0 + (y1 - y0) * i // steps)
        self.vm.button("left", False)
        time.sleep(0.3)


def status(vm):
    m = vm.send("desktop", 1.5)
    r = re.search(r"window at (-?\d+),(-?\d+), (\d+)x(\d+) pixels, (\d+)x(\d+) characters; (\d+) moves, (\d+) drags",
                  vm.since(m))
    return tuple(int(v) for v in r.groups()) if r else None


class Win:
    def __init__(self, wid, x, y, cols, rows, title, closable=True, resizable=True):
        self.id, self.x, self.y, self.cols, self.rows, self.title = wid, x, y, cols, rows, title
        self.closable, self.resizable = closable, resizable
        self.minimized = False
        self.w, self.h = 2 * B + cols * 8, 2 * B + T + rows * 16
        self.content = np.zeros((rows * 16, cols * 8, 3), np.uint8)
        self.content[:] = ti.rgb(PAPER)

    def text(self, col, row, color, text):
        x, y = col * 8, row * 16
        for ch in text:
            g = ti.glyph(ord(ch))
            for r in range(16):
                for c in range(8):
                    py, px = y + r, x + c
                    if g[r] & (0x80 >> c) and 0 <= py < self.content.shape[0] and 0 <= px < self.content.shape[1]:
                        self.content[py, px] = ti.rgb(color)
            x += 8


def put_glyph(img, x, y, cp, color):
    g = ti.glyph(cp)
    for r in range(16):
        for c in range(8):
            if g[r] & (0x80 >> c):
                img[y + r, x + c] = ti.rgb(color)


def compose(w, h, wins, focus, ptr):
    """Same as compose() in src/desktop.c, for the whole screen; wins bottom to top."""
    surf = pack(wallpaper(w, h))
    for win in wins:
        if not win.minimized:
            draw_window(surf, win, focus)
    img = unpack(surf)
    taskbar(img, wins, focus)
    ti.draw_arrow(img, *ptr)
    return img


def model_selfcheck():
    """The model's own geometry: what the C relies on, checked once from the rules."""
    # the inside's corner pixels that are not fully covered all lie in the outer corner (where the border is drawn)
    ok = all(CORNER[j][R - 1] == 255 and CORNER[R - 1][j] == 255 for j in range(R))
    check(ok, "model: the corner's last row and column are fully covered (the inside's corners sit on the border's)")
    w = Win(9, 0, 0, 16, 3, "x")
    cov = coverage(w.w - 2 * B, w.h - 2 * B)
    check(all(cov[gy - B, gx - B] == 255 for gx, gy in grip_pixels(0, 0, w.w, w.h)),
          "model: every grip pixel lies where the contents are fully opaque")
    check(SHADOW[0][0] == SHADOW_A and SHADOW[0][R + 1] == SHADOW_A * (S - 1) ** 2 // (S * S) and SHADOW[0][R + S - 1] == 0,
          "model: shadow 130 inside, 130*121/144 one pixel out, 0 at 12")


def flags(vm):
    """window list: {id: the text after "characters"} (", focused", ", top", ", minimized", ", maximized")."""
    m = vm.send("window list", 1.5)
    return {int(i): rest for i, rest in re.findall(r"  (\d+): \".*?\" at -?\d+,-?\d+, \d+x\d+ pixels, \d+x\d+ characters([^\n\r]*)", vm.since(m))}


def listing(vm):
    m = vm.send("window list", 1.5)
    return re.findall(r"  (\d+): \"(.*?)\" at (\d+),(\d+), (\d+)x(\d+) pixels, (\d+)x(\d+) characters(, focused)?(, top)?",
                      vm.since(m))


def stage2(tmpdir):
    disk = os.path.join(tmpdir, "disk2.img")
    qmp = os.path.join(tmpdir, "qmp2.sock")
    shot = os.path.join(tmpdir, "shot2.ppm")
    shutil.copyfile(harness.SRC_DISK, disk)
    vm = ti.InputYesOS(disk, 40000 + (os.getpid() + 7) % 20000, qmp)
    try:
        check(vm.wait_for("YesOS [", 90), "stage 2: second boot")
        s = Session(vm)
        s.point(1000, 710)
        con = Win(0, CON_X, CON_Y, COLS, ROWS, TITLE, closable=False)
        s.clear_terminal()

        def screen(wins, focus, label):
            con.content = s.client()
            compare(vm.screendump(shot), compose(W, H, wins, focus, s.ptr), label)

        m = vm.send("window new 40 10 Notes", 1.5)
        check("[WINDOW] 1 \"Notes\" at 120,80, 40x10 characters" in vm.since(m), "window new: id 1 at 120,80")
        w1 = Win(1, 120, 80, 40, 10, "Notes")
        vm.send("window text 1 1 1 802020 Hola, ventana: ñ á €", 1)
        w1.text(1, 1, 0x802020, "Hola, ventana: ñ á €")
        long_title = "Second window with a title too long for it"
        m = vm.send(f"window new 30 8 {long_title}", 1.5)
        check("[WINDOW] 2 " in vm.since(m), "window new: id 2")
        w2 = Win(2, 152, 112, 30, 8, long_title)
        vm.send("window text 2 0 7 205020 bottom line, clipped at the right edge of the window", 1)
        w2.text(0, 7, 0x205020, "bottom line, clipped at the right edge of the window")
        screen([con, w1, w2], 2, "three windows: the newest on top and focused, long title cut")

        lst = listing(vm)
        check([(e[0], e[8], e[9]) for e in lst] == [("2", ", focused", ", top"), ("1", "", ""), ("0", "", "")],
              f"window list: 2 (focused, top), 1, 0 ({[e[0] for e in lst]})")

        s.point(60, 650)                                    # the console, where nothing covers it
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.3)
        screen([w1, w2, con], 0, "press on the console: to the front, focused, covers the others")

        vm.send("window front 1", 1)
        screen([w2, con, w1], 1, "window front 1")

        vm.send("window front 2", 1)
        s.drag(200, 122, 548, 410)                          # title bar of 2 at (152,112): +348, +288
        w2.x, w2.y = 500, 400
        screen([con, w1, w2], 2, "window 2 dragged by its title bar over the console")

        # window 1 dragged over the console's cursor line (a drag prints nothing)
        t = ti.Terminal(COLS * 8, ROWS * 16)
        for b in vm.raw()[s.cut:]:
            t.put(b)
        line_y = CON_Y + B + T + t.row * 16                    # the line being typed on, on the screen
        ny = line_y - B - T - 8                             # its text area starts half a line above it
        s.drag(w1.x + 60, w1.y + 10, 60 + 60, ny + 10)
        w1.x, w1.y = 60, ny
        ti.type_us(vm, "qq the console is behind two windows")
        time.sleep(1)
        screen([con, w2, w1], 1, "text typed into the covered console shows only where it is visible")

        # the close box of window 1: pressed, 1 comes to the front and closes
        s.point(*close_box(w1))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.3)
        screen([con, w2], 2, "close box: window 1 closed, the console's line under it shown again")
        vm.tap("ret")
        time.sleep(1)

        m = vm.send("window close 0", 1)
        check("cannot be closed" in vm.since(m), "the console's window cannot be closed")
        m = vm.send("window close 2", 1)
        check("[WINDOW] 2 closed" in vm.since(m), "window close 2")
        screen([con], 0, "only the console left, focused again")

        def opened(m, title, cols, rows):
            r = re.search(r'\[WINDOW\] (\d+) "' + re.escape(title) + r'" at (\d+),(\d+)', vm.since(m))
            check(r is not None, f"window new: {title}")
            return Win(int(r.group(1)), int(r.group(2)), int(r.group(3)), cols, rows, title) if r else None

        # Review Focus 2: the front window's shadow falls on the back window's contents; moving the front
        # window away, bringing the back one forward and closing the front one put every pixel back.
        back = opened(vm.send("window new 40 10 Back", 1.5), "Back", 40, 10)
        for row in (0, 1, 2, 5, 9):
            vm.send(f"window text {back.id} 0 {row} e2e8f0 " + "#" * 40, 0.5)
            back.text(0, row, 0xE2E8F0, "#" * 40)
        front = opened(vm.send("window new 30 6 Front", 1.5), "Front", 30, 6)
        fx, fy = front.x, front.y
        check(back.x < fx - S and back.y < fy - S and fx < back.x + back.w and fy < back.y + back.h,
              f"the front window ({fx},{fy}) overlaps the back one ({back.x},{back.y}) with room for its shadow")
        with_shadow = compose(W, H, [con, back, front], front.id, (0, 0))
        without = compose(W, H, [con, back], front.id, (0, 0))
        ys, xs = np.nonzero(np.any(with_shadow[:H - TASKBAR_H] != without[:H - TASKBAR_H], axis=2))   # the task bar differs
        outside = [(x, y) for x, y in zip(xs, ys) if not (fx <= x < fx + front.w and fy <= y < fy + front.h)]
        check(len(outside) > 0 and all(fx - S < x < fx + front.w + S and fy - S < y < fy + front.h + S for x, y in outside) and
              any(back.y + B + T <= y < back.y + back.h - B and back.x + B <= x < back.x + back.w - B for x, y in outside),
              f"model: the front window's shadow darkens {len(outside)} pixels round it, some on the back window's contents")
        screen([con, back, front], front.id, "Review Focus 2: the front window's shadow on the back window's contents")
        # Task 6: the maximise button and `window maximize`, with Review Focus 4
        MC, MR = max_dims()
        fid = front.id

        def press(x, y):
            s.point(x, y)
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(0.4)

        def big(x=0, y=0):
            return Win(fid, x, y, MC, MR, "Front")

        def where(wid):
            return {int(e[0]): (int(e[2]), int(e[3]), int(e[6]), int(e[7])) for e in listing(vm)}.get(wid)

        check(MC == 159 and MR == 41, f"model: maximised is {MC}x{MR} characters (frame {2 * B + MC * 8}x{2 * B + T + MR * 16})")
        press(*max_box(front))                              # by button
        screen([con, back, big()], fid, "maximise button: fills the screen above the task bar from 0,0, shadow and corners")
        check(where(fid) == (0, 0, MC, MR) and "maximized" in flags(vm)[fid],
              f"maximised: at 0,0, {MC}x{MR}, listed as maximized ({where(fid)})")
        press(*max_box(big()))                              # again: back
        screen([con, back, front], fid, "second press: position and size restored, the back window's contents exact")
        check(where(fid) == (fx, fy, 30, 6) and "maximized" not in flags(vm)[fid], f"restored: at {fx},{fy}, 30x6 ({where(fid)})")
        m = vm.send(f"window maximize {fid}", 1.5)
        check(f"[WINDOW] {fid} maximized, {MC}x{MR} characters at 0,0" in vm.since(m), "window maximize: reports 159x41 at 0,0")
        screen([con, back, big()], fid, "window maximize: the same as the button")
        m = vm.send(f"window maximize {fid}", 1.5)
        check(f"[WINDOW] {fid} restored to 30x6 characters at {fx},{fy}" in vm.since(m), "window maximize again: restored")
        screen([con, back, front], fid, "window maximize again: restored exactly")

        # a press on the title bar that goes nowhere (left and up from 0,0) is not a move: it stays maximised,
        # and the next press of the button still brings back the old place and size
        vm.send(f"window maximize {fid}", 1.5)
        s.drag(300, 10, 250, 5)
        check(where(fid) == (0, 0, MC, MR) and "maximized" in flags(vm)[fid],
              f"dragged left and up from 0,0: nowhere to go, so still maximized ({where(fid)})")
        s.point(300, 10)                                    # a press and release with no motion at all
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.3)
        check(where(fid) == (0, 0, MC, MR) and "maximized" in flags(vm)[fid],
              f"a title-bar press without motion: still maximized ({where(fid)})")
        press(*max_box(big()))
        check(where(fid) == (fx, fy, 30, 6) and "maximized" not in flags(vm)[fid],
              f"the button after those presses restores the old place and size ({where(fid)})")
        screen([con, back, front], fid, "restored to 30x6 at its first place after the presses that went nowhere")

        # the grip of a maximised window starts from its true size: one pixel of motion keeps 159x41
        vm.send(f"window maximize {fid}", 1.5)
        gx, gy = big().w - B - GRIP_INSET - 1, big().h - B - GRIP_INSET - 1
        s.drag(gx, gy, gx - 1, gy, steps=1)
        check(where(fid) == (0, 0, MC, MR) and "maximized" in flags(vm)[fid],
              f"grip moved one pixel: still {MC}x{MR} and maximized ({where(fid)})")
        vm.send(f"window size {fid} {MC} {MR}", 1.5)
        check(where(fid) == (0, 0, MC, MR) and "maximized" in flags(vm)[fid],
              f"window size {MC} {MR} on a maximised window: unchanged ({where(fid)})")
        press(*max_box(big()))
        check(where(fid) == (fx, fy, 30, 6), f"and the button still restores the old size ({where(fid)})")

        # dragged: not maximised any more, the size kept
        vm.send(f"window maximize {fid}", 1.5)
        s.drag(300, 10, 400, 60)
        dx, dy = min(100, W - big().w), min(50, H - TASKBAR_H - big().h)
        screen([con, back, big(dx, dy)], fid, f"dragged by its title bar: moved to {dx},{dy}, the size kept")
        check(where(fid) == (dx, dy, MC, MR) and "maximized" not in flags(vm)[fid],
              f"dragged: no longer maximized, still {MC}x{MR} at {dx},{dy} ({where(fid)})")
        press(*max_box(big(dx, dy)))                        # maximise again from this place...
        check(where(fid) == (0, 0, MC, MR) and "maximized" in flags(vm)[fid], "maximised again after the drag")
        press(*max_box(big()))                              # ...and back to where the drag left it
        screen([con, back, big(dx, dy)], fid, "restored to where the drag left it")
        vm.send(f"window size {fid} 30 6", 1.5)
        vm.send(f"window move {fid} {fx} {fy}", 1.5)
        front.x, front.y = fx, fy
        screen([con, back, front], fid, "back to 30x6 at its first place")

        # `window move` and `window size` also end it
        vm.send(f"window maximize {fid}", 1.5)
        vm.send(f"window move {fid} 5 5", 1.5)
        check(where(fid) == (5, 5, MC, MR) and "maximized" not in flags(vm)[fid], f"window move clears maximized, size kept ({where(fid)})")
        vm.send(f"window maximize {fid}", 1.5)
        vm.send(f"window size {fid} 30 6", 1.5)
        check(where(fid) == (0, 0, 30, 6) and "maximized" not in flags(vm)[fid], f"window size clears maximized ({where(fid)})")
        vm.send(f"window move {fid} {fx} {fy}", 1.5)
        screen([con, back, front], fid, "back to 30x6 at its first place again")

        # minimise and restore keep it; the next press restores the first place
        vm.send(f"window maximize {fid}", 1.5)
        vm.send(f"window min {fid}", 1.5)
        mf = big()
        mf.minimized = True
        screen([con, back, mf], back.id, "maximised, then minimised: only the others show")
        check("minimized" in flags(vm)[fid] and "maximized" in flags(vm)[fid], "minimised: still maximized")
        vm.send(f"window restore {fid}", 1.5)
        screen([con, back, big()], fid, "restored from minimised: maximised as it was")
        check("maximized" in flags(vm)[fid] and where(fid) == (0, 0, MC, MR), "restored: maximized, 0,0")
        press(*max_box(big()))
        screen([con, back, front], fid, "pressed once more: the place and size from before")

        # closing a maximised window puts every pixel back
        tmp = opened(vm.send("window new 30 6 Temp", 1.5), "Temp", 30, 6)
        vm.send(f"window maximize {tmp.id}", 1.5)
        tm = Win(tmp.id, 0, 0, MC, MR, "Temp")
        screen([con, back, front, tm], tmp.id, "a second window maximised over the others")
        vm.send(f"window close {tmp.id}", 1.5)
        screen([con, back, front], fid, "the maximised window closed: the others and the wallpaper exact")

        vm.send(f"window move {front.id} 700 300", 1.5)
        front.x, front.y = 700, 300
        screen([con, back, front], front.id, "the front window moved away: the back window's contents restored exactly")
        vm.send(f"window move {front.id} {fx} {fy}", 1.5)
        front.x, front.y = fx, fy
        screen([con, back, front], front.id, "moved back: its shadow on the back window again")
        vm.send(f"window front {back.id}", 1.5)
        screen([con, front, back], back.id, "the back window to the front: its shadow now falls on the other")
        vm.send(f"window front {front.id}", 1.5)
        screen([con, back, front], front.id, "and back again")
        # across the console's right edge, so part of its shadow falls where only the wallpaper is (the back
        # window that takes the focus and the console, whose output scrolls, are repainted anyway): closing
        # it must repaint that too
        front.x = con.x + con.w - 100
        vm.send(f"window move {front.id} {front.x} {fy}", 1.5)
        screen([con, back, front], front.id, "the front window across the console's right edge, its shadow on the wallpaper")
        m = vm.send(f"window close {front.id}", 1.5)
        check(f"[WINDOW] {front.id} closed" in vm.since(m), "the front window closed")
        screen([con, back], back.id, "the front window closed: the back window, the console and the wallpaper restored exactly")

        # Review Focus 3: at the minimum size the title stops before the buttons, which overlap neither
        # each other nor the corners
        long = "A long title, cut before the buttons"
        small = opened(vm.send(f"window new 30 6 {long}", 1.5), long, 30, 6)
        m = vm.send(f"window size {small.id} 5 1", 1.5)
        check(f"[WINDOW] {small.id} is 16x3 characters" in vm.since(m), "asked for 5x1: the minimum, 16x3")
        small = Win(small.id, small.x, small.y, 16, 3, long)
        bt = buttons(small)
        n = title_chars(small)
        check(len(bt) == 3 and 0 < n < len(long) and TITLE_X + 8 * n <= bt[0][1] - BTN_R,
              f"model: {n} characters of the title, ending at {TITLE_X + 8 * n}, before the first button at {bt[0][1] - BTN_R}")
        check(all(bt[k + 1][1] - BTN_HIT // 2 >= bt[k][1] + BTN_HIT // 2 for k in range(len(bt) - 1)) and
              bt[0][1] - BTN_R >= R and bt[-1][1] + BTN_R <= small.w - R,
              "model: the three buttons and their hit boxes do not overlap, nor reach the corners")
        screen([con, back, small], small.id, "Review Focus 3: the window at the minimum size, title cut, three buttons")
        vm.send(f"window close {small.id}", 1)
        vm.send(f"window close {back.id}", 1)
        screen([con], 0, "both closed: only the console")

        def heap():
            r = re.search(r"desktop heap: (\d+) bytes used, (\d+) allocations, (\d+) windows", vm.since(vm.send("desktop heap", 1.5)))
            return tuple(int(v) for v in r.groups()) if r else None

        h_one = heap()
        for i in range(7):
            vm.send(f"window new 10 3 w{i}", 1)
        m = vm.send("window new 10 3 one too many", 1.5)
        check("cannot open another window (at most 8" in vm.since(m), "at most 8 windows")
        lst = listing(vm)
        check(len(lst) == 8, f"8 windows listed ({len(lst)})")
        # Task 7: memory. All 8 windows maximised in turn (the console last), under the usual 512 MiB: the heap
        # holds them (each contents surface is 159x41 characters, 4 bytes a pixel), every one is still there and
        # drawn, and a ninth is refused as before
        h_small = heap()
        wins8 = [Win(int(e[0]), int(e[2]), int(e[3]), int(e[6]), int(e[7]), e[1]) for e in lst if e[0] != "0"]
        wins8.sort(key=lambda wn: wn.id)                    # the listing is top first; the model wants bottom to top
        for wn in wins8:
            vm.send(f"window maximize {wn.id}", 1)
        vm.send("window maximize 0", 1.5)
        h_big = heap()
        flg = flags(vm)
        check(all("maximized" in flg[wn.id] for wn in wins8) and "maximized" in flg[0],
              f"all 8 windows maximised ({sorted(flg)})")
        got8 = {int(e[0]): (int(e[2]), int(e[3]), int(e[6]), int(e[7])) for e in listing(vm)}
        check(len(got8) == 8 and all(v == (0, 0, MC, MR) for v in got8.values()), f"all 8 are {MC}x{MR} characters at 0,0 ({got8})")
        mx_ = [Win(wn.id, 0, 0, MC, MR, wn.title) for wn in wins8]
        foc = lambda: next(int(e[0]) for e in listing(vm) if e[8])
        cm = Win(0, 0, 0, MC, MR, TITLE, closable=False)    # the console maximised too (covered, so its text does not show)
        compare(vm.screendump(shot), compose(W, H, [cm] + mx_, foc(), s.ptr),
                "8 windows maximised: the top one fills the screen above the task bar")
        m = vm.send("window new 10 3 one too many", 1.5)
        check("cannot open another window (at most 8" in vm.since(m), "a ninth is refused with 8 maximised")
        need = 8 * (MC * 8) * (MR * 16) * 4                 # the 8 contents surfaces
        if not check(h_one is not None and h_small is not None and h_big is not None and h_big[2] == 8,
                     f"desktop heap reports 8 windows ({h_one}, {h_small}, {h_big})"):
            raise SystemExit("desktop heap gave no usable answer")
        print(f"MEMORY: heap_used {h_one[0]} B with the console alone, {h_small[0]} B with 8 small windows, "
              f"{h_big[0]} B with 8 maximised ({h_big[1]} allocations); 8 contents surfaces alone are {need} B")

        check(h_big[0] - h_small[0] <= need, "the 8 maximised windows cost no more heap than their surfaces")
        # restoring them one by one: each is still drawn where it was
        vm.send("window maximize 0", 1.5)
        for k in range(len(wins8) - 1, 0, -1):
            vm.send(f"window maximize {wins8[k].id}", 1)
            # restored: its place from before, but never smaller than the minimum, 16x3 (desktop_maximize)
            mx_[k] = Win(wins8[k].id, wins8[k].x, wins8[k].y, max(wins8[k].cols, 16), max(wins8[k].rows, 3), wins8[k].title)
            screen([con] + mx_, foc(), f"restored {wins8[k].title}: every window drawn")
        vm.send(f"window maximize {wins8[0].id}", 1)
        got8 = {int(e[0]): (int(e[2]), int(e[3]), int(e[6]), int(e[7])) for e in listing(vm)}
        check(all(got8[wn.id] == (wn.x, wn.y, max(wn.cols, 16), max(wn.rows, 3)) for wn in wins8), f"the 7 windows back at their places ({got8})")
        for e in lst:
            if e[0] != "0":
                vm.send(f"window close {e[0]}", 0.5)
        time.sleep(1)
        screen([con], 0, "all closed again: only the console")
        st = status(vm)
        check(st is not None, "desktop status after closing them")
        # desktop off, then on: still maximised (a window, then the console). The console's text is not
        # modelled across the change, so only the part the window alone covers is compared
        lw = opened(vm.send("window new 30 6 Last", 1.5), "Last", 30, 6)
        lx, ly = lw.x, lw.y
        vm.send(f"window maximize {lw.id}", 1.5)
        vm.send("desktop off", 1.5)
        vm.send("desktop on", 2)
        mf = Win(lw.id, 0, 0, MC, MR, "Last")
        want = compose(W, H, [con, mf], lw.id, s.ptr)
        got = vm.screendump(shot)
        compare(got[B:mf.h - R, R:mf.w - R], want[B:mf.h - R, R:mf.w - R],
                "desktop off then on: the maximised window as it was (compared where only it shows)")
        check(where(lw.id) == (0, 0, MC, MR) and "maximized" in flags(vm)[lw.id], f"desktop off, on: still maximized ({where(lw.id)})")
        press(*max_box(mf))
        check(where(lw.id) == (lx, ly, 30, 6) and "maximized" not in flags(vm)[lw.id], f"and one press restores it ({where(lw.id)})")
        vm.send(f"window close {lw.id}", 1)
        vm.send("window maximize 0", 2)
        check(where(0) == (0, 0, MC, MR) and "maximized" in flags(vm)[0], f"the console maximised ({where(0)})")
        vm.send("desktop off", 1.5)
        vm.send("desktop on", 2)
        check(where(0) == (0, 0, MC, MR) and "maximized" in flags(vm)[0], f"desktop off, on: the console still maximised ({where(0)})")
        vm.send("window maximize 0", 2)
        check(where(0) == (CON_X, CON_Y, COLS, ROWS) and "maximized" not in flags(vm)[0],
              f"the console restored to {CON_X},{CON_Y}, {COLS}x{ROWS} ({where(0)})")
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "stage 2: no kernel faults")
    finally:
        vm.stop()


def stage3(tmpdir):
    """A failed allocation: a 4096x4096 mode (the display has a 128 MB memory for it) leaves the heap too
    small for a maximised window's 66 MB contents. Maximise returns FALSE and leaves the window as it was."""
    disk = os.path.join(tmpdir, "disk3.img")
    qmp = os.path.join(tmpdir, "qmp3.sock")
    shutil.copyfile(harness.SRC_DISK, disk)
    vm = ti.InputYesOS(disk, 40000 + (os.getpid() + 13) % 20000, qmp, display="bochs-display,vgamem=128M")
    try:
        check(vm.wait_for("YesOS [", 90), "stage 3: third boot, a display with 128 MB of memory")
        m = vm.send("display mode 4096 4096", 6)
        check("[DISPLAY] mode 4096x4096" in vm.since(m), "stage 3: the 4096x4096 mode")
        m = vm.send("window new 20 5 Small", 3)
        r = re.search(r'\[WINDOW\] (\d+) "Small" at (\d+),(\d+)', vm.since(m))
        check(r is not None, "stage 3: a small window")
        if not r:
            return
        wid, wx, wy = int(r.group(1)), int(r.group(2)), int(r.group(3))
        vm.send("window new 300 100 Pad", 4)
        sm = Win(wid, wx, wy, 20, 5, "Small")

        def state():
            return [(e[2], e[3], e[6], e[7]) for e in listing(vm) if int(e[0]) == wid]

        def unchanged(label):
            check(state() == [(str(wx), str(wy), "20", "5")],
                  f"{label}: still {wx},{wy}, 20x5 ({state()})")
            check("maximized" not in flags(vm)[wid], f"{label}: not maximized")

        m = vm.send(f"window maximize {wid}", 3)
        check(f"window: no memory to resize window {wid}" in vm.since(m), "window maximize with no memory: refused, says so")
        unchanged("after the command")
        cx, cy = wx + sm.w - BTN_RIGHT - BTN_STEP, wy + BTN_CY                  # its maximise button
        vm.pointer(to_abs(cx, 4096), to_abs(cy, 4096))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(1)
        unchanged("after the button")
        vm.send(f"window close {wid + 1}", 2)               # the pad goes, the mode shrinks: now it fits
        vm.send("display mode 1280 720", 3)
        m = vm.send(f"window maximize {wid}", 2)
        MC, MR = max_dims()
        check(f"[WINDOW] {wid} maximized, {MC}x{MR} characters at 0,0" in vm.since(m), "with memory again the same command maximises")
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "stage 3: no kernel faults")
    finally:
        vm.stop()


def main():
    model_selfcheck()
    tmpdir = tempfile.mkdtemp(prefix="yesos_window_")
    disk = os.path.join(tmpdir, "disk.img")
    qmp = os.path.join(tmpdir, "qmp.sock")
    shot = os.path.join(tmpdir, "shot.ppm")
    shutil.copyfile(harness.SRC_DISK, disk)
    vm = ti.InputYesOS(disk, 40000 + os.getpid() % 20000, qmp)
    try:
        check(vm.wait_for("YesOS [", 90), "system boots with a display, keyboard and tablet")
        out = vm.output()
        check(f"[ OK ] WINDOWS          : desktop, the console in a window at {CON_X},{CON_Y}" in out,
              f"boot summary: the console in a window at {CON_X},{CON_Y}")
        check(f"[ OK ] TERMINAL         : console on the screen, {COLS}x{ROWS} characters" in out,
              f"boot summary: the console is {COLS}x{ROWS} characters")
        ww, wh = 2 * B + COLS * 8, 2 * B + T + ROWS * 16
        check(status(vm) == (CON_X, CON_Y, ww, wh, COLS, ROWS, 0, 0), f"desktop status: window {ww}x{wh} at {CON_X},{CON_Y}")

        s = Session(vm)
        s.point(900, 650)                                    # on the background, out of the way
        s.clear_terminal()
        ti.type_us(vm, "qq typed in the window")
        vm.tap("ret")
        time.sleep(1)
        compare(vm.screendump(shot), desktop(W, H, CON_X, CON_Y, COLS, ROWS, s.client(), s.ptr),
                "desktop, window frame, title and console")

        # drag by the title bar: +150, -20
        NX, NY = CON_X + 150, CON_Y - 20
        s.drag(300, CON_Y + 10, 450, CON_Y - 10)
        st = status(vm)
        check(st is not None and st[:2] == (NX, NY) and st[7] == 1,
              f"dragged by the title bar to {NX},{NY} ({st})")
        s.clear_terminal()                                   # the status line above went into the window
        compare(vm.screendump(shot), desktop(W, H, NX, NY, COLS, ROWS, s.client(), s.ptr),
                "after the drag: window moved whole, background repainted")

        # a press in the text area or on the background does not drag
        s.drag(400, 400, 600, 500)
        s.drag(100, 600, 50, 500)
        st = status(vm)
        check(st is not None and st[:2] == (NX, NY) and st[7] == 1,
              f"presses outside the title bar move nothing ({st})")

        # dragged far right and down: stops with the window whole on the screen
        s.drag(NX + 70, NY + 10, W - 1, H - 1)
        st = status(vm)
        check(st is not None and st[:2] == (W - ww, H - TASKBAR_H - wh),
              f"clamped at {W - ww},{H - TASKBAR_H - wh}, above the task bar ({st})")

        # moved from the console, then typed into at the new place
        m = vm.send("desktop move 0 0", 1.5)
        check("window at 0,0" in vm.since(m), "desktop move 0 0")
        s.clear_terminal()
        ti.type_us(vm, "qq after the move")
        time.sleep(1)
        compare(vm.screendump(shot), desktop(W, H, 0, 0, COLS, ROWS, s.client(), s.ptr),
                "moved to 0,0: frame, text typed there, pointer")
        vm.tap("ret")
        time.sleep(1)

        # a small drag in steps of a few pixels (overlapping copies)
        s.drag(100, 10, 103, 13, steps=3)
        st = status(vm)
        check(st is not None and st[:2] == (3, 3), f"small overlapping moves: at 3,3 ({st})")
        s.clear_terminal()
        compare(vm.screendump(shot), desktop(W, H, 3, 3, COLS, ROWS, s.client(), s.ptr),
                "after small overlapping moves")

        # desktop bench: 16 compositions and 16 scrolls by 0 lines leave the
        # screen as it was, plus the lines the command printed
        moves0 = status(vm)[6]
        m = vm.send("desktop bench", 4)
        out = vm.since(m)
        check("desktop bench: compose" in out and "desktop bench: scroll" in out, "desktop bench reports both measures")
        idle = re.search(r"desktop bench: idle poll of the open documents: \d+ instructions per pass \(\d+ per second at 10 passes per second\), 0 element repaints and 0 pixels composed in 16 passes", out)
        check(idle is not None, "desktop bench reports an idle poll: nothing repainted or composed in 16 passes")
        compare(vm.screendump(shot), desktop(W, H, 3, 3, COLS, ROWS, s.client(), s.ptr),
                "after desktop bench: the same screen plus its output")
        # Task 7: the drag step line. The console at 3,3 moves 16 pixels right: the pixels composed are the old
        # and the new rectangle, each grown by the shadow and cut to the screen, and no more
        drag = re.search(r"desktop bench: one drag step: (\d+) instructions, (\d+) pixels", out)
        check(drag is not None and int(drag.group(1)) > 0, f"desktop bench reports one drag step ({drag.group(0) if drag else None})")

        def grown(x, y):
            return (min(x + ww + S, W) - max(x - S, 0)) * (min(y + wh + S, H) - max(y - S, 0))
        if drag:
            bound = grown(3, 3) + grown(19, 3)
            least = 2 * (ww * wh - 2 * R * R)               # surely composed: both windows' own pixels (corners spared)
            check(least <= int(drag.group(2)) <= bound,
                  f"drag step composes {drag.group(2)} pixels, within [{least}, {bound}] (both rectangles grown by {S}); the screen is {W * H}")
        st = status(vm)
        check(st is not None and st[:2] == (3, 3) and st[6] == moves0, f"the bench put the window back and counted no moves ({st})")

        # the console minimised from its task bar button: the whole wallpaper shows, centre rings and watermark
        def press_btn(x, y):
            s.point(x, y)
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(0.5)
            s.point(900, 650)
        press_btn(TASK_X0 + 10, H - 12)
        con = Win(0, 3, 3, COLS, ROWS, TITLE, closable=False)
        con.minimized = True
        compare(vm.screendump(shot), compose(W, H, [con], 0, s.ptr), "console minimised: the wallpaper whole")
        press_btn(TASK_X0 + 10, H - 12)
        st = status(vm)
        check(st is not None and st[:2] == (3, 3), f"console restored from its button ({st})")

        # Review Focus 1: dragged past each edge and corner, the window stops whole on the screen and its
        # shadow and corners are cut at the screen's edge (the framebuffer's bounds: test_frame_host.py)
        mx, my = W - ww, H - TASKBAR_H - wh                 # the farthest the window can go
        wx, wy = 3, 3
        for label, (px, py), (ex, ey) in (("left edge", (0, None), (0, None)), ("top edge", (None, 0), (None, 0)),
                                          ("right edge", (W - 1, None), (mx, None)), ("bottom edge", (None, H - 1), (None, my)),
                                          ("top-left corner", (0, 0), (0, 0)), ("top-right corner", (W - 1, 0), (mx, 0)),
                                          ("bottom-right corner", (W - 1, H - 1), (mx, my)), ("bottom-left corner", (0, H - 1), (0, my))):
            gx, gy = wx + 200, wy + B + 10                  # a point of the title bar, clear of the buttons
            s.drag(gx, gy, gx if px is None else px, gy if py is None else py, steps=4)
            ex, ey = wx if ex is None else ex, wy if ey is None else ey
            st = status(vm)
            check(st is not None and st[:2] == (ex, ey), f"dragged past the {label}: stops at {ex},{ey} ({st})")
            wx, wy = (st[0], st[1]) if st else (ex, ey)
            s.clear_terminal()
            compare(vm.screendump(shot), desktop(W, H, wx, wy, COLS, ROWS, s.client(), s.ptr),
                    f"past the {label}: frame, corners and shadow cut at the screen's edge")
        m = vm.send("desktop move 3 3", 1.5)
        check("window at 3,3" in vm.since(m), "desktop move 3 3")

        # off: the console takes the whole screen; on: the window again
        m = vm.send("desktop off", 1.5)
        m = vm.send("term", 1)
        check(f"on, {W // 8}x{H // 16} characters at 0,0" in vm.since(m), "desktop off: the console takes the whole screen")
        vm.send("desktop on", 1.5)
        st = status(vm)
        check(st is not None and st[:2] == (3, 3), f"desktop on: the window where it was ({st})")

        # a smaller mode: the console shrinks to fit, the window stays whole
        # a maximised window other than the console follows the mode change: maximised for the new screen
        m = vm.send("window new 30 6 Mx", 1.5)
        mid = int(re.search(r"\[WINDOW\] (\d+) \"Mx\"", vm.since(m)).group(1))
        vm.send(f"window maximize {mid}", 1.5)
        vm.send("display mode 800 600", 2)
        mc8, mr8 = (800 - 2 * B) // 8, (600 - TASKBAR_H - 2 * B - T) // 16
        e = [x for x in listing(vm) if int(x[0]) == mid]
        check(len(e) == 1 and (int(e[0][2]), int(e[0][3]), int(e[0][6]), int(e[0][7])) == (0, 0, mc8, mr8) and
              "maximized" in flags(vm)[mid],
              f"800x600: the maximised window is {mc8}x{mr8} at 0,0, still maximized ({e})")
        vm.send(f"window maximize {mid}", 1.5)
        e = [x for x in listing(vm) if int(x[0]) == mid]
        check(len(e) == 1 and (int(e[0][6]), int(e[0][7])) == (30, 6) and "maximized" not in flags(vm)[mid] and
              int(e[0][2]) + int(e[0][4]) <= 800 and int(e[0][3]) + int(e[0][5]) <= 600 - TASKBAR_H,
              f"800x600: restored to 30x6, on the screen ({e})")
        vm.send(f"window close {mid}", 1.5)
        vm.send("display mode 1280 720", 2)
        vm.send("display mode 800 600", 2)
        st = status(vm)
        cols, rows = (800 - 2 * B - 32) // 8, (600 - TASKBAR_H - 2 * B - T - 32) // 16
        check(st is not None and st[4:6] == (cols, rows) and st[0] + st[2] <= 800 and st[1] + st[3] <= 600 - TASKBAR_H,
              f"800x600: console {cols}x{rows}, window on the screen ({st})")
        shot2 = vm.screendump(shot)
        yb = st[1] + st[3] + S                               # the strip below the window's shadow, above the task bar
        compare(shot2[yb:600 - TASKBAR_H], wallpaper(800, 600)[yb:600 - TASKBAR_H],
                "800x600: the wallpaper was built again for the new mode (gradient and rings)")
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "no kernel faults")
    finally:
        vm.stop()
    stage2(tmpdir)
    stage3(tmpdir)
    shutil.rmtree(tmpdir, ignore_errors=True)

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
