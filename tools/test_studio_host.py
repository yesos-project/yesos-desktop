#!/usr/bin/env python3
"""
The sound studio's pieces on the host (phase 4), built with AddressSanitizer and UBSan (both fatal):
src/studio.c, src/dd_studio.c, surface.c and sine_q15.c linked as they are (the font shimmed blank).

- The FFT (studio_fft) against numpy's on random inputs of every size 2..1024 (within 0.01% of full scale
  plus a few units of rounding), and against the integer model below bit for bit; known tones put their
  power in their own bin.
- studio_power (mono mix, Hann window, FFT, power) bit for bit the model; studio_edge, studio_log2 and
  studio_level against their rules; studio_bands against its rules on random spectra at 22050, 44100 and
  48000 Hz, and on known tones (a sine of f Hz lights the band that holds f, at the level its amplitude
  says: full scale ~1000, -20 dB ~667, -40 dB ~333, within 3 dB; bands above the rate's half stay 0).
- dd_spectrum_draw and dd_scope_draw (waveform and XY) of random sizes, levels, peaks and samples,
  partly off the surface, on seeded pixels surrounded by guard words: every pixel equals the model,
  nothing outside the surface changes; dd_scope_take and dd_spectrum_step against their rules.
The models here are the ones tools/test_player.py draws the player's window with.
Non-zero exit status on failure.
"""
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "core")
sys.path.insert(0, HERE)
import test_surface_host as tsh  # noqa: E402
import test_widgets as twg  # noqa: E402

failures = []

DEEP, CARD, RAISED, BORDER, TEXT, MUTED, ACCENT, RUBY, AMBER = (0x080D1A, 0x0F172A, 0x1E293B, 0x334155, 0xE2E8F0,
                                                               0x64748B, 0x38BDF8, 0xEF4444, 0xF59E0B)
N, LOG2N = 1024, 10
F_LO, F_HI, DB_RANGE = 25, 24000, 60
P0 = 3 * N * N // 32 * 32767 * 32767
SPEC_W_MIN, SPEC_H_MIN, SCOPE_MIN, SCOPE_FRAMES = 64, 48, 32, 512
BAR_FALL, PEAK_HOLD, PEAK_FALL = 80, 10, 20
EXP2 = [65536, 68438, 71468, 74632, 77936, 81386, 84990, 88752, 92682,
        96785, 101070, 105545, 110218, 115098, 120194, 125515, 131072]
LABELS = [("30", 27), ("80", 169), ("220", 317), ("550", 450), ("1k4", 586), ("4k", 739), ("11k", 886), ("22k", 987)]
sin_q, cos_q, q15, tdiv = twg.sin_q, twg.cos_q, twg.q15, tsh.tdiv


# ---------------------------------------------------------------- the analysis model (src/studio.c)

def fft_int(re, im, log2n):
    re, im = list(re), list(im)
    n = 1 << log2n
    j = 0
    for i in range(n - 1):
        if i < j:
            re[i], re[j] = re[j], re[i]
            im[i], im[j] = im[j], im[i]
        k = n >> 1
        while k <= j:
            j -= k
            k >>= 1
        j += k
    ln = 2
    while ln <= n:
        half, step = ln >> 1, 1024 // ln
        for i in range(0, n, ln):
            for jj in range(half):
                c, s = cos_q(jj * step), sin_q(jj * step)
                a, b = i + jj, i + jj + half
                tr = q15(re[b] * c + im[b] * s)
                ti = q15(im[b] * c - re[b] * s)
                re[b], im[b] = re[a] - tr, im[a] - ti
                re[a], im[a] = re[a] + tr, im[a] + ti
        ln <<= 1
    return re, im


def power_model(stereo, frames):
    re = []
    for i in range(N):
        m = tdiv(int(stereo[2 * i]) + int(stereo[2 * i + 1]), 2) if i < frames else 0
        w = (32767 - cos_q(i)) >> 1
        re.append((m * w) >> 15)
    re, im = fft_int(re, [0] * N, LOG2N)
    return [re[k] * re[k] + im[k] * im[k] for k in range(N // 2)]


def edge(k, n, sub):
    q = 2536 * k // (n * sub)
    f = q & 255
    i = f >> 4
    m = EXP2[i] + (EXP2[i + 1] - EXP2[i]) * (f & 15) // 16
    return ((F_LO << (q >> 8)) * m) >> 16


def log2q(p):
    b = p.bit_length() - 1
    f = ((p >> (b - 8)) if b >= 8 else (p << (8 - b))) & 255
    return b * 256 + f + ((f * (256 - f) * 88) >> 16)


def level(p):
    if p == 0:
        return 0
    v = 1000 + tdiv((log2q(p) - log2q(P0)) * 30103, DB_RANGE * 2560)
    return max(0, min(1000, v))


def bands_model(power, rate, bands):
    out = [0] * bands
    for b in range(bands):
        lo, hi = edge(b, bands, 1), edge(b + 1, bands, 1)
        if 2 * lo >= rate:
            continue
        k0, k1 = (lo * N + rate - 1) // rate, (hi * N + rate - 1) // rate
        k0, k1 = max(k0, 1), min(k1, N // 2)
        if k0 >= k1:
            k = (edge(2 * b + 1, bands, 2) * N * 2 + rate) // (2 * rate)
            k = min(max(k, 1), N // 2 - 1)
            s = power[k]
        else:
            s = sum(power[k0:k1])
        out[b] = level(s)
    return out


def band_bins(b, rate, bands):
    """The bins band b sums (studio_bands' rule), or [] above half the rate."""
    lo, hi = edge(b, bands, 1), edge(b + 1, bands, 1)
    if 2 * lo >= rate:
        return []
    k0, k1 = max((lo * N + rate - 1) // rate, 1), min((hi * N + rate - 1) // rate, N // 2)
    if k0 >= k1:
        return [min(max((edge(2 * b + 1, bands, 2) * N * 2 + rate) // (2 * rate), 1), N // 2 - 1)]
    return list(range(k0, k1))


def take_model(st, frames):
    t = 0
    for i in range(frames // 2 - 1):
        if st[2 * i] <= 0 and st[2 * i + 2] > 0:
            t = i + 1
            break
    n = min(frames - t, SCOPE_FRAMES)
    return list(st[2 * t:2 * t + 2 * n])


def step_model(lv, pk, hd, now):
    lv, pk, hd = list(lv), list(pk), list(hd)
    for b in range(len(lv)):
        v = now[b] if now is not None else 0
        l_ = lv[b] - BAR_FALL
        lv[b] = v if v > l_ else (l_ if l_ > 0 else 0)
        if lv[b] >= pk[b]:
            pk[b], hd[b] = lv[b], PEAK_HOLD
        elif hd[b] > 0:
            hd[b] -= 1
        else:
            pk[b] = max(pk[b] - PEAK_FALL, lv[b])
    return lv, pk, hd


# ---------------------------------------------------------------- the drawing model (src/dd_studio.c)

class View:
    """surf_view of the box (x, y, w, h) on surf, and the box's origin in it (negative when cut)."""

    def __init__(self, surf, x, y, w, h):
        sh_, sw_ = surf.shape[:2]
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, sw_), min(y + h, sh_)
        self.ok = x1 > x0 and y1 > y0
        self.v = surf[y0:y1, x0:x1] if self.ok else None
        self.ox, self.oy = min(x, 0), min(y, 0)

    def fill(self, x, y, w, h, c):
        if self.ok:
            twg.fill(self.v, x, y, w, h, c)

    def put(self, x, y, c):
        if self.ok and 0 <= x < self.v.shape[1] and 0 <= y < self.v.shape[0]:
            self.v[y, x] = c

    def line(self, x0, y0, x1, y1, c):
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx, sy = (1 if x1 >= x0 else -1), (1 if y1 >= y0 else -1)
        if dx >= dy:
            for k in range(dx + 1):
                self.put(x0 + sx * k, y0 + sy * ((2 * dy * k + dx) // (2 * dx) if dx else 0), c)
        else:
            for k in range(dy + 1):
                self.put(x0 + sx * ((2 * dx * k + dy) // (2 * dy)), y0 + sy * k, c)

    def ring(self, cx, cy, r, c):
        if r >= 0:
            for px, py in tsh.ring_points(cx, cy, r):
                self.put(px, py, c)

    def text(self, x, y, t, c, glyph):
        if self.ok and glyph is not None:
            for k, ch in enumerate(t):
                glyph(self.v, x + 8 * k, y, ord(ch), c)


def panel(v, ox, oy, w, h):
    v.fill(ox, oy, w, h, DEEP)
    v.fill(ox, oy, w, 1, BORDER)
    v.fill(ox, oy + h - 1, w, 1, BORDER)
    v.fill(ox, oy, 1, h, BORDER)
    v.fill(ox + w - 1, oy, 1, h, BORDER)


def spectrum_model(surf, x, y, w, h, bands, lv, pk, glyph=None):
    if w < SPEC_W_MIN or h < SPEC_H_MIN or not 4 <= bands <= 32:
        return
    v = View(surf, x, y, w, h)
    if not v.ok:
        return
    ox, oy = v.ox, v.oy
    panel(v, ox, oy, w, h)
    v.text(ox + 8, oy + 2, "SPECTRUM", MUTED, glyph)
    if w >= 16 + 9 * 8 + 13 * 8:
        v.text(ox + w - 8 - 13 * 8, oy + 2, "0 to -60 dBFS", MUTED, glyph)
    nseg = (h - 36) // 3
    base = oy + 18 + nseg * 3
    iw = w - 16
    cw = iw // bands
    span = cw * bands
    x0 = ox + 8 + (iw - span) // 2
    bw = cw - (3 if cw >= 12 else 1 if cw >= 4 else 0)
    for b in range(bands):
        l_ = min(max(lv[b], 0), 1000)
        p_ = min(max(pk[b], 0), 1000)
        lit, pp = (l_ * nseg + 500) // 1000, (p_ * nseg + 500) // 1000
        bx = x0 + b * cw
        for k in range(nseg):
            c = RAISED
            if k < lit:
                c = ACCENT if k * 100 < nseg * 60 else AMBER if k * 100 < nseg * 85 else RUBY
            if pp > 0 and k == pp - 1:
                c = TEXT
            v.fill(bx, base - 3 * k - 3, bw, 2, c)
    for t, pos in LABELS:
        n = len(t)
        lx = x0 + span * pos // 1000 - n * 4
        lx = min(lx, ox + w - 1 - n * 8)
        lx = max(lx, ox + 1)
        v.text(lx, base + 1, t, MUTED, glyph)


def scope_model(surf, x, y, w, h, xy, st, frames, glyph=None):
    if w < SCOPE_MIN or h < SCOPE_MIN:
        return
    v = View(surf, x, y, w, h)
    if not v.ok:
        return
    ox, oy = v.ox, v.oy
    panel(v, ox, oy, w, h)
    if xy:
        cx, cy, r = ox + w // 2, oy + h // 2, min(w, h) // 2 - 3
        v.ring(cx, cy, r, CARD)
        v.ring(cx, cy, r // 2, CARD)
        v.fill(cx, cy - r, 1, 2 * r + 1, RAISED)
        v.fill(cx - r, cy, 2 * r + 1, 1, RAISED)
        if h >= 48:
            v.text(cx + 4, oy + 2, "M", MUTED, glyph)
            v.text(ox + w - 12, cy + 2, "S", MUTED, glyph)
        if not frames:
            v.fill(cx - 1, cy - 1, 2, 2, MUTED)
            return
        for i in range(frames):
            l_, rr = int(st[2 * i]), int(st[2 * i + 1])
            v.fill(cx + tdiv((rr - l_) * r, 65536), cy - tdiv((l_ + rr) * r, 65536), 1, 1, ACCENT)
        return
    px0, pw, py0, ph = ox + 1, w - 2, oy + 18, h - 19
    v.text(ox + 8, oy + 2, "SCOPE", MUTED, glyph)
    if w >= 16 + 5 * 8 + 4 * 8:
        v.text(ox + w - 32, oy + 2, "L", ACCENT, glyph)
        v.text(ox + w - 16, oy + 2, "R", AMBER, glyph)
    if ph < 4:
        return
    mid, amp = py0 + ph // 2, ph // 2 - 1
    for i in range(1, 8):
        v.fill(px0 + pw * i // 8, py0, 1, ph, CARD)
    v.fill(px0, py0 + ph // 4, pw, 1, CARD)
    v.fill(px0, py0 + ph * 3 // 4, pw, 1, CARD)
    v.fill(px0, mid, pw, 1, RAISED)
    if frames < 2:
        v.fill(px0, mid, pw, 1, MUTED)
        return
    for ch in (1, 0):
        prev = 0
        for c in range(pw):
            i = c * (frames - 1) // (pw - 1) if pw > 1 else 0
            yv = mid - tdiv(int(st[2 * i + ch]) * amp, 32768)
            if c:
                v.line(px0 + c - 1, prev, px0 + c, yv, AMBER if ch else ACCENT)
            prev = yv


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
#include "studio.h"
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

static I16* read16(unsigned n) {
    I16* a = malloc((n ? n : 1) * sizeof(I16));
    for (unsigned i = 0; i < n; i++) { int v; if (scanf("%d", &v) != 1) exit(3); a[i] = (I16)v; }
    return a;
}

int main(void) {
    char op;
    while (scanf(" %c", &op) == 1) {
        if (op == 'F') {                                   /* FFT: log2n, then n (re, im) pairs */
            unsigned lg; if (scanf("%u", &lg) != 1) return 3;
            unsigned n = 1u << lg;
            I32* re = malloc(n * 4); I32* im = malloc(n * 4);
            for (unsigned i = 0; i < n; i++) if (scanf("%d %d", &re[i], &im[i]) != 2) return 3;
            studio_fft(re, im, lg);
            for (unsigned i = 0; i < n; i++) printf("%d %d ", re[i], im[i]);
            printf("\n"); free(re); free(im); continue;
        }
        if (op == 'P') {                                   /* power: frames, then 2 * frames samples */
            unsigned fr; if (scanf("%u", &fr) != 1) return 3;
            I16* st = read16(2 * fr);
            U64* pw = malloc(STUDIO_FFT_N / 2 * sizeof(U64));
            studio_power(st, fr, pw);
            for (unsigned k = 0; k < STUDIO_FFT_N / 2; k++) printf("%llu ", (unsigned long long)pw[k]);
            printf("\n"); free(pw); free(st); continue;
        }
        if (op == 'E') {                                   /* edge k n sub */
            unsigned k, n, sub; if (scanf("%u %u %u", &k, &n, &sub) != 3) return 3;
            printf("%u\n", studio_edge(k, n, sub)); continue;
        }
        if (op == 'L') {                                   /* log2 and level of p */
            unsigned long long p; if (scanf("%llu", &p) != 1) return 3;
            printf("%d %d\n", p ? studio_log2(p) : 0, studio_level(p)); continue;
        }
        if (op == 'B') {                                   /* bands: rate, bands, then N/2 powers */
            unsigned rate, bands; if (scanf("%u %u", &rate, &bands) != 2) return 3;
            U64* pw = malloc(STUDIO_FFT_N / 2 * sizeof(U64));
            for (unsigned k = 0; k < STUDIO_FFT_N / 2; k++) { unsigned long long v; if (scanf("%llu", &v) != 1) return 3; pw[k] = v; }
            I16 lv[STUDIO_BANDS_MAX];
            studio_bands(pw, rate, bands, lv);
            for (unsigned b = 0; b < bands && b < STUDIO_BANDS_MAX; b++) printf("%d ", lv[b]);
            printf("\n"); free(pw); continue;
        }
        if (op == 'T') {                                   /* dd_scope_take: frames, samples */
            unsigned fr; if (scanf("%u", &fr) != 1) return 3;
            I16* st = read16(2 * fr);
            I16* out = malloc(2 * DD_SCOPE_FRAMES * sizeof(I16));
            U32 n = dd_scope_take(st, fr, out);
            printf("%u", n);
            for (U32 i = 0; i < 2 * n; i++) printf(" %d", out[i]);
            printf("\n"); free(out); free(st); continue;
        }
        if (op == 'D') {                                   /* dd_spectrum_step: bands, silence?, level, peak, hold, now */
            unsigned b, sil; if (scanf("%u %u", &b, &sil) != 2) return 3;
            I16* lv = read16(b); I16* pk = read16(b); I16* hd = read16(b); I16* now = read16(b);
            dd_spectrum_step(lv, pk, hd, sil ? NULL : now, b);
            for (unsigned i = 0; i < b; i++) printf("%d %d %d ", lv[i], pk[i], hd[i]);
            printf("\n"); free(lv); free(pk); free(hd); free(now); continue;
        }
        int sw, sh, ex; unsigned seed;
        if (scanf("%d %d %d %u", &sw, &sh, &ex, &seed) != 4) return 3;
        unsigned pitch = (unsigned)(sw + ex);
        size_t lead = 4 * (size_t)pitch + 8, total = lead * 2 + (size_t)pitch * (size_t)sh;
        U32* buf = malloc(total * 4);
        for (size_t i = 0; i < total; i++) buf[i] = GUARD;
        Surface sf = { buf + lead, sw, sh, pitch, 0, 0 };
        for (int y = 0; y < sh; y++) for (int x = 0; x < sw; x++) sf.px[(size_t)y * pitch + x] = hsh((unsigned)x, (unsigned)y, seed) & 0xFFFFFFu;
        if (op == 'S') {                                   /* spectrum: x y w h bands level[] peak[] */
            int x, y, w, h; unsigned b;
            if (scanf("%d %d %d %d %u", &x, &y, &w, &h, &b) != 5) return 3;
            I16* lv = read16(b); I16* pk = read16(b);
            dd_spectrum_draw(&sf, x, y, w, h, b, lv, pk);
            free(lv); free(pk);
        } else if (op == 'W') {                            /* scope: x y w h xy frames samples */
            int x, y, w, h, xy; unsigned fr;
            if (scanf("%d %d %d %d %d %u", &x, &y, &w, &h, &xy, &fr) != 6) return 3;
            I16* st = read16(2 * fr);
            dd_scope_draw(&sf, x, y, w, h, xy ? TRUE : FALSE, fr ? st : NULL, fr);
            free(st);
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


def build(d):
    drv = os.path.join(d, "driver.c")
    open(drv, "w").write(DRIVER)
    exe = os.path.join(d, "studio_host")
    subprocess.run(["clang", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fno-builtin", "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all", "-I", os.path.join(CORE, "include"), "-I", os.path.join(ROOT, "include"),
                    drv] + [os.path.join(ROOT, "src", f) for f in ("studio.c", "dd_studio.c", "surface.c", "sine_q15.c")]
                   + ["-o", exe], check=True)
    return exe


def run(exe, text):
    return subprocess.run([exe], input=text, capture_output=True, text=True, check=True).stdout.split("\n")


def tone(f, amp, rate, n=N, phase=0.0, right=None):
    t = np.arange(n) / rate
    l_ = np.round(amp * 32767 * np.sin(2 * np.pi * f * t + phase)).astype(np.int64)
    r_ = l_ if right is None else np.round(right * 32767 * np.sin(2 * np.pi * f * t + phase)).astype(np.int64)
    return np.stack([l_, r_], axis=1).reshape(-1)


def fft_checks(exe, rng):
    ops, cases = [], []
    for lg in list(range(1, 11)) + [10] * 6:
        n = 1 << lg
        scale = 32767 if len(cases) % 3 else int(rng.integers(1, 300))
        re = rng.integers(-scale, scale + 1, n)
        im = rng.integers(-scale, scale + 1, n) if len(cases) % 2 else np.zeros(n, np.int64)
        ops.append(f"F {lg} " + " ".join(f"{a} {b}" for a, b in zip(re, im)) + "\n")
        cases.append((lg, re, im))
    out = run(exe, "".join(ops))
    worst, exact = 0.0, True
    for (lg, re, im), line in zip(cases, out):
        v = np.array([int(t) for t in line.split()]).reshape(-1, 2)
        ref = np.fft.fft(re + 1j * im)
        err = np.max(np.abs((v[:, 0] + 1j * v[:, 1]) - ref))
        worst = max(worst, err / ((1 << lg) * 32767))
        mr, mi = fft_int(re.tolist(), im.tolist(), lg)
        exact &= mr == v[:, 0].tolist() and mi == v[:, 1].tolist()
    check(worst < 1e-4, f"studio_fft against numpy at every size 2..1024: worst error {worst * 100:.5f}% of full scale (< 0.01%)")
    check(exact, f"studio_fft equals the integer model bit for bit on {len(cases)} inputs")
    # known tones: a whole number of cycles in 1024 points puts the power in that bin
    ops, ks = [], [1, 7, 64, 200, 511]
    for k in ks:
        t = np.arange(N)
        re = np.round(20000 * np.cos(2 * np.pi * k * t / N)).astype(np.int64)
        ops.append(f"F 10 " + " ".join(f"{a} 0" for a in re) + "\n")
    out = run(exe, "".join(ops))
    bad = []
    for k, line in zip(ks, out):
        v = np.array([int(t) for t in line.split()]).reshape(-1, 2)
        p = v[:, 0].astype(float) ** 2 + v[:, 1].astype(float) ** 2
        top = int(np.argmax(p[:N // 2 + 1]))
        rest = np.delete(p[:N // 2 + 1], top).max()
        if top != k or rest > p[top] * 1e-6:
            bad.append((k, top, rest / p[top]))
    check(not bad, f"a cosine of k cycles in 1024 points: all its power in bin k, the rest below -60 dB (k = {ks}) {bad}")


def analysis_checks(exe, rng):
    # studio_power
    ops, cases = [], []
    for i in range(10):
        fr = int(rng.choice([0, 1, 100, 1023, 1024, 2048]))
        st = rng.integers(-32768, 32768, 2 * fr)
        if i == 0 and fr:
            st[:] = -32768
        ops.append(f"P {fr} " + " ".join(str(v) for v in st) + "\n")
        cases.append((fr, st))
    out = run(exe, "".join(ops))
    bad = [fr for (fr, st), line in zip(cases, out) if [int(t) for t in line.split()] != power_model(st.tolist(), fr)]
    check(not bad, f"studio_power equals the model (mono mix, Hann, FFT, power) on {len(cases)} blocks, -32768 included {bad}")
    # edges, log2, level
    ks = [(k, n, s) for n in (4, 7, 24, 32) for s in (1, 2) for k in range(0, n * s + 1)]
    out = run(exe, "".join(f"E {k} {n} {s}\n" for k, n, s in ks))
    bad = [(c, line) for c, line in zip(ks, out) if int(line) != edge(*c)]
    check(not bad, f"studio_edge follows its rule at {len(ks)} points {bad[:3]}")
    check(edge(0, 24, 1) == 25 and abs(edge(24, 24, 1) - 24000) <= 50, f"the bands run from 25 Hz to 24 kHz ({edge(0, 24, 1)}, {edge(24, 24, 1)})")
    ps = [0, 1, 2, 3, 255, 256, 257, 1000, P0 // 1000000, P0 // 100, P0 // 2, P0, P0 * 2, (1 << 63) - 1, (1 << 64) - 1]
    ps += [int(v) for v in rng.integers(1, 1 << 62, 40, dtype=np.int64)]
    out = run(exe, "".join(f"L {p}\n" for p in ps))
    bad = [(p, line) for p, line in zip(ps, out) if line.split() != [str(log2q(p) if p else 0), str(level(p))]]
    check(not bad, f"studio_log2 and studio_level follow their rules on {len(ps)} powers {bad[:3]}")
    errs = [abs(log2q(p) / 256 - math.log2(p)) for p in ps if p]
    check(max(errs) < 0.02, f"studio_log2 within 0.02 of log2 (0.06 dB) ({max(errs):.4f})")
    check(level(P0) == 1000 and level(P0 // 100) in range(660, 674) and level(P0 // 10 ** 6) <= 5,
          f"levels: 0 dB {level(P0)}, -20 dB {level(P0 // 100)}, -60 dB {level(P0 // 10 ** 6)}")
    # bands on random spectra
    ops, cases = [], []
    for rate in (22050, 44100, 48000, 8000, 96000):
        for bands in (4, 7, 24, 32):
            pw = [int(v) for v in rng.integers(0, 1 << 50, N // 2, dtype=np.int64)]
            if bands == 7:
                pw = [0] * (N // 2)
            ops.append(f"B {rate} {bands} " + " ".join(str(v) for v in pw) + "\n")
            cases.append((rate, bands, pw))
    out = run(exe, "".join(ops))
    bad = [(r, b) for (r, b, pw), line in zip(cases, out) if [int(t) for t in line.split()] != bands_model(pw, r, b)]
    check(not bad, f"studio_bands follows its rules on {len(cases)} spectra at 8 000..96 000 Hz {bad[:3]}")
    # known tones through the whole pipeline
    ops, cases = [], []
    for rate in (44100, 48000, 22050):
        for f, amp in ((60, 1.0), (440, 1.0), (440, 0.1), (1000, 0.01), (3000, 0.5), (9000, 1.0), (15000, 0.1)):
            if 2 * f >= rate:
                continue
            st = tone(f, amp, rate)
            ops.append(f"P {N} " + " ".join(str(v) for v in st) + "\n")
            cases.append((rate, f, amp))
    out = run(exe, "".join(ops))
    bad = []
    for (rate, f, amp), line in zip(cases, out):
        pw = [int(t) for t in line.split()]
        lv = bands_model(pw, rate, 24)
        b = max(k for k in range(24) if edge(k, 24, 1) <= f)
        want = 1000 + 20 * math.log10(amp) * 1000 / 60
        top = int(np.argmax(lv))
        above = [lv[k] for k in range(24) if 2 * edge(k, 24, 1) >= rate]
        near = sorted(set(k for j in (b - 1, b, b + 1) if 0 <= j < 24 for k in band_bins(j, rate, 24)))
        got = level(sum(pw[k] for k in near))         # a tone's main lobe may straddle two bands
        lowest = f < 200                              # below 200 Hz a bin (43 Hz) is wider than a band
        if not (b - 1 <= top <= b + 1 or (lowest and top <= b + 1)) or abs(got - want) > 50 or any(above):
            bad.append((rate, f, amp, b, top, got, round(want)))
    check(not bad, f"{len(cases)} tones (60 Hz..15 kHz, 0 to -40 dB, at 22 050, 44 100, 48 000 Hz): the band holding f is "
                   f"the loudest (or next to it; below 200 Hz, or below it), the power of it and its neighbours at the "
                   f"tone's level within 3 dB; bands above half the rate stay 0 {bad[:3]}")


def element_checks(exe, rng):
    # dd_scope_take, dd_spectrum_step
    ops, cases = [], []
    for fr in (0, 1, 2, 5, 600, 1024):
        st = tone(441 if fr > 100 else 1, 0.5, 48000, fr, phase=float(rng.uniform(0, 6.28)), right=0.3)
        if fr == 5:
            st = np.array([3, 1, 2, 1, -1, 1, 4, 1, 5, 1])
        ops.append(f"T {fr} " + " ".join(str(v) for v in st) + "\n")
        cases.append((fr, st.tolist()))
    out = run(exe, "".join(ops))
    bad = []
    for (fr, st), line in zip(cases, out):
        v = [int(t) for t in line.split()]
        want = take_model(st, fr)
        if v[0] != len(want) // 2 or v[1:] != want:
            bad.append(fr)
    check(not bad, f"dd_scope_take: from the first rising zero crossing of L in the first half, at most 512 frames {bad}")
    ops, cases = [], []
    for i in range(40):
        b = int(rng.choice([4, 24, 32]))
        lv, pk, hd, now = (rng.integers(0, 1001, b), rng.integers(0, 1001, b), rng.integers(0, PEAK_HOLD + 1, b),
                           rng.integers(0, 1001, b))
        pk = np.maximum(pk, lv)
        sil = i % 5 == 0
        ops.append(f"D {b} {int(sil)} " + " ".join(str(v) for a in (lv, pk, hd, now) for v in a) + "\n")
        cases.append((lv.tolist(), pk.tolist(), hd.tolist(), None if sil else now.tolist()))
    out = run(exe, "".join(ops))
    bad = []
    for (lv, pk, hd, now), line in zip(cases, out):
        v = [int(t) for t in line.split()]
        ml, mp, mh = step_model(lv, pk, hd, now)
        if v != [x for t in zip(ml, mp, mh) for x in t]:
            bad.append(1)
    check(not bad, f"dd_spectrum_step: bars rise at once and fall {BAR_FALL}, peaks hold {PEAK_HOLD} frames then fall {PEAK_FALL} ({len(cases)} cases)")
    # drawings
    ops, models = [], []
    for k in range(120):
        sw, sh, ex, seed = int(rng.integers(1, 260)), int(rng.integers(1, 160)), int(rng.integers(0, 3)), int(rng.integers(1, 1 << 30))
        x, y = int(rng.integers(-80, sw)), int(rng.integers(-80, sh))
        if k % 2 == 0:
            w, h = int(rng.choice([40, 64, 100, 191, 192, 240, 300])), int(rng.choice([30, 48, 60, 96, 112, 140]))
            b = int(rng.choice([3, 4, 7, 24, 32, 33] if k % 10 == 0 else [4, 7, 12, 24, 32]))
            lv = rng.integers(-5, 1006, b)
            if k % 8 == 0:
                lv[:] = 0
            pk = np.maximum(lv, rng.integers(0, 1001, b))
            if k % 8 == 0:
                pk[:] = 0
            ops.append(f"S {sw} {sh} {ex} {seed} {x} {y} {w} {h} {b} " + " ".join(str(v) for v in np.concatenate([lv, pk])) + "\n")
            models.append(("S", sw, sh, seed, (x, y, w, h, b, lv.tolist(), pk.tolist())))
        else:
            w, h = int(rng.choice([20, 32, 33, 80, 88, 200, 488])), int(rng.choice([20, 32, 40, 48, 72, 96]))
            xy = k % 3 == 0
            fr = int(rng.choice([0, 1, 2, 3, 100, 512]))
            st = rng.integers(-32768, 32768, 2 * fr)
            if k % 7 == 0 and fr:
                st[:] = -32768
            ops.append(f"W {sw} {sh} {ex} {seed} {x} {y} {w} {h} {int(xy)} {fr} " + " ".join(str(v) for v in st) + "\n")
            models.append(("W", sw, sh, seed, (x, y, w, h, xy, st.tolist(), fr)))
    out = run(exe, "".join(ops))
    bad, guards = [], 0
    for (op, sw, sh, seed, args), line in zip(models, out):
        head, _, px = line.partition("|")
        guards += head.strip() == "1"
        got = np.array([int(v, 16) for v in px.split()], np.int64).reshape(sh, sw)
        want = tsh.pixels(sw, sh, seed)
        if op == "S":
            spectrum_model(want, *args)
        else:
            scope_model(want, *args)
        if not np.array_equal(got, want):
            bad.append((op, sw, sh, args[:5], int((got != want).sum())))
    check(guards == len(models), f"no drawing writes outside its surface ({guards} of {len(models)})")
    check(not bad, f"{len(models)} spectra and scopes (waveform and XY) pixel for pixel the model {bad[:3]}")


def main():
    print("== host: src/studio.c and src/dd_studio.c (ASan, UBSan)", flush=True)
    d = tempfile.mkdtemp(prefix="yesos_studio_host_")
    try:
        exe = build(d)
        rng = np.random.default_rng(4)
        fft_checks(exe, rng)
        analysis_checks(exe, rng)
        element_checks(exe, rng)
        src = open(os.path.join(ROOT, "src", "studio.c")).read() + open(os.path.join(ROOT, "src", "dd_studio.c")).read()
        check(not re.search(r"\b(float|double)\b", re.sub(r"//[^\n]*", "", src)), "no float or double in src/studio.c or src/dd_studio.c")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
