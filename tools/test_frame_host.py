#!/usr/bin/env python3
"""
Window frames (src/frame.c: wframe_init, wframe_shadow, wframe_body, wframe_contents), built on the host
with AddressSanitizer and UBSan (both fatal) and a small C driver; frame.c and surface.c are linked as
they are, with shims for Malloc, the font and yesmath.

The driver runs one case per input line on a surface surrounded by guard words and prints whether the
guards survived and every pixel. The model is test_window.py's frame model (written from the rules, with
test_surface_host's primitives), so the screens of the QEMU tests and these cases use the one rule:
  - the shadow alone: nothing written outside the surface (Review Focus 1), and outside the window's
    rectangle every pixel equals the model (inside, the body covers it);
  - the whole window, shadow, body and contents, focused or not: every pixel equals the model;
on a grid of positions round, across and far off the surface (I32 extremes included) and of window
sizes from one column. With Malloc failing, wframe_init returns FALSE, the shadow draws nothing and
the corners are square. Non-zero exit status on failure.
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
sys.path.insert(0, HERE)
import test_surface_host as tsh  # noqa: E402
import test_window as tw  # noqa: E402

FRAME_C = os.environ.get("FRAME_C", os.path.join(ROOT, "src", "frame.c"))      # a mutant can be tested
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
#include "frame.h"
#include "desktop.h"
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

/* frame.c and surface.c are linked as they are; these stand in for the core */
static int nomem;
void* Malloc(unsigned long n) { return nomem ? NULL : malloc(n); }
U0 Free(void* p) { free(p); }
const U8* font_glyph(U32 cp) { static const U8 z[16]; (void)cp; return z; }
U32 font_utf8_next(const char** s) { return (U8)*(*s)++; }
void ym_fill32(U32* d, U32 v, U64 n) { while (n--) *d++ = v; }
void ym_memcpy(void* d, const void* s, U64 n) { memmove(d, s, n); }

static unsigned hsh(unsigned x, unsigned y, unsigned s) {
    unsigned h = x * 0x9E3779B1u + y * 0x85EBCA6Bu + s * 0xC2B2AE35u;
    h ^= h >> 15; h *= 0x2C1B3C6Du; h ^= h >> 12;
    return h;
}
static unsigned pix(int x, int y, unsigned s) { return hsh((unsigned)x, (unsigned)y, s) & 0xFFFFFFu; }

#define GUARD 0xDEADBEEFu
static U32 *buf; static size_t total, lead;

static Surface make(int w, int h, int extra, unsigned seed) {
    unsigned pitch = (unsigned)(w + extra);
    lead = 4 * (size_t)pitch + 64;
    total = lead * 2 + (size_t)pitch * (size_t)h;
    buf = malloc(total * 4);
    for (size_t i = 0; i < total; i++) buf[i] = GUARD;
    Surface s = { buf + lead, w, h, pitch, 0, 0 };
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) s.px[(size_t)y * pitch + x] = pix(x, y, seed);
    return s;
}

static void report(Surface* s) {
    int ok = 1;
    for (size_t i = 0; i < lead; i++) if (buf[i] != GUARD || buf[total - 1 - i] != GUARD) ok = 0;
    for (int y = 0; y < s->h; y++)
        for (unsigned x = (unsigned)s->w; x < s->pitch; x++) if (s->px[(size_t)y * s->pitch + x] != GUARD) ok = 0;
    printf("%d |", ok);
    for (int y = 0; y < s->h; y++) for (int x = 0; x < s->w; x++) printf(" %x", (unsigned)s->px[(size_t)y * s->pitch + x]);
    printf("\n");
    free(buf);
}

int main(int argc, char** argv) {
    nomem = argc > 1 && strcmp(argv[1], "nomem") == 0;
    printf("init %d\n", (int)wframe_init());
    char op;
    while (scanf(" %c", &op) == 1) {
        int sw, sh, ex, x, y, w, h, focused; unsigned seed, cseed;
        if (scanf("%d %d %d %u %d %d %d %d %d %u", &sw, &sh, &ex, &seed, &x, &y, &w, &h, &focused, &cseed) != 10) return 3;
        Surface s = make(sw, sh, ex, seed);
        if (op == 'S' || op == 'A') wframe_shadow(&s, x, y, w, h);
        if (op == 'A' || op == 'W') {
            int cw = w - 2 * WIN_BORDER, ch = h - 2 * WIN_BORDER - WIN_TITLE_H;
            U32* cp = malloc((size_t)cw * ch * 4);              /* exact: the sanitizer sees an overread */
            for (int j = 0; j < ch; j++) for (int i = 0; i < cw; i++) cp[(size_t)j * cw + i] = pix(i, j, cseed);
            Surface c = { cp, cw, ch, (U32)cw, 0, 0 };
            wframe_body(&s, x, y, w, h, (Bool)focused);
            wframe_contents(&s, x, y, w, h, &c);
            free(cp);
        }
        report(&s);
    }
    return 0;
}
'''

failures = []


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label, flush=True)
    if not cond:
        failures.append(label)


def build(d):
    drv = os.path.join(d, "driver.c")
    open(drv, "w").write(DRIVER)
    exe = os.path.join(d, "frame_host")
    subprocess.run(["clang", "-O1", "-g", "-Wall", "-Wextra", "-fno-builtin", "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all", "-I", os.path.join(CORE, "include"), "-I", os.path.join(ROOT, "include"),
                    drv, FRAME_C, os.path.join(ROOT, "src", "surface.c"), "-o", exe], check=True)
    return exe


def model(op, sw, sh, seed, x, y, w, h, focused, cseed):
    surf = tsh.pixels(sw, sh, seed)
    if op in "SA":
        tw.m_shadow(surf, x, y, w, h)
    if op in "AW":
        tw.m_frame(surf, x, y, w, h, focused, tsh.pixels(w - 2 * tw.B, h - 2 * tw.B - tw.T, cseed))
    return surf


SIZES_W = [2 * tw.B + 8 * c for c in (1, 2, 3, 4, 6, 16)]           # one column to the minimum width
SIZES_H = [2 * tw.B + tw.T + 16 * r for r in (1, 2, 3)]


def case(rng):
    sw, sh, ex, seed = rng.randrange(1, 90), rng.randrange(1, 110), rng.choice([0, 0, 3]), rng.randrange(1 << 16)
    w, h = rng.choice(SIZES_W), rng.choice(SIZES_H)

    def pos(size, n):
        r = rng.random()
        if r < 0.08:
            return rng.choice([I32_MIN, I32_MIN + 1, -70000, 70000, I32_MAX - 200, I32_MAX])
        if r < 0.3:                                     # the shadow's edge round the surface's edges
            return rng.choice([-n - tw.S, -n - tw.S + 1, -n, -n + 1, -1, 0, 1, size - 1, size, size + tw.S - 1, size + tw.S])
        return rng.randrange(-n - tw.S - 3, size + tw.S + 3)
    x, y = pos(sw, w), pos(sh, h)
    return (rng.choice("SAW"), sw, sh, ex, seed, x, y, w, h, rng.randrange(2), rng.randrange(1 << 16))


def run(exe, cases, args=()):
    text = "\n".join("%s %d %d %d %d %d %d %d %d %d %d" % c for c in cases) + "\n"
    r = subprocess.run([exe, *args], input=text.encode(), capture_output=True)
    if r.returncode != 0:
        print(r.stderr.decode()[-2000:])
        check(False, "driver exited %d (sanitizer report?)" % r.returncode)
        return None, []
    lines = r.stdout.decode().split("\n")
    out = []
    for ln in lines[1:1 + len(cases)]:
        head, _, body = ln.partition("|")
        out.append((int(head), np.array([int(v, 16) for v in body.split()], np.int64)))
    return lines[0], out


def compare_cases(exe, cases, label, args=()):
    init, out = run(exe, cases, args)
    if init is None:
        return None
    bad = guard_bad = 0
    first = None
    for c, (ok, got) in zip(cases, out):
        op, sw, sh, ex, seed, x, y, w, h, focused, cseed = c
        want = model(op, sw, sh, seed, x, y, w, h, focused, cseed)
        got = got.reshape(sh, sw)
        if op == "S":                                   # the body covers the window's rectangle
            ys, xs = np.mgrid[0:sh, 0:sw]
            keep = ~((xs >= x) & (xs < x + w) & (ys >= y) & (ys < y + h))
            same = np.array_equal(got[keep], want[keep])
        else:
            same = np.array_equal(got, want)
        if not same:
            bad += 1
            first = first or "%s %s" % (label, c)
        if ok != 1:
            guard_bad += 1
            first = first or "guards %s %s" % (label, c)
    if first:
        print("    first: " + first)
    check(bad == 0, f"{label}: {len(cases)} cases, pixels equal the model")
    check(guard_bad == 0, f"{label}: nothing written outside the surface")
    return init


def main():
    with tempfile.TemporaryDirectory() as d:
        exe = build(d)
        rng = random.Random(20261101)
        cases = [case(rng) for _ in range(1500)]
        # a window on a screen-sized surface, partly off each edge and corner (Review Focus 1)
        for x, y in ((-30, 10), (10, -30), (60, 10), (10, 70), (-30, -30), (60, -30), (60, 70), (-30, 70), (5, 5)):
            for op in "SA":
                cases.append((op, 80, 100, 2, 7, x, y, 50, 60, 1, 9))
        init = compare_cases(exe, cases, "shadow, body and contents")
        check(init == "init 1", f"wframe_init returns TRUE when Malloc works ({init})")
        # Malloc fails: square corners, no shadow
        saved = tw.CORNER
        tw.CORNER = np.full_like(saved, 255)
        try:
            fb = [("W",) + c[1:] for c in cases[:300]]       # no shadow: the body and contents alone
            init = compare_cases(exe, fb, "with no memory: square frames", ("nomem",))
            check(init == "init 0", f"wframe_init returns FALSE when Malloc fails ({init})")
            sh_cases = [("S",) + c[1:] for c in cases[:200]]
            _, out = run(exe, sh_cases, ("nomem",))
            check(len(out) == len(sh_cases) and all(np.array_equal(o[1], tsh.pixels(c[1], c[2], c[4]).flatten()) and o[0] == 1
                                                    for c, o in zip(sh_cases, out)),
                  "with no memory: the shadow draws nothing")
        finally:
            tw.CORNER = saved
    if failures:
        print("\n%d checks failed" % len(failures))
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
