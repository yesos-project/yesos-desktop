#!/usr/bin/env python3
"""
Surface blending and shape primitives (src/surface.c: surf_tint, surf_gradient_v,
surf_circle, surf_ring, surf_mask, surf_blit_masked), built on the host with
AddressSanitizer and UBSan (both fatal) and a small C driver. surface.c is linked
as it is, with shims for the font and yesmath.

The driver runs one case per input line on a surface surrounded by guard words
(and heap-exact mask and source buffers, so the sanitizer sees any overread) and
prints the damage reports, whether the guards survived and every pixel. The
numpy model below, written from the rules and not from the C, computes the same
and everything is compared: on a grid of positions (off the surface, negative,
I32 extremes), zero and negative sizes, alpha 0 and 255 and r 0. Non-zero exit
status on failure.
"""
import os
import random
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "core")
SURFACE_C = os.environ.get("SURFACE_C", os.path.join(ROOT, "src", "surface.c"))   # a mutant can be tested

I32_MIN, I32_MAX = -2**31, 2**31 - 1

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
#include "surface.h"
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

/* surface.c is linked as it is; these stand in for the core's font and yesmath */
const U8* font_glyph(U32 cp) { static const U8 z[16]; (void)cp; return z; }
U32 font_utf8_next(const char** s) { return (U8)*(*s)++; }
void ym_fill32(U32* d, U32 v, U64 n) { while (n--) *d++ = v; }
void ym_memcpy(void* d, const void* s, U64 n) { memmove(d, s, n); }

/* the same hash as the Python model: a pixel or a mask byte from (x, y, seed) */
static unsigned hsh(unsigned x, unsigned y, unsigned s) {
    unsigned h = x * 0x9E3779B1u + y * 0x85EBCA6Bu + s * 0xC2B2AE35u;
    h ^= h >> 15; h *= 0x2C1B3C6Du; h ^= h >> 12;
    return h;
}
static unsigned pix(int x, int y, unsigned s) { return hsh((unsigned)x, (unsigned)y, s) & 0xFFFFFFu; }
static unsigned char mbyte(int x, int y, unsigned s) {
    unsigned h = hsh((unsigned)x, (unsigned)y, s);
    unsigned sel = h & 7;
    return sel == 0 ? 0 : sel == 1 ? 255 : (unsigned char)((h >> 16) & 255);
}

#define GUARD 0xDEADBEEFu
static U32 *buf; static size_t total, lead;
static int ndmg; static int dm[8][4];
static U0 on_damage(Surface* s, I32 x, I32 y, I32 w, I32 h) {
    (void)s;
    if (ndmg < 8) { dm[ndmg][0] = x; dm[ndmg][1] = y; dm[ndmg][2] = w; dm[ndmg][3] = h; }
    ndmg++;
}

static Surface make(int w, int h, int extra, unsigned seed) {
    unsigned pitch = (unsigned)(w + extra);
    lead = 4 * (size_t)pitch + 8;
    total = lead * 2 + (size_t)pitch * (size_t)h;
    buf = malloc(total * 4);
    for (size_t i = 0; i < total; i++) buf[i] = GUARD;
    Surface s = { buf + lead, w, h, pitch, on_damage, 0 };
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) s.px[(size_t)y * pitch + x] = pix(x, y, seed);
    return s;
}

static void report(Surface* s) {
    int ok = 1;
    for (size_t i = 0; i < lead; i++) if (buf[i] != GUARD || buf[total - 1 - i] != GUARD) ok = 0;
    for (int y = 0; y < s->h; y++)
        for (unsigned x = (unsigned)s->w; x < s->pitch; x++) if (s->px[(size_t)y * s->pitch + x] != GUARD) ok = 0;
    printf("%d %d", ok, ndmg);
    for (int i = 0; i < ndmg && i < 8; i++) printf(" %d %d %d %d", dm[i][0], dm[i][1], dm[i][2], dm[i][3]);
    printf(" |");
    for (int y = 0; y < s->h; y++) for (int x = 0; x < s->w; x++) printf(" %x", (unsigned)s->px[(size_t)y * s->pitch + x]);
    printf("\n");
    free(buf);
}

int main(void) {
    char op;
    while (scanf(" %c", &op) == 1) {
        int sw, sh, ex; unsigned seed;
        if (scanf("%d %d %d %u", &sw, &sh, &ex, &seed) != 4) return 3;
        ndmg = 0;
        Surface s = make(sw, sh, ex, seed);
        if (op == 'T') {
            int x, y, w, h; unsigned rgb, a;
            if (scanf("%d %d %d %d %x %u", &x, &y, &w, &h, &rgb, &a) != 6) return 3;
            surf_tint(&s, x, y, w, h, rgb, (U8)a);
        } else if (op == 'G') {
            int x, y, w, h; unsigned t, b;
            if (scanf("%d %d %d %d %x %x", &x, &y, &w, &h, &t, &b) != 6) return 3;
            surf_gradient_v(&s, x, y, w, h, t, b);
        } else if (op == 'C') {
            int cx, cy, r; unsigned rgb;
            if (scanf("%d %d %d %x", &cx, &cy, &r, &rgb) != 4) return 3;
            surf_circle(&s, cx, cy, r, rgb);
        } else if (op == 'R') {
            int cx, cy, r; unsigned rgb, a;
            if (scanf("%d %d %d %x %u", &cx, &cy, &r, &rgb, &a) != 5) return 3;
            surf_ring(&s, cx, cy, r, rgb, (U8)a);
        } else if (op == 'M') {
            int x, y, mw, mh, mp; unsigned ms, rgb;
            if (scanf("%d %d %d %d %d %u %x", &x, &y, &mw, &mh, &mp, &ms, &rgb) != 7) return 3;
            size_t n = (mw > 0 && mh > 0) ? (size_t)(mh - 1) * mp + mw : 1;
            unsigned char* m = malloc(n);                    /* exact: the sanitizer sees an overread */
            for (size_t i = 0; i < n; i++) m[i] = mbyte((int)(i % (mp ? mp : 1)), (int)(i / (mp ? mp : 1)), ms);
            surf_mask(&s, x, y, m, mw, mh, (U32)mp, rgb);
            free(m);
        } else if (op == 'B') {
            int x, y, bw, bh, bex, mp; unsigned bseed, ms;
            if (scanf("%d %d %d %d %d %u %d %u", &x, &y, &bw, &bh, &bex, &bseed, &mp, &ms) != 8) return 3;
            unsigned bpitch = (unsigned)(bw + bex);
            size_t sn = (bw > 0 && bh > 0) ? (size_t)(bh - 1) * bpitch + bw : 1;
            U32* sp = malloc(sn * 4);
            for (size_t i = 0; i < sn; i++) sp[i] = pix((int)(i % (bpitch ? bpitch : 1)), (int)(i / (bpitch ? bpitch : 1)), bseed);
            size_t n = (bw > 0 && bh > 0) ? (size_t)(bh - 1) * mp + bw : 1;
            unsigned char* m = malloc(n);
            for (size_t i = 0; i < n; i++) m[i] = mbyte((int)(i % (mp ? mp : 1)), (int)(i / (mp ? mp : 1)), ms);
            Surface src = { sp, bw, bh, bpitch, 0, 0 };
            surf_blit_masked(&s, x, y, &src, m, (U32)mp);
            free(sp); free(m);
        } else return 4;
        report(&s);
    }
    return 0;
}
'''

failures = []


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label)
    if not cond:
        failures.append(label)


def build(d):
    drv = os.path.join(d, "driver.c")
    open(drv, "w").write(DRIVER)
    exe = os.path.join(d, "surf_host")
    subprocess.run(["clang", "-O1", "-g", "-Wall", "-Wextra", "-fno-builtin", "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all", "-I", os.path.join(CORE, "include"), "-I", os.path.join(ROOT, "include"),
                    drv, SURFACE_C, "-o", exe], check=True)
    return exe


# ---------------------------------------------------------------- the model

def hsh(x, y, s):
    """The driver's hash on numpy uint32 arrays or ints (wraps around)."""
    with np.errstate(over="ignore"):
        x = np.asarray(x, dtype=np.uint32)
        y = np.asarray(y, dtype=np.uint32)
        h = x * np.uint32(0x9E3779B1) + y * np.uint32(0x85EBCA6B) + np.uint32(s) * np.uint32(0xC2B2AE35)
        h = h ^ (h >> np.uint32(15))
        h = h * np.uint32(0x2C1B3C6D)
        h = h ^ (h >> np.uint32(12))
    return h


def pixels(w, h, seed):
    ys, xs = np.mgrid[0:h, 0:w]
    return (hsh(xs, ys, seed) & np.uint32(0xFFFFFF)).astype(np.int64)


def mask_bytes(w, h, seed):
    """The mask's bytes as a (h, w) array (the padding is never read)."""
    ys, xs = np.mgrid[0:h, 0:w]
    hh = hsh(xs, ys, seed)
    sel = hh & np.uint32(7)
    v = ((hh >> np.uint32(16)) & np.uint32(255)).astype(np.int64)
    v = np.where(sel == 0, 0, np.where(sel == 1, 255, v))
    return v


def blend(dst, src, a):
    """(src * a + dst * (255 - a) + 127) / 255 per channel; dst, src: 0x00RRGGBB, a: int or array."""
    out = 0
    for sh in (0, 8, 16):
        s = (src >> sh) & 255
        d = (dst >> sh) & 255
        out = out | (((s * a + d * (255 - a) + 127) // 255) << sh)
    return out


def clipbox(sw, sh, x0, y0, x1, y1):
    x0, y0 = max(x0, 0), max(y0, 0)
    x1, y1 = min(x1, sw), min(y1, sh)
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def tdiv(a, b):
    """C division: truncated toward zero."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def m_tint(sw, sh, surf, x, y, w, h, rgb, a):
    c = clipbox(sw, sh, x, y, x + w, y + h)
    if not c:
        return surf, []
    x0, y0, x1, y1 = c
    surf[y0:y1, x0:x1] = blend(surf[y0:y1, x0:x1], rgb, a)
    return surf, [(x0, y0, x1 - x0, y1 - y0)]


def m_gradient(sw, sh, surf, x, y, w, h, top, bottom):
    c = clipbox(sw, sh, x, y, x + w, y + h)
    if not c:
        return surf, []
    x0, y0, x1, y1 = c
    for row in range(y0, y1):
        i = row - y
        col = 0
        for sh_ in (0, 8, 16):
            t, b = (top >> sh_) & 255, (bottom >> sh_) & 255
            v = t if h == 1 else t + tdiv((b - t) * i, h - 1)
            col |= v << sh_
        surf[row, x0:x1] = col
    return surf, [(x0, y0, x1 - x0, y1 - y0)]


def circle_cover(px, py, cx, cy, r):
    """Samples inside, of 16: sample centres at (2i+1)/8 of the pixel, squared distance within r^2 (all in eighths)."""
    n = 0
    for j in range(4):
        dy = py * 8 + 2 * j + 1 - cy * 8
        for i in range(4):
            dx = px * 8 + 2 * i + 1 - cx * 8
            if dx * dx + dy * dy <= 64 * r * r:
                n += 1
    return n


def m_circle(sw, sh, surf, cx, cy, r, rgb):
    if r <= 0:
        return surf, []
    c = clipbox(sw, sh, cx - r, cy - r, cx + r, cy + r)
    if not c:
        return surf, []
    x0, y0, x1, y1 = c
    for py in range(y0, y1):
        for px in range(x0, x1):
            n = circle_cover(px, py, cx, cy, r)
            if n:
                surf[py, px] = blend(surf[py, px], rgb, n * 255 // 16)
    return surf, [(x0, y0, x1 - x0, y1 - y0)]


def ring_points(cx, cy, r):
    """Integer midpoint circle: for each step, the 8 symmetric points; a set, so each pixel once."""
    pts = set()
    x, y, d = r, 0, 1 - r
    while y <= x:
        for a, b in ((x, y), (y, x)):
            for sa in (a, -a):
                for sb in (b, -b):
                    pts.add((cx + sa, cy + sb))
        y += 1
        if d < 0:
            d += 2 * y + 1
        else:
            x -= 1
            d += 2 * (y - x) + 1
    return pts


def m_ring(sw, sh, surf, cx, cy, r, rgb, a):
    if r < 0:
        return surf, []
    inside = [(px, py) for (px, py) in ring_points(cx, cy, r) if 0 <= px < sw and 0 <= py < sh]
    for px, py in inside:
        surf[py, px] = blend(surf[py, px], rgb, a)
    if not inside:
        return surf, []
    xs = [p[0] for p in inside]
    ys = [p[1] for p in inside]
    return surf, [(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)]


def m_mask(sw, sh, surf, x, y, mw, mh, mp, mseed, rgb):
    c = clipbox(sw, sh, x, y, x + mw, y + mh)
    if not c:
        return surf, []
    x0, y0, x1, y1 = c
    m = mask_bytes(mw, mh, mseed)[y0 - y:y1 - y, x0 - x:x1 - x]
    surf[y0:y1, x0:x1] = np.where(m > 0, blend(surf[y0:y1, x0:x1], rgb, m), surf[y0:y1, x0:x1])
    return surf, [(x0, y0, x1 - x0, y1 - y0)]


def m_blit(sw, sh, surf, x, y, bw, bh, bseed, mp, mseed):
    c = clipbox(sw, sh, x, y, x + bw, y + bh)
    if not c:
        return surf, []
    x0, y0, x1, y1 = c
    src = pixels(bw, bh, bseed)[y0 - y:y1 - y, x0 - x:x1 - x]
    m = mask_bytes(bw, bh, mseed)[y0 - y:y1 - y, x0 - x:x1 - x]
    surf[y0:y1, x0:x1] = np.where(m > 0, blend(surf[y0:y1, x0:x1], src, m), surf[y0:y1, x0:x1])
    return surf, [(x0, y0, x1 - x0, y1 - y0)]


# ---------------------------------------------------------------- the cases

POS = [I32_MIN, I32_MIN + 1, -70000, -100, -21, -5, -1, 0, 1, 3, 10, 19, 20, 21, 100, 70000, I32_MAX - 1, I32_MAX]
SIZES = [I32_MIN, -1, 0, 1, 2, 3, 7, 19, 20, 21, 40, 70000, I32_MAX]
ALPHAS = [0, 1, 127, 128, 254, 255]


def pick(rng, grid, near):
    return rng.choice(grid) if rng.random() < 0.5 else rng.randint(*near)


def surf_dims(rng):
    return rng.choice([0, 1, 2, 5, 13, 20, 20, 20]), rng.choice([0, 1, 3, 11, 15, 15, 15]), rng.choice([0, 0, 1, 7]), rng.randrange(1 << 16)


def case_tint(rng):
    sw, sh, ex, seed = surf_dims(rng)
    x, y = pick(rng, POS, (-25, 30)), pick(rng, POS, (-25, 30))
    w, h = pick(rng, SIZES, (-2, 30)), pick(rng, SIZES, (-2, 30))
    rgb, a = rng.randrange(1 << 24), rng.choice(ALPHAS + [rng.randrange(256)])
    return ("T %d %d %d %d %d %d %d %d %x %d" % (sw, sh, ex, seed, x, y, w, h, rgb, a),
            lambda s: m_tint(sw, sh, s, x, y, w, h, rgb, a), (sw, sh, seed))


def case_gradient(rng):
    sw, sh, ex, seed = surf_dims(rng)
    x, y = pick(rng, POS, (-25, 30)), pick(rng, POS, (-25, 30))
    w, h = pick(rng, SIZES, (-2, 30)), pick(rng, SIZES, (-2, 30))
    top, bot = rng.randrange(1 << 24), rng.randrange(1 << 24)
    if rng.random() < 0.15:
        top, bot = (0xFF0000, 0x0000FF) if rng.random() < 0.5 else (0x000000, 0xFFFFFF)
    return ("G %d %d %d %d %d %d %d %d %x %x" % (sw, sh, ex, seed, x, y, w, h, top, bot),
            lambda s: m_gradient(sw, sh, s, x, y, w, h, top, bot), (sw, sh, seed))


def case_circle(rng):
    sw, sh, ex, seed = surf_dims(rng)
    cx, cy = pick(rng, POS, (-10, 30)), pick(rng, POS, (-10, 30))
    r = rng.choice([I32_MIN, -1, 0, 1, 2, 3, 5, 8, 13, 70000, I32_MAX]) if rng.random() < 0.4 else rng.randint(1, 25)
    rgb = rng.randrange(1 << 24)
    return ("C %d %d %d %d %d %d %d %x" % (sw, sh, ex, seed, cx, cy, r, rgb),
            lambda s: m_circle(sw, sh, s, cx, cy, r, rgb), (sw, sh, seed))


def case_ring(rng):
    sw, sh, ex, seed = surf_dims(rng)
    cx, cy = pick(rng, POS, (-10, 30)), pick(rng, POS, (-10, 30))
    r = rng.choice([I32_MIN, -1, 0, 1, 2, 3, 5, 8, 13, 30, 64]) if rng.random() < 0.4 else rng.randint(1, 30)
    rgb, a = rng.randrange(1 << 24), rng.choice(ALPHAS + [rng.randrange(256)])
    return ("R %d %d %d %d %d %d %d %x %d" % (sw, sh, ex, seed, cx, cy, r, rgb, a),
            lambda s: m_ring(sw, sh, s, cx, cy, r, rgb, a), (sw, sh, seed))


def case_mask(rng):
    sw, sh, ex, seed = surf_dims(rng)
    x, y = pick(rng, POS, (-14, 30)), pick(rng, POS, (-14, 30))
    mw, mh = rng.choice([-1, 0, 1, 2, 5, 12]), rng.choice([-1, 0, 1, 3, 12])
    mp, ms, rgb = max(mw, 0) + rng.choice([0, 0, 3]), rng.randrange(1 << 16), rng.randrange(1 << 24)
    return ("M %d %d %d %d %d %d %d %d %d %d %x" % (sw, sh, ex, seed, x, y, mw, mh, mp, ms, rgb),
            lambda s: m_mask(sw, sh, s, x, y, mw, mh, mp, ms, rgb), (sw, sh, seed))


def case_blit(rng):
    sw, sh, ex, seed = surf_dims(rng)
    x, y = pick(rng, POS, (-14, 30)), pick(rng, POS, (-14, 30))
    bw, bh = rng.choice([-1, 0, 1, 2, 5, 12]), rng.choice([-1, 0, 1, 3, 12])
    bex, bseed = rng.choice([0, 0, 2]), rng.randrange(1 << 16)
    mp, ms = max(bw, 0) + rng.choice([0, 0, 3]), rng.randrange(1 << 16)
    return ("B %d %d %d %d %d %d %d %d %d %d %d %d" % (sw, sh, ex, seed, x, y, bw, bh, bex, bseed, mp, ms),
            lambda s: m_blit(sw, sh, s, x, y, bw, bh, bseed, mp, ms), (sw, sh, seed))


def run_cases(exe, name, gen, n, seed):
    rng = random.Random(seed)
    cases = [gen(rng) for _ in range(n)]
    r = subprocess.run([exe], input=("\n".join(c[0] for c in cases) + "\n").encode(), capture_output=True)
    if r.returncode != 0:
        print(r.stderr.decode()[-1500:])
        check(False, "%s: driver exited %d (sanitizer report?)" % (name, r.returncode))
        return
    lines = r.stdout.decode().split("\n")
    bad = guard_bad = dmg_bad = 0
    first = None
    for k, (text, model, (sw, sh, seed_)) in enumerate(cases):
        head, _, body = lines[k].partition("|")
        f = [int(v) for v in head.split()]
        got = [int(v, 16) for v in body.split()]
        want_surf, want_dmg = model(pixels(sw, sh, seed_))
        if f[0] != 1:
            guard_bad += 1
        got_dmg = [tuple(f[2 + 4 * i:6 + 4 * i]) for i in range(min(f[1], 8))]
        if f[1] != len(want_dmg) or got_dmg != want_dmg:
            dmg_bad += 1
            first = first or "damage %s: got %s want %s" % (text, got_dmg, want_dmg)
        if got != [int(v) for v in want_surf.flatten()]:
            bad += 1
            first = first or "pixels differ: " + text
    if first:
        print("    first: " + first)
    check(bad == 0, "%s: %d cases, pixels equal the model" % (name, n))
    check(dmg_bad == 0, "%s: damage is the clipped rectangle, once, or nothing" % name)
    check(guard_bad == 0, "%s: nothing written outside the surface" % name)


def run_lines(exe, lines):
    r = subprocess.run([exe], input=("\n".join(lines) + "\n").encode(), capture_output=True)
    if r.returncode != 0:
        print(r.stderr.decode()[-1500:])
        return None
    out = []
    for ln in r.stdout.decode().strip().split("\n"):
        head, _, body = ln.partition("|")
        out.append(([int(v) for v in head.split()], [int(v, 16) for v in body.split()]))
    return out


def specifics(exe):
    # blend rounding, spelled out: 100 over 0 at 128/255 -> (100*128 + 127) / 255 = 50
    out = run_lines(exe, ["T 1 1 0 5 0 0 1 1 640000 128"])
    check(out is not None and out[0][1] == [blend(int(pixels(1, 1, 5)[0, 0]), 0x640000, 128)] and
          out[0][1][0] >> 16 == (100 * 128 + ((int(pixels(1, 1, 5)[0, 0]) >> 16) & 255) * 127 + 127) // 255,
          "tint: (src*a + dst*(255-a) + 127) / 255")
    # alpha 255 paints, alpha 0 leaves the pixel
    out = run_lines(exe, ["T 3 1 0 7 0 0 3 1 123456 255", "T 3 1 0 7 0 0 3 1 123456 0"])
    check(out is not None and out[0][1] == [0x123456] * 3 and out[1][1] == [int(v) for v in pixels(3, 1, 7).flatten()],
          "tint: alpha 255 paints, alpha 0 changes nothing")
    # gradient: h == 1 gives top; 3 rows black to white: 0, 127 (127.5 truncated), 255
    out = run_lines(exe, ["G 1 1 0 0 0 0 1 1 112233 ffffff", "G 1 3 0 0 0 0 1 3 000000 ffffff", "G 1 3 0 0 0 0 1 3 ffffff 000000"])
    check(out is not None and out[0][1] == [0x112233] and out[1][1] == [0, 0x7F7F7F, 0xFFFFFF] and out[2][1] == [0xFFFFFF, 0x808080, 0],
          "gradient: h == 1 is top; rows 0, h-1 are top and bottom; truncation toward zero")
    # circle: r = 2 around (2, 2) fills the 4x4 square's centre fully and leaves the corner pixels partial
    out = run_lines(exe, ["C 4 4 0 1 2 2 2 ffffff"])
    cov = [(v >> 16) & 255 for v in out[0][1]] if out else []
    base = [(int(v) >> 16) & 255 for v in pixels(4, 4, 1).flatten()]
    check(out is not None and out[0][1][1 * 4 + 1] == 0xFFFFFF and out[0][1][2 * 4 + 2] == 0xFFFFFF and cov[0] != 255 and cov[0] != base[0],
          "circle: inside pixels solid, corner pixels partly covered")
    # ring with r = 0 is the one pixel, r < 0 nothing
    out = run_lines(exe, ["R 3 3 0 1 1 1 0 ffffff 255", "R 3 3 0 1 1 1 -1 ffffff 255"])
    check(out is not None and out[0][1][4] == 0xFFFFFF and out[0][0][1] == 1 and out[1][0][1] == 0, "ring: r 0 is one pixel, r < 0 nothing")
    # a huge ring entirely off the surface, or around it, must return at once and draw nothing
    out = run_lines(exe, ["R 20 15 0 3 10 7 %d ffffff 255" % I32_MAX, "R 20 15 0 3 0 0 %d ffffff 255" % I32_MAX,
                          "R 20 15 0 3 %d 0 %d ffffff 255" % (I32_MIN, I32_MAX)])
    ok = out is not None and all(o[0][1] == 0 and o[1] == [int(v) for v in pixels(20, 15, 3).flatten()] for o in out[:2])
    check(ok, "ring: a huge radius around the surface draws nothing and returns at once")
    # a huge circle covering the whole surface fills it
    out = run_lines(exe, ["C 6 4 0 3 3 2 %d ffffff" % I32_MAX])
    check(out is not None and out[0][1] == [0xFFFFFF] * 24 and out[0][0][2:6] == [0, 0, 6, 4], "circle: a huge radius covers the surface")


def model_selfcheck():
    """The model's ring against the circle itself: within a pixel of radius r, symmetric, one pixel per cell."""
    ok = True
    for r in range(0, 200):
        pts = ring_points(0, 0, r)
        for (x, y) in pts:
            d2 = x * x + y * y
            if r and not ((r - 1) ** 2 < d2 < (r + 1) ** 2):
                ok = False
            if (y, x) not in pts or (-x, y) not in pts or (x, -y) not in pts:
                ok = False
    check(ok, "model: ring pixels lie within 1 of radius r and are 8-fold symmetric (r 0..199)")
    # and a pruned ring (surface well inside the circle) really has no ring pixel on it
    ok = True
    for r in range(1, 400, 7):
        pts = ring_points(0, 0, r)
        inner = r * 7 // 10 - 2
        if any(max(abs(x), abs(y)) < inner for (x, y) in pts):
            ok = False
    check(ok, "model: every ring pixel is at least 0.7r - 2 away along x or y (the C pruning bound)")


def main():
    with tempfile.TemporaryDirectory() as d:
        exe = build(d)
        model_selfcheck()
        specifics(exe)
        for name, gen, n in (("tint", case_tint, 2500), ("gradient", case_gradient, 2500), ("circle", case_circle, 1200),
                             ("ring", case_ring, 1500), ("mask", case_mask, 1500), ("blit_masked", case_blit, 1500)):
            run_cases(exe, name, gen, n, 20260 + len(name))
    if failures:
        print("\n%d checks failed" % len(failures))
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
