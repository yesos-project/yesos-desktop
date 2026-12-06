#!/usr/bin/env python3
"""
The widgets (phase 3): the Goldfish RTC, the sys service, the $$CLOCK$$ and $$GAUGE$$ elements, the
right-hand column of panels (include/widgets.h) and the dock's backdrop plate.

Host (ASan and UBSan, both fatal): src/dd_widget.c, surface.c and sine_q15.c linked as they are (the font
shimmed blank) draw clocks and gauges of random sizes, values, times and positions, partly off the surface,
on seeded pixels surrounded by guard words; every pixel is compared with the model below (the face, the
ticks, the hands, the ring's 4 x 4 samples and its arc from the cross products), nothing outside the
surface changes; dd_clock_hms and dd_gauge_number against their rules.

QEMU (no -icount, -smp 4, the usual disk copied):
- the whole screen at boot, pixel for pixel against test_window's model, which now draws the column (the
  clock panel and the hart panel, from the probe's texts) below the windows and the dock's plate;
- the hart panel has one gauge per hart (4), labelled H0..H3: H0 a load 0..1000, H1 (the worker) idle,
  H2 (the key hart) "reserved", H3 (a cell) idle, then "busy" while an app runs on it and idle again after;
- truth: sys.time and the clock's text are the host's UTC time within 2 s; the top bar's time badge is
  the host's HH:MM UTC; sys.uptime is the `uptime` command's; sys.ram.total is the heap's size from the
  boot line and sys.ram.used the `desktop heap` figure, in KiB; hart 0's load rises when hart 0 is kept
  busy by console commands, and is low when idle;
- repaint: with nothing changing, the clock repaints once a second and composes only its own rectangle
  (the widget counters of `doc status`; the pixels composed are the widgets' and the commands' only);
- modes: at 800x600 both panels fit and the screen is the model; at 640x400 the hart panel does not fit
  and is not shown (nothing overlaps the dock's strip).
Non-zero exit status on failure.
"""
import calendar
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "core")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))
import test_surface_host as tsh  # noqa: E402

failures = []

# include/theme.h
DEEP, CARD, RAISED, BORDER, TEXT, MUTED, ACCENT = 0x080D1A, 0x0F172A, 0x1E293B, 0x334155, 0xE2E8F0, 0x64748B, 0x38BDF8
# include/doldoc.h, include/widgets.h, include/shellbar.h
WIDGET_MIN, CLOCK_MAX, GAUGE_MAX, GAUGE_LABEL, GAUGE_W_MIN, GAUGE_TEXT_H = 24, 256, 128, 8, 64, 18
WIDGETS_W, WIDGETS_MARGIN, WIDGETS_GAP, WIDGET_ALPHA = 200, 16, 12, 200
CLOCK_D, CLOCK_PADY, GAUGE_D, HARTS_PADY, HARTS_ROW = 120, 12, 56, 10, 2
CLOCK_PADX = (WIDGETS_W - CLOCK_D) // 2
HARTS_PADX = (WIDGETS_W - (HARTS_ROW * GAUGE_W_MIN + (HARTS_ROW - 1) * 8)) // 2
TOPBAR_H, DOCK_STRIP = 28, 56
PLATE_TOP, PLATE_BOTTOM, PLATE_ALPHA, PLATE_EDGE, PLATE_HILITE, PLATE_HILITE_A = RAISED, CARD, 110, BORDER, 0xFFFFFF, 40
FRAME_R = 8


def _sine():
    src = open(os.path.join(ROOT, "src", "sine_q15.c")).read()
    vals = [int(v) for v in re.findall(r"-?\d+", src[src.index("{"):src.index("}")])]
    assert len(vals) == 1024
    return vals


SINE = _sine()


def q15(v):
    return (v + 16384) >> 15                    # Python's >> floors, as the arithmetic shift does


def sin_q(a):
    return SINE[a & 1023]


def cos_q(a):
    return SINE[(a + 256) & 1023]


# ---------------------------------------------------------------- the models (src/dd_widget.c)

def fill(surf, x, y, w, h, rgb):
    c = tsh.clipbox(surf.shape[1], surf.shape[0], x, y, x + w, y + h)
    if c:
        surf[c[1]:c[3], c[0]:c[2]] = rgb


def ray(surf, cx, cy, r0, r1, a, th, rgb):
    for t in range(r0, r1 + 1):
        fill(surf, cx + q15(t * sin_q(a)) - th // 2, cy - q15(t * cos_q(a)) - th // 2, th, th, rgb)


def clock_hms(t):
    """dd_clock_hms: "YYYY-MM-DD HH:MM:SS..." -> (h, m, s), or None."""
    t = t[:20]
    if len(t) < 19 or t[10] != " " or t[13] != ":" or t[16] != ":":
        return None
    parts = (t[11:13], t[14:16], t[17:19])
    if not all(len(p) == 2 and p.isdigit() and p.isascii() for p in parts):
        return None
    h, m, s = (int(p) for p in parts)
    return (h, m, s) if h < 24 and m < 60 and s < 60 else None


def gauge_number(t):
    """dd_gauge_number: decimal digits only, 0..1000 (more is 1000), else -1."""
    if not t or not all("0" <= c <= "9" for c in t):
        return -1
    return min(int(t), 1000)


def text_at(surf, x, y, text, color, glyph):
    if glyph is None:
        return
    for k, ch in enumerate(text):
        glyph(surf, x + 8 * k, y, ord(ch), color)


CLOCK_NUMERALS = 96


def clock_model(surf, x, y, d, text, glyph=None):
    if d < WIDGET_MIN:
        return
    sh_, sw_ = surf.shape
    cx, cy, r = x + d // 2, y + d // 2, d // 2 - 1
    tsh.m_circle(sw_, sh_, surf, cx, cy, r, BORDER)
    tsh.m_circle(sw_, sh_, surf, cx, cy, r - 2, DEEP)
    tsh.m_ring(sw_, sh_, surf, cx, cy, r - 2, RAISED, 255)
    for k in range(60):
        a = k * 256 // 15
        if k % 15 == 0:
            ray(surf, cx, cy, r - 12, r - 5, a, 2, TEXT)
        elif k % 5 == 0:
            ray(surf, cx, cy, r - 9, r - 5, a, 2, TEXT)
        elif d >= CLOCK_NUMERALS:
            ray(surf, cx, cy, r - 6, r - 5, a, 1, MUTED)
    if d >= CLOCK_NUMERALS:
        n = r - 22
        text_at(surf, cx - 8, cy - n - 8, "12", TEXT, glyph)
        text_at(surf, cx + n - 4, cy - 8, "3", TEXT, glyph)
        text_at(surf, cx - 4, cy + n - 8, "6", TEXT, glyph)
        text_at(surf, cx - n - 4, cy - 8, "9", TEXT, glyph)
        text_at(surf, cx - 12, cy - r * 3 // 10 - 12, "UTC", MUTED, glyph)
    hms = clock_hms(text)
    if hms is None:
        return
    h, m, s = hms
    ray(surf, cx, cy, -3, r * 5 // 10, ((h % 12) * 60 + m) * 1024 // 720, 3, TEXT)
    ray(surf, cx, cy, -3, r * 75 // 100, (m * 60 + s) * 1024 // 3600, 2, TEXT)
    ray(surf, cx, cy, -(r // 5), r - 8, s * 1024 // 60, 1, ACCENT)
    tsh.m_circle(sw_, sh_, surf, cx, cy, 4, TEXT)
    tsh.m_circle(sw_, sh_, surf, cx, cy, 2, ACCENT)


def gauge_cover(d, v):
    """(samples in the ring, samples in its arc) of each pixel of the d x d square, of 16."""
    th = d // 8
    a = v * 1024 // 1000 if v > 0 else 0
    ex, ey = sin_q(a), -cos_q(a)
    ro2, ri2 = 16 * d * d, 16 * (d - 2 * th) ** 2
    nt = np.zeros((d, d), np.int64)
    na = np.zeros((d, d), np.int64)
    p = np.arange(d, dtype=np.int64)
    for j in range(4):
        Y = (8 * p + 2 * j + 1 - 4 * d)[:, None]
        for i in range(4):
            X = (8 * p + 2 * i + 1 - 4 * d)[None, :]
            r2 = X * X + Y * Y
            ring = (r2 < ro2) & (r2 >= ri2)
            if v >= 1000:
                arc = np.ones_like(ring)
            elif v <= 0:
                arc = np.zeros_like(ring)
            elif a <= 512:
                arc = ((X > 0) | ((X == 0) & (Y < 0))) & (X * ey - Y * ex >= 0)
            else:
                arc = ~((X < 0) & (ex * Y - ey * X > 0))
            nt += ring
            na += ring & arc
    return nt, na


def gauge_model(surf, x, y, w, d, label, value, glyph=None):
    if d < WIDGET_MIN:
        return
    sx, sy, th = x + (w - d) // 2, y, d // 8
    v = gauge_number(value)
    nt, na = gauge_cover(d, v)
    c = tsh.clipbox(surf.shape[1], surf.shape[0], sx, sy, sx + d, sy + d)
    if c:
        x0, y0, x1, y1 = c
        blk = surf[y0:y1, x0:x1]
        t = nt[y0 - sy:y1 - sy, x0 - sx:x1 - sx] * 255 // 16
        a = na[y0 - sy:y1 - sy, x0 - sx:x1 - sx] * 255 // 16
        blk = tsh.blend(blk, RAISED, t)
        surf[y0:y1, x0:x1] = tsh.blend(blk, ACCENT, a)
    n = min(len(label[:GAUGE_LABEL]), (d - 2 * th) // 8)
    text_at(surf, sx + d // 2 - n * 4, sy + d // 2 - 8, label[:n], TEXT, glyph)
    t = f"{v // 10}%" if v >= 0 else value
    t = t[:w // 8]
    text_at(surf, x + (w - len(t) * 8) // 2, y + d + 1, t, TEXT, glyph)


def plate_model(g):
    """dock.c plate on a panel's ground g (packed, h x w)."""
    h, w = g.shape
    r = FRAME_R
    if w < 2 * r or h < 2 * r:
        return
    for i in range(h):
        c = 0
        for sh_ in (0, 8, 16):
            t, b = (PLATE_TOP >> sh_) & 255, (PLATE_BOTTOM >> sh_) & 255
            c |= (t + tsh.tdiv((b - t) * i, h - 1)) << sh_
        g[i, :] = tsh.blend(g[i, :], c, PLATE_ALPHA)
    fill(g, r, 0, w - 2 * r, 1, PLATE_EDGE)
    fill(g, r, h - 1, w - 2 * r, 1, PLATE_EDGE)
    fill(g, 0, r, 1, h - 2 * r, PLATE_EDGE)
    fill(g, w - 1, r, 1, h - 2 * r, PLATE_EDGE)
    for (vx, vy, cx, cy) in ((0, 0, r - 1, r - 1), (w - r, 0, 0, r - 1), (0, h - r, r - 1, 0), (w - r, h - r, 0, 0)):
        v = g[vy:vy + r, vx:vx + r]
        tsh.m_ring(r, r, v, cx, cy, r - 1, PLATE_EDGE, 255)
    g[1, r:w - r] = tsh.blend(g[1, r:w - r], PLATE_HILITE, PLATE_HILITE_A)


# ---------------------------------------------------------------- the column (src/widgets.c)

def harts_h(n):
    rows = (n + HARTS_ROW - 1) // HARTS_ROW
    return 2 * HARTS_PADY + 18 + rows * (GAUGE_D + GAUGE_TEXT_H)


def column(w, h, n_harts, rtc=True):
    """[(name, x, y, pw, ph)] of the panels that fit, from the rules of widgets.h."""
    out, y, x = [], TOPBAR_H + WIDGETS_MARGIN, w - WIDGETS_MARGIN - WIDGETS_W
    for name, ph, on in (("clock", CLOCK_D + 2 * CLOCK_PADY, rtc), ("harts", harts_h(n_harts), True)):
        if not on:
            continue
        if x < 0 or y + ph > h - DOCK_STRIP:
            continue
        out.append((name, x, y, WIDGETS_W, ph))
        y += ph + WIDGETS_GAP
    return out


def widgets(surf, w, h, probe):
    """The column below the windows, as the kernel painted it (texts from the probe): each panel is the
    wallpaper with THEME_CARD blended at WIDGET_ALPHA, its document, its corners cut by the frame's masks."""
    import test_window as tw
    if probe is None:
        return
    wall = tw.pack(tw.wallpaper(w, h))
    for name, x, y, pw, ph in column(w, h, probe.nharts, rtc=bool(probe.clock_on)):
        if (name == "clock" and not probe.clock_on) or (name == "harts" and not probe.harts_on):
            continue
        g = tsh.blend(wall[y:y + ph, x:x + pw].copy(), CARD, WIDGET_ALPHA)
        if name == "clock":
            clock_model(g, CLOCK_PADX, CLOCK_PADY, CLOCK_D, probe.clock, tw.put_glyph_p)
        else:
            text_at(g, HARTS_PADX, HARTS_PADY, "Harts", TEXT, tw.put_glyph_p)
            bw = max(GAUGE_D, GAUGE_W_MIN)
            for k in range(probe.nharts):
                gx = HARTS_PADX + (k % HARTS_ROW) * (bw + 8)
                gy = HARTS_PADY + 18 + (k // HARTS_ROW) * (GAUGE_D + GAUGE_TEXT_H)
                gauge_model(g, gx, gy, bw, GAUGE_D, f"H{probe.hart_id[k]}", probe.hart[k], tw.put_glyph_p)
        surf[y:y + ph, x:x + pw] = tsh.blend(surf[y:y + ph, x:x + pw], g, tw.coverage(pw, ph))


# ---------------------------------------------------------------- host

DRIVER = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define size_t dd_size_t
#define int8_t dd_int8_t
#define uint8_t dd_uint8_t
#define int16_t dd_int16_t
#define uint16_t dd_uint16_t
#define int32_t dd_int32_t
#define uint32_t dd_uint32_t
#define int64_t dd_int64_t
#define uint64_t dd_uint64_t
#define intptr_t dd_intptr_t
#define uintptr_t dd_uintptr_t
#define ptrdiff_t dd_ptrdiff_t
#include "doldoc.h"
#undef size_t
#undef int8_t
#undef uint8_t
#undef int16_t
#undef uint16_t
#undef int32_t
#undef uint32_t
#undef int64_t
#undef uint64_t
#undef intptr_t
#undef uintptr_t
#undef ptrdiff_t

const U8* font_glyph(U32 cp) { static const U8 z[16]; (void)cp; return z; }
U32 font_utf8_next(const char** s) { return (U8)*(*s)++; }
void ym_fill32(U32* d, U32 v, U64 n) { while (n--) *d++ = v; }
void ym_memcpy(void* d, const void* s, U64 n) { memmove(d, s, n); }

static unsigned hsh(unsigned x, unsigned y, unsigned s) {
    unsigned h = x * 0x9E3779B1u + y * 0x85EBCA6Bu + s * 0xC2B2AE35u;
    h ^= h >> 15; h *= 0x2C1B3C6Du; h ^= h >> 12;
    return h;
}
#define GUARD 0xDEADBEEFu

static void unq(char* s) { if (!strcmp(s, "~")) { s[0] = 0; return; } for (; *s; s++) if (*s == '_') *s = ' '; }

int main(void) {
    char op;
    while (scanf(" %c", &op) == 1) {
        if (op == 'N') {                               /* the parsers */
            char t[64]; int h = -1, m = -1, s = -1;
            if (scanf("%63s", t) != 1) return 3;
            unq(t);
            int ok = dd_clock_hms(t, &h, &m, &s);
            printf("%d %d %d %d %d\n", ok, ok ? h : -1, ok ? m : -1, ok ? s : -1, dd_gauge_number(t));
            continue;
        }
        int sw, sh, ex; unsigned seed;
        if (scanf("%d %d %d %u", &sw, &sh, &ex, &seed) != 4) return 3;
        unsigned pitch = (unsigned)(sw + ex);
        size_t lead = 4 * (size_t)pitch + 8, total = lead * 2 + (size_t)pitch * (size_t)sh;
        U32* buf = malloc(total * 4);
        for (size_t i = 0; i < total; i++) buf[i] = GUARD;
        Surface sf = { buf + lead, sw, sh, pitch, 0, 0 };
        for (int y = 0; y < sh; y++) for (int x = 0; x < sw; x++) sf.px[(size_t)y * pitch + x] = hsh((unsigned)x, (unsigned)y, seed) & 0xFFFFFFu;
        if (op == 'K') {
            int x, y, d; char t[64];
            if (scanf("%d %d %d %63s", &x, &y, &d, t) != 4) return 3;
            unq(t);
            dd_clock_draw(&sf, x, y, d, t);
        } else if (op == 'G') {
            int x, y, w, d; char l[64], v[64];
            if (scanf("%d %d %d %d %63s %63s", &x, &y, &w, &d, l, v) != 6) return 3;
            unq(l); unq(v);
            dd_gauge_draw(&sf, x, y, w, d, l, v);
        } else return 4;
        int ok = 1;
        for (size_t i = 0; i < lead; i++) if (buf[i] != GUARD || buf[total - 1 - i] != GUARD) ok = 0;
        for (int y = 0; y < sh; y++) for (unsigned x = (unsigned)sw; x < pitch; x++) if (sf.px[(size_t)y * pitch + x] != GUARD) ok = 0;
        printf("%d |", ok);
        for (int y = 0; y < sh; y++) for (int x = 0; x < sw; x++) printf(" %x", (unsigned)sf.px[(size_t)y * pitch + x]);
        printf("\n");
        free(buf);
    }
    return 0;
}
'''


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label, flush=True)
    if not cond:
        failures.append(label)
    return cond


def q(s):
    return "~" if s == "" else s.replace(" ", "_")


def host():
    print("== host: dd_widget.c against the model (ASan, UBSan)", flush=True)
    d = tempfile.mkdtemp(prefix="yesos_widgets_host_")
    try:
        drv = os.path.join(d, "driver.c")
        open(drv, "w").write(DRIVER)
        exe = os.path.join(d, "widgets_host")
        subprocess.run(["clang", "-O1", "-g", "-Wall", "-Wextra", "-fno-builtin", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-I", os.path.join(CORE, "include"), "-I", os.path.join(ROOT, "include"),
                        drv] + [os.path.join(ROOT, "src", f) for f in ("dd_widget.c", "surface.c", "sine_q15.c")] + ["-o", exe],
                       check=True)
        # the parsers
        cases = ["2026-12-06 14:03:22 UTC", "2026-12-06 23:59:59", "2026-12-06 24:00:00 UTC", "2026-12-06 12:60:00",
                 "2026-12-06 1:03:22 UTC", "no RTC", "", "0", "7", "999", "1000", "1001", "123456789012", "12a", "-5",
                 "+5", "idle", "reserved", "2026-12-06T14:03:22"]
        out = subprocess.run([exe], input="".join(f"N {q(c)}\n" for c in cases), capture_output=True, text=True, check=True).stdout.split("\n")
        bad = []
        for c, line in zip(cases, out):
            hms = clock_hms(c)
            want = f"{1 if hms else 0} {' '.join(str(v) for v in (hms or (-1, -1, -1)))} {gauge_number(c)}"
            if line.strip() != want:
                bad.append((c, line, want))
        check(not bad, f"dd_clock_hms and dd_gauge_number follow their rules on {len(cases)} texts {bad[:3]}")
        # drawings
        rng = np.random.default_rng(7)
        ops, models = [], []
        for k in range(160):
            sw, sh, ex, seed = int(rng.integers(1, 140)), int(rng.integers(1, 140)), int(rng.integers(0, 3)), int(rng.integers(1, 1 << 30))
            if k % 2 == 0:
                dd = int(rng.choice([0, 10, 24, 25, 40, 57, 96, 120, 131]))
                x, y = int(rng.integers(-60, sw)), int(rng.integers(-60, sh))
                hh, mm, ss = int(rng.integers(0, 24)), int(rng.integers(0, 60)), int(rng.integers(0, 60))
                t = f"2026-12-06 {hh:02d}:{mm:02d}:{ss:02d} UTC" if k % 10 else "no RTC"
                ops.append(f"K {sw} {sh} {ex} {seed} {x} {y} {dd} {q(t)}\n")
                models.append(("K", sw, sh, seed, (x, y, dd, t)))
            else:
                dd = int(rng.choice([0, 20, 24, 31, 56, 64, 100, 128]))
                w = max(dd, GAUGE_W_MIN)
                x, y = int(rng.integers(-60, sw)), int(rng.integers(-60, sh))
                v = str(int(rng.choice([0, 1, 5, 125, 250, 333, 499, 500, 501, 512, 750, 999, 1000, 1500])))
                if k % 7 == 0:
                    v = ["idle", "busy", "reserved", "~"][k % 4]
                v = "" if v == "~" else v
                ops.append(f"G {sw} {sh} {ex} {seed} {x} {y} {w} {dd} H{k % 8} {q(v)}\n")
                models.append(("G", sw, sh, seed, (x, y, w, dd, f"H{k % 8}", v)))
        out = subprocess.run([exe], input="".join(ops), capture_output=True, text=True, check=True).stdout.split("\n")
        bad, guards = [], 0
        for (op, sw, sh, seed, args), line in zip(models, out):
            head, _, px = line.partition("|")
            guards += head.strip() == "1"
            got = np.array([int(v, 16) for v in px.split()], np.int64).reshape(sh, sw)
            want = tsh.pixels(sw, sh, seed)
            if op == "K":
                clock_model(want, *args)
            else:
                gauge_model(want, *args)
            if not np.array_equal(got, want):
                bad.append((op, sw, sh, args, int((got != want).sum())))
        check(guards == len(models), f"no drawing writes outside its surface ({guards} of {len(models)})")
        check(not bad, f"{len(models)} clocks and gauges pixel for pixel the model {bad[:3]}")
        # the arc's ends: an empty ring at 0, full at 1000, half at 500 (the right half only)
        nt, na = gauge_cover(56, 500)
        check(na[:, 28:].sum() == nt[:, 28:].sum() and na[:, :28].sum() == 0, "model: 500 lights the right half of the ring exactly")
        nt, na = gauge_cover(56, 0)
        nt2, na2 = gauge_cover(56, 1000)
        check(na.sum() == 0 and np.array_equal(na2, nt2) and nt.sum() > 0, "model: 0 lights nothing, 1000 the whole ring")
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- QEMU

def qemu():
    import test_input as ti
    import test_window as tw
    import test_dock as tdk
    harness = ti.harness
    W, H = tw.W, tw.H
    tmpdir = tempfile.mkdtemp(prefix="yesos_widgets_")
    disk = os.path.join(tmpdir, "disk.img")
    shot = os.path.join(tmpdir, "shot.ppm")
    shutil.copyfile(harness.SRC_DISK, disk)
    vm = tdk.AudioVM(disk, 40000 + os.getpid() % 20000, os.path.join(tmpdir, "qmp.sock"))
    print("== QEMU: the column, truth, repaint, modes", flush=True)

    def svc(name):
        m = vm.send(f"svc get {name}", 0.8)
        r = re.search(r'\[SVC\] ' + re.escape(name) + r' = "([^"]*)"', vm.since(m))
        return r.group(1) if r else None

    def doc_status():
        """(pixels composed less the top bar's and dock's repaints (the time badge turns with the minute),
        widget repaints, widget pixels)."""
        m = vm.send("doc status", 1.0)
        r = re.search(r"(\d+) pixels composed, .*panels: \d+ bound, \d+ element repaints, (\d+) pixels repainted; "
                      r"widgets: (\d+) element repaints, (\d+) pixels repainted", vm.since(m))
        return (int(r.group(1)) - int(r.group(2)), int(r.group(3)), int(r.group(4))) if r else None

    def compare(got, want, label):
        diff = np.any(got != want, axis=2)
        bad = int(diff.sum())
        where = ""
        if bad:
            ys, xs = np.nonzero(diff)
            where = f" (x {xs.min()}..{xs.max()}, y {ys.min()}..{ys.max()})"
        return check(bad == 0, f"{label}: {bad} pixel(s) differ{where}")

    try:
        check(vm.wait_for("YesOS [", 90), "system boots with a display, keyboard, tablet and HD Audio")
        check("[RTC] Goldfish RTC at 0x101000" in vm.output(), "the RTC is found at 0x101000 and its time printed at boot")
        s = tw.Session(vm)
        s.point(1000, 300)
        con = tw.Win(0, tw.CON_X, tw.CON_Y, tw.COLS, tw.ROWS, tw.TITLE, closable=False)
        time.sleep(1.5)                                     # past hart 0's first whole second
        p = vm.read_probe()
        check(p is not None and p.clock_on == 1 and p.harts_on == 1, f"both panels are placed ({p and (p.clock_on, p.harts_on)})")
        check(p.nharts == 4 and p.hart_id[:4] == [0, 1, 2, 3], f"one gauge per hart that exists (-smp 4): {p.hart_id[:p.nharts]}")
        h0 = gauge_number(p.hart[0])
        check(0 <= h0 <= 1000, f"H0 is a load 0..1000 ({p.hart[0]!r})")
        check(p.hart[1:4] == ["idle", "reserved", "idle"],
              f"H1 (worker) idle, H2 (key hart) reserved with no figure, H3 (cell) idle ({p.hart[1:4]})")
        s.clear_terminal()
        con.content = s.client()
        compare(vm.screendump(shot), tw.compose(W, H, [con], 0, s.ptr), "boot: the whole screen, the column below the windows and the dock's plate")
        p = ti.PROBE
        geo = column(W, H, 4)
        check([g[0] for g in geo] == ["clock", "harts"] and geo[1][2] + geo[1][4] <= H - DOCK_STRIP,
              f"the column: clock then harts, at the right, above the dock's strip ({geo})")

        # ---- truth: time ----
        t0 = time.time()
        st = svc("sys.time")
        t1 = time.time()
        ok = st is not None and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC", st or "")
        if check(ok, f"sys.time is YYYY-MM-DD HH:MM:SS UTC ({st!r})"):
            g = calendar.timegm(time.strptime(st[:19], "%Y-%m-%d %H:%M:%S"))
            check(t0 - 2 <= g <= t1 + 2, f"sys.time is the host's UTC time within 2 s ({st}, host {time.strftime('%H:%M:%S', time.gmtime(t0))})")
        tp = time.time()
        p = vm.read_probe()
        if check(p is not None and clock_hms(p.clock) is not None, f"the clock shows a time ({p and p.clock!r})"):
            g = calendar.timegm(time.strptime(p.clock[:19], "%Y-%m-%d %H:%M:%S"))
            check(tp - 2.5 <= g <= tp + 2, f"the clock's time is the host's within 2 s (and one 100 ms poll) ({p.clock})")
            want = {time.strftime("%H:%M UTC", time.gmtime(tp + dt)) for dt in (-2, 0, 2)}
            check(p.vals[1] in want, f"the top bar's time badge is the host's HH:MM UTC ({p.vals[1]!r}, {sorted(want)})")

        # ---- truth: uptime, RAM ----
        up = svc("sys.uptime")
        m = vm.send("uptime", 1.0)
        r = re.search(r"Uptime: (\d+)\.(\d+) seconds", vm.since(m))
        if check(up is not None and r is not None and re.fullmatch(r"\d+:\d\d:\d\d", up), f"sys.uptime is H:MM:SS ({up!r})"):
            hh, mm, ss = (int(v) for v in up.split(":"))
            secs = hh * 3600 + mm * 60 + ss
            check(0 <= int(r.group(1)) - secs <= 3, f"sys.uptime is the kernel's uptime ({up} = {secs} s, uptime {r.group(1)} s)")
        size = tdk.heap_size(vm)
        tot = svc("sys.ram.total")
        check(size is not None and tot == f"{size // 1024} KiB", f"sys.ram.total is the heap's size from the boot line ({tot!r}, {size})")
        used = svc("sys.ram.used")
        m = vm.send("desktop heap", 1.0)
        r = re.search(r"desktop heap: (\d+) bytes used", vm.since(m))
        if check(used is not None and r is not None and used.endswith(" KiB"), f"sys.ram.used answers ({used!r})"):
            check(abs(int(used.split()[0]) - int(r.group(1)) // 1024) <= 64,
                  f"sys.ram.used is the heap in use in KiB ({used}, desktop heap {r.group(1)} bytes)")

        # ---- hart 0's load: idle, then kept busy ----
        time.sleep(2.2)
        idle = gauge_number(svc("sys.hart.0") or "")
        check(0 <= idle < 300, f"idle, hart 0's load is low ({idle} per mille)")
        busy = []
        for _ in range(3):
            vm.p.stdin.write(b"barrett bench\r")
            vm.p.stdin.flush()
        tb = time.time()
        while time.time() - tb < 6:
            time.sleep(0.25)
            v = vm.read_probe()
            if v is not None and v.nharts:
                busy.append(gauge_number(v.hart[0]))
        check(max(busy) >= 500, f"kept busy by console commands, hart 0's load rises ({max(busy)} per mille; samples {busy[:24]})")

        # ---- a cell hart: busy while an app runs on it ----
        before = {int(i) for i in re.findall(r"  (\d+): \"", vm.since(vm.send("window list", 1.0)))}
        vm.send("apps run COUNTER", 2.5)
        time.sleep(0.5)
        h3 = svc("sys.hart.3")
        p = vm.read_probe()
        check(h3 == "busy" and p.hart[3] == "busy", f"an app running on the cell: H3 busy ({h3!r}, gauge {p.hart[3]!r})")
        after = {int(i) for i in re.findall(r"  (\d+): \"", vm.since(vm.send("window list", 1.0)))}
        for wid in sorted(after - before):
            vm.send(f"window close {wid}", 1.5)
        time.sleep(0.6)
        h3 = svc("sys.hart.3")
        check(h3 == "idle" and vm.read_probe().hart[3] == "idle", f"the app closed: H3 idle again ({h3!r})")

        # ---- repaint: the clock once a second, its rectangle only ----
        a = doc_status()
        b = doc_status()
        c = doc_status()
        ctl = (c[0] - b[0]) - (c[2] - b[2])                 # one `doc status` and its answer, widgets aside
        tc = time.time()
        time.sleep(3.0)
        dd = doc_status()
        secs = time.time() - tc
        reps, wpx = dd[1] - c[1], dd[2] - c[2]
        clock_px, gauge_px = CLOCK_D * CLOCK_D, max(GAUGE_D, GAUGE_W_MIN) * (GAUGE_D + GAUGE_TEXT_H)
        lo, hi = int(secs) - 1, int(secs) + 2
        fits = [(k, reps - k) for k in range(lo, hi + 1) if 0 <= reps - k <= hi and k * clock_px + (reps - k) * gauge_px == wpx]
        check(bool(fits),
              f"{secs:.1f} s with nothing changing: the clock repainted once a second, its own {CLOCK_D}x{CLOCK_D} rectangle "
              f"({reps} widget repaints, {wpx} pixels = clocks of {clock_px} px and H0 gauges of {gauge_px} px: {fits})")
        # the answer's numbers may gain a digit (a glyph cell or two more of console text): 4 cells of slack
        check(abs(dd[0] - c[0] - wpx - ctl) <= 4 * 128,
              f"nothing else was composed: {dd[0] - c[0]} pixels = the widgets' {wpx} + one doc status' {ctl} "
              f"({a} {b} {c} {dd})")

        # ---- modes ----
        vm.send("display mode 800 600", 2.5)
        m = vm.send("desktop", 1.0)
        r = re.search(r"window at (-?\d+),(-?\d+), (\d+)x(\d+) pixels, (\d+)x(\d+) characters", vm.since(m))
        p = vm.read_probe()
        check(p.clock_on == 1 and p.harts_on == 1 and len(column(800, 600, 4)) == 2, "800x600: both panels fit and are shown")
        if r:
            c8 = tw.Win(0, int(r.group(1)), int(r.group(2)), int(r.group(5)), int(r.group(6)), tw.TITLE, closable=False)
            vm.send("term clear", 1)
            got = vm.screendump(shot)
            s8 = tw.Session(vm, int(r.group(5)), int(r.group(6)))
            # the console's contents are not modelled after the mode change: compare where the column is
            want = tw.compose(800, 600, [], 0, (1000, 1000))
            x0 = 800 - WIDGETS_MARGIN - WIDGETS_W
            visible = got[TOPBAR_H:600 - DOCK_STRIP, max(x0, c8.x + c8.w + 12):800]
            compare(visible, want[TOPBAR_H:600 - DOCK_STRIP, max(x0, c8.x + c8.w + 12):800],
                    "800x600: the column where no window covers it, pixel for pixel")
            del s8
        vm.send("display mode 640 400", 2.5)
        p = vm.read_probe()
        geo = column(640, 400, 4)
        check(p.clock_on == 1 and p.harts_on == 0 and [g[0] for g in geo] == ["clock"],
              f"640x400: the hart panel does not fit above the dock's strip and is not shown ({p.clock_on}, {p.harts_on}, {geo})")
        vm.send("display mode 1280 720", 2.5)
        p = vm.read_probe()
        check(p.clock_on == 1 and p.harts_on == 1, "1280x720 again: both panels are back")
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "no kernel faults")
    finally:
        vm.stop()
        shutil.rmtree(tmpdir, ignore_errors=True)


def main():
    host()
    if "--host" not in sys.argv:
        qemu()
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
