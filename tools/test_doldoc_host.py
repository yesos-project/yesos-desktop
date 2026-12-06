#!/usr/bin/env python3
"""
DolDoc parser and layout (src/dd_parse.c, src/dd_layout.c), built on the host with AddressSanitizer and
UBSan (both fatal) and a small C driver that supplies Malloc, Free, MemCpy and
StrCmp, counts live allocations and can fail the Nth one. The unit checks run
documents through the driver and read back the entries it prints; the fuzz
phase feeds it random bytes and mutated valid documents (and out-of-memory
injection: every allocation of every document fails in turn) and demands no sanitizer report, no leak and valid entries.
Layout and hit test: known documents, then every fuzz document at 18 widths
(0 and negative included) with the invariants checked in the driver.
Sprites and justification: dd_justify against a brute force over every set of
breaks (300 random paragraphs of up to 12 words, equal total cost, every line
fits), justified layout from the rules (spare pixels to the first gaps, last
line left-aligned, paragraph ends, fall-backs), and surf_line and dd_sprite
(surface.c is linked as it is, with shims for the font and yesmath) on
surfaces surrounded by guard words: nothing outside the surface or the row
changes, clipped drawing equals the same drawing on a larger canvas, any size,
position and id is safe. Non-zero exit status on failure.
"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "core")
DD_MAX_ENTRIES = 4096
DD_MAX_SOURCE = 256 * 1024
SVC_MAX_ITEMS = int(re.search(r"#define SVC_MAX_ITEMS\s+(\d+)", open(os.path.join(ROOT, "include", "svc.h")).read()).group(1))
KINDS = ["TEXT", "NEWLINE", "BUTTON", "LINK", "CHECK", "TREE", "SPRITE", "VALUE", "BAR", "LIST", "ERROR", "CLOCK", "GAUGE", "SPECTRUM", "SCOPE"]

DRIVER = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* types.h redefines libc's integer typedefs; give its copies other names here */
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
#include "hda.h"
#include "vfs.h"
#include "timer.h"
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

static long live, fail_at, calls;
void* Malloc(size_t n) { if (++calls == fail_at) return NULL; live++; return malloc(n ? n : 1); }
void  Free(void* p) { if (p) { live--; free(p); } }
void* MemCpy(void* d, const void* s, size_t n) { return memmove(d, s, n); }
int   StrCmp(const char* a, const char* b) { return strcmp(a, b); }

static int printable(const char* s, size_t max) {
    size_t n = 0;
    for (; s[n]; n++) if (n >= max || s[n] < 32 || s[n] > 126) return 0;
    return 1;
}

static int check(Dd* d) {
    if (!d) return 1;                              /* NULL: the caller says whether that is allowed */
    if (d->count > DD_MAX_ENTRIES || (d->count && !d->e)) return 0;
    if (!printable(d->title, DD_TITLE_MAX - 1)) return 0;
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if ((unsigned)e->kind > DD_SCOPE) return 0;
        if (!printable(e->text, DD_TEXT_MAX) || !printable(e->action, DD_ACTION_MAX - 1)) return 0;
    }
    if (d->count == DD_MAX_ENTRIES && d->e[d->count - 1].kind != DD_ERROR) return 0;
    return 1;
}

static void dump(Dd* d) {
    printf("%u\t%d\t%u\t%s\n", d->count, (int)d->justify, d->sprite, d->title);
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        printf("%d\t%u\t%u\t%d\t%d\t%d\t%d\t%d\t%s\t%s\n", (int)e->kind, e->fg, e->bg, e->num, (int)e->checked,
               (int)e->collapsed, e->w, e->h, e->text, e->action);
    }
}


static int segs_ok(Dd* d, I32 eff);

static int layout_ok(Dd* d, I32 width) {
    I32 eff = width < 8 ? 8 : width;
    dd_layout(d, width);
    if (d->height < 0) return 0;
    Bool folded = FALSE;
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if (e->kind == DD_TREE) folded = e->collapsed;
        if (e->kind != DD_TREE && folded) {
            if (e->x || e->y) return 0;
            if (e->kind != DD_SPRITE && (e->w || e->h)) return 0;
            continue;
        }
        if (e->x < 0 || e->y < 0 || e->w < 0 || e->h < 0) return 0;
        if ((long long)e->x + e->w > eff && !(e->x == 0 && e->w > eff)) return 0;   /* only a single wide element overflows */
        if ((long long)e->y + e->h > d->height) return 0;
    }
    return segs_ok(d, eff);
}

static int hits_ok(Dd* d, unsigned* rs) {
    static DdEntry snap[DD_MAX_ENTRIES];
    if (d->count) memcpy(snap, d->e, d->count * sizeof(DdEntry));
    long long maxx = 40, maxy = (long long)d->height + 40;
    for (U32 i = 0; i < d->count; i++) if ((long long)d->e[i].x + d->e[i].w + 40 > maxx) maxx = (long long)d->e[i].x + d->e[i].w + 40;
    for (int k = 0; k < 48; k++) {
        *rs = *rs * 1664525u + 1013904223u; I32 x = (I32)((*rs >> 8) % (unsigned long long)maxx) - 20;
        *rs = *rs * 1664525u + 1013904223u; I32 y = (I32)((*rs >> 8) % (unsigned long long)maxy) - 20;
        DdEntry* h = dd_hit(d, x, y);
        if (h) {
            if (h < d->e || h >= d->e + d->count) return 0;
            if (h->kind != DD_BUTTON && h->kind != DD_LINK && h->kind != DD_CHECK && h->kind != DD_TREE) return 0;
            if (x < h->x || x >= h->x + h->w || y < h->y || y >= h->y + h->h) return 0;
        }
    }
    dd_hit(d, -2147483647 - 1, 2147483647);
    dd_hit(d, 2147483647, -2147483647 - 1);
    if (d->count && memcmp(snap, d->e, d->count * sizeof(DdEntry))) return 0;   /* hit testing must not change anything */
    for (U32 i = 0; i < d->count; i++) {                                          /* a clickable box's middle hits something */
        DdEntry* e = &d->e[i];
        if (e->w > 0 && e->h > 0 && (e->kind == DD_BUTTON || e->kind == DD_LINK || e->kind == DD_CHECK || e->kind == DD_TREE)) {
            DdEntry* h = dd_hit(d, e->x + e->w / 2, e->y + e->h / 2);
            if (!h) return 0;                       /* folded entries have w = 0 and are not asked */
        }
    }
    return 1;
}

static const I32 widths[] = { -2147483647 - 1, -100, -1, 0, 1, 7, 8, 9, 15, 16, 17, 40, 80, 81, 200, 640, 5000, 2147483647 };

static int layouts_ok(Dd* d, long doc) {
    unsigned rs = 12345u + (unsigned)doc;
    for (unsigned wi = 0; wi < sizeof widths / sizeof widths[0]; wi++) {
        if (!layout_ok(d, widths[wi]) || !hits_ok(d, &rs)) { fprintf(stderr, "layout/hit, width %d, doc %ld\n", widths[wi], doc); return 0; }
        for (U32 i = 0; i < d->count; i++) {         /* fold each tree and unfold again */
            if (d->e[i].kind != DD_TREE) continue;
            if (!dd_toggle(d, &d->e[i]) || !layout_ok(d, widths[wi]) || !hits_ok(d, &rs)) { fprintf(stderr, "toggle, width %d, doc %ld\n", widths[wi], doc); return 0; }
            if (!dd_toggle(d, &d->e[i])) return 0;
        }
        layout_ok(d, widths[wi]);
    }
    return 1;
}


/* surface.c is linked as it is; these stand in for the core's font and yesmath */
const U8* font_glyph(U32 cp) { static const U8 z[16]; (void)cp; return z; }
U32 font_utf8_next(const char** s) { return (U8)*(*s)++; }
void ym_fill32(U32* d, U32 v, U64 n) { while (n--) *d++ = v; }
void ym_memcpy(void* d, const void* s, U64 n) { memmove(d, s, n); }

static void dump_segs(Dd* d) {
    for (U32 i = 0; i < d->nsegs; i++) {
        DdSeg* g = &d->segs[i];
        printf("S\t%u\t%u\t%u\t%d\t%d\n", g->entry, (unsigned)g->off, (unsigned)g->len, g->x, g->y);
    }
}

/* Every non-space run of a justified TEXT is exactly one piece, in order, inside the window and the document */
static int segs_ok(Dd* d, I32 eff) {
    U32 total = 0;
    if (!d->justify && (d->nsegs || d->segs)) return 0;
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if (!e->segn) continue;
        if (e->kind != DD_TEXT || e->seg0 + e->segn > d->nsegs) return 0;
        U32 tl = 0, pos = 0;
        while (e->text[tl]) tl++;
        for (U32 k = 0; k < e->segn; k++) {
            DdSeg* g = &d->segs[e->seg0 + k];
            U32 run = 0;
            while (pos < tl && e->text[pos] == ' ') pos++;
            while (pos + run < tl && e->text[pos + run] != ' ') run++;
            if (g->entry != i || g->off != pos || g->len != run || !run) return 0;
            if (g->x < 0 || (long long)g->x + run * 8 > eff || g->y < 0 || (long long)g->y + 16 > d->height) return 0;
            if (g->x < e->x || (long long)g->x + run * 8 > (long long)e->x + e->w || g->y < e->y || g->y + 16 > e->y + e->h) return 0;
            pos += run;
        }
        while (pos < tl && e->text[pos] == ' ') pos++;
        if (pos != tl) return 0;
        total += e->segn;
    }
    return total == d->nsegs;
}

/* ---- dd_justify ---- */
static int just_main(void) {
    int cases;
    if (scanf("%d", &cases) != 1) return 3;
    while (cases--) {
        int W, S, N;
        if (scanf("%d %d %d", &W, &S, &N) != 3) return 3;
        U16* w = malloc((N ? N : 1) * sizeof(U16));         /* exact sizes: the sanitizer sees an overrun */
        U16* le = malloc((N ? N : 1) * sizeof(U16));
        for (int i = 0; i < N; i++) { int v; if (scanf("%d", &v) != 1) return 3; w[i] = (U16)v; }
        U32 r = dd_justify(w, (U32)N, W, S, le);
        printf("%u", r);
        for (U32 k = 0; k < r; k++) printf(" %u", (unsigned)le[k]);
        printf("\n");
        free(w); free(le);
    }
    return 0;
}

/* ---- surf_line and dd_sprite on guard-word surfaces ---- */
#define GUARD 0xDEADBEEFu
typedef struct { U32* buf; size_t total, lead; Surface s; I32 w, h; U32 pitch; } GS;

static void gs_make(GS* g, I32 w, I32 h, U32 extra, U32 bg) {
    g->w = w; g->h = h; g->pitch = (U32)w + extra;
    g->lead = 4 * (size_t)g->pitch + 8;
    g->total = g->lead * 2 + (size_t)g->pitch * h;
    g->buf = malloc(g->total * 4);
    for (size_t i = 0; i < g->total; i++) g->buf[i] = GUARD;
    g->s.px = g->buf + g->lead; g->s.w = w; g->s.h = h; g->s.pitch = g->pitch; g->s.damage = 0; g->s.owner = 0;
    for (I32 y = 0; y < h; y++) for (I32 x = 0; x < w; x++) g->s.px[(size_t)y * g->pitch + x] = bg;
}
static int gs_guard_ok(GS* g) {
    for (size_t i = 0; i < g->lead; i++) if (g->buf[i] != GUARD || g->buf[g->total - 1 - i] != GUARD) return 0;
    for (I32 y = 0; y < g->h; y++)
        for (U32 x = (U32)g->w; x < g->pitch; x++) if (g->s.px[(size_t)y * g->pitch + x] != GUARD) return 0;
    return 1;
}
static void gs_free(GS* g) { free(g->buf); }
static unsigned rnd(unsigned* rs) { *rs = *rs * 1664525u + 1013904223u; return *rs >> 8; }
static int rnd_in(unsigned* rs, int lo, int hi) { return lo + (int)(rnd(rs) % (unsigned)(hi - lo + 1)); }
static void chk(const char* name, int ok) { printf("CHK\t%s\t%d\n", name, ok); }

static const int EXT[] = { -2147483647 - 1, -2147483647, -1000000, -70000, -4097, -4096, -100, -1, 0, 1, 50, 100, 4095, 4096, 70000, 1000000, 2147483646, 2147483647 };
#define NEXT (int)(sizeof EXT / sizeof EXT[0])

static int line_main(void) {
    unsigned rs = 777;
    int pix = 1, ends = 1, equiv = 1, guard = 1;
    for (int t = 0; t < 400; t++) {                                   /* what a line is */
        GS g; gs_make(&g, 200, 200, 0, 0);
        int x0 = rnd_in(&rs, 10, 189), y0 = rnd_in(&rs, 10, 189), x1 = rnd_in(&rs, 10, 189), y1 = rnd_in(&rs, 10, 189);
        if (t % 5 == 0) y1 = y0;
        if (t % 7 == 0) x1 = x0;
        surf_line(&g.s, x0, y0, x1, y1, 0xFFFFFF);
        int dx = abs(x1 - x0), dy = abs(y1 - y0), sx = x1 >= x0 ? 1 : -1, sy = y1 >= y0 ? 1 : -1, major = dx > dy ? dx : dy;
        static int perk[400]; memset(perk, 0, sizeof perk);
        int lit = 0;
        for (int y = 0; y < 200; y++) for (int x = 0; x < 200; x++) if (g.s.px[y * 200 + x] == 0xFFFFFF) {
            lit++;
            long long a = dx >= dy ? (long long)(x - x0) * sx : (long long)(y - y0) * sy;      /* steps along the longer side */
            long long m = dx >= dy ? (long long)(y - y0) * sy : (long long)(x - x0) * sx;      /* and across it */
            long long lo = dx >= dy ? dx : dy, sh = dx >= dy ? dy : dx;
            if (a < 0 || a > major) { pix = 0; continue; }
            perk[a]++;
            long long e = 2 * lo * m - 2 * sh * a;
            if (m < 0 || e > lo || e < -lo) pix = 0;                 /* within half a pixel of the true line */
        }
        if (lit != major + 1) pix = 0;
        for (int k = 0; k <= major; k++) if (perk[k] != 1) pix = 0;
        if (g.s.px[y0 * 200 + x0] != 0xFFFFFF || g.s.px[y1 * 200 + x1] != 0xFFFFFF) ends = 0;
        gs_free(&g);
    }
    chk("line_pixels", pix);
    chk("line_ends", ends);
    for (int t = 0; t < 3000; t++) {                                  /* clipped = the same line on a larger canvas, cropped */
        GS g, big;
        int W = rnd_in(&rs, 1, 70), H = rnd_in(&rs, 1, 50);
        gs_make(&g, W, H, (U32)rnd_in(&rs, 0, 5), 0x111111);
        gs_make(&big, 500, 400, 0, 0x111111);
        int OX = 200, OY = 150;
        int x0 = rnd_in(&rs, -150, 220), y0 = rnd_in(&rs, -150, 200), x1 = rnd_in(&rs, -150, 220), y1 = rnd_in(&rs, -150, 200);
        surf_line(&g.s, x0, y0, x1, y1, 0xFFFFFF);
        surf_line(&big.s, x0 + OX, y0 + OY, x1 + OX, y1 + OY, 0xFFFFFF);
        for (int y = 0; y < H; y++) for (int x = 0; x < W; x++)
            if (g.s.px[(size_t)y * g.pitch + x] != big.s.px[(size_t)(y + OY) * 500 + x + OX]) equiv = 0;
        if (!gs_guard_ok(&g)) guard = 0;
        gs_free(&g); gs_free(&big);
    }
    chk("line_clip_equals_canvas", equiv);
    chk("line_guard_words", guard);
    int far = 1;                                                       /* extreme coordinates: no hang, no stray write */
    for (int a = 0; a < NEXT; a++) for (int b = 0; b < NEXT; b++) {
        GS g; gs_make(&g, 37, 23, 3, 0);
        surf_line(&g.s, EXT[a], EXT[b], EXT[(a + 5) % NEXT], EXT[(b + 3) % NEXT], 0xFFFFFF);
        surf_line(&g.s, EXT[a], 5, EXT[b], 5, 0xFFFFFF);
        surf_line(&g.s, 7, EXT[a], 7, EXT[b], 0xFFFFFF);
        if (!gs_guard_ok(&g)) far = 0;
        gs_free(&g);
    }
    chk("line_extreme_coordinates", far);
    GS g; gs_make(&g, 20, 10, 0, 0);                                  /* across the whole range, still drawn where visible */
    surf_line(&g.s, -2147483647 - 1, 4, 2147483647, 4, 0xFFFFFF);
    int row = 1; for (int x = 0; x < 20; x++) if (g.s.px[4 * 20 + x] != 0xFFFFFF) row = 0;
    surf_line(&g.s, -2147483647 - 1, -2147483647 - 1, 2147483647, 2147483647, 0xAAAAAA);
    chk("line_spans_whole_int_range", row && g.s.px[5 * 20 + 5] == 0xAAAAAA && g.s.px[9 * 20 + 9] == 0xAAAAAA && gs_guard_ok(&g));
    gs_free(&g);
    Surface none = { 0, 0, 0, 0, 0, 0 };                               /* an empty surface */
    surf_line(&none, 0, 0, 5, 5, 1);
    chk("line_empty_surface", 1);
    return 0;
}

static int sprite_main(void) {
    unsigned rs = 4242;
    int guard = 1, equiv = 1, boxed = 1, ink = 1, nothing = 1, fgok = 1;
    static const int SZ[] = { -2147483647 - 1, -65536, -5, -1, 0, 1, 2, 3, 4, 5, 8, 12, 16, 24, 33, 40, 100, 4095, 4096, 4097, 65535, 2147483647 };
    const int NSZ = (int)(sizeof SZ / sizeof SZ[0]);
    for (int t = 0; t < 6000; t++) {                                  /* any id, size and position is safe */
        GS g; gs_make(&g, rnd_in(&rs, 1, 90), rnd_in(&rs, 1, 70), (U32)rnd_in(&rs, 0, 4), 0x222222);
        U32 id = (U32)rnd_in(&rs, 0, 16);
        int x = (t & 1) ? EXT[rnd_in(&rs, 0, NEXT - 1)] : rnd_in(&rs, -120, 120);
        int y = (t & 2) ? EXT[rnd_in(&rs, 0, NEXT - 1)] : rnd_in(&rs, -120, 120);
        int w = SZ[rnd_in(&rs, 0, NSZ - 1)], h = SZ[rnd_in(&rs, 0, NSZ - 1)];
        dd_sprite(&g.s, id, x, y, w, h, 0x00FF0000u);
        if (!gs_guard_ok(&g)) guard = 0;
        gs_free(&g);
    }
    chk("sprite_guard_words", guard);
    for (U32 id = 0; id <= 15; id++) {
        for (int t = 0; t < 120; t++) {                               /* clipped = the same sprite on a larger canvas */
            GS g, big;
            int W = rnd_in(&rs, 1, 70), H = rnd_in(&rs, 1, 60);
            gs_make(&g, W, H, (U32)rnd_in(&rs, 0, 3), 0x222222);
            gs_make(&big, 500, 400, 0, 0x222222);
            int w = rnd_in(&rs, 1, 80), h = rnd_in(&rs, 1, 80), x = rnd_in(&rs, -100, 110), y = rnd_in(&rs, -100, 100);
            dd_sprite(&g.s, id, x, y, w, h, 0x00FF0000u);
            dd_sprite(&big.s, id, x + 200, y + 150, w, h, 0x00FF0000u);
            for (int yy = 0; yy < H; yy++) for (int xx = 0; xx < W; xx++)
                if (g.s.px[(size_t)yy * g.pitch + xx] != big.s.px[(size_t)(yy + 150) * 500 + xx + 200]) equiv = 0;
            gs_free(&g); gs_free(&big);
        }
        for (int w = 1; w <= 48; w++) for (int h = 1; h <= 48; h += (w % 5 ? 7 : 1)) {   /* confined to its box, draws something */
            GS g; gs_make(&g, 120, 120, 0, 0x222222);
            dd_sprite(&g.s, id, 30, 30, w, h, 0x00FF0000u);
            int any = 0, red = 0;
            for (int yy = 0; yy < 120; yy++) for (int xx = 0; xx < 120; xx++) {
                U32 v = g.s.px[yy * 120 + xx];
                if (v != 0x222222) { any = 1; if (xx < 30 || xx >= 30 + w || yy < 30 || yy >= 30 + h) boxed = 0; }
                if (v == 0x00FF0000u) red = 1;
            }
            if (id >= 1 && id <= DD_SP_LAST && w >= 12 && h >= 12) { if (!any) ink = 0; }
            if (id >= DD_SP_CHECK_ON && id <= DD_SP_TREE_SHUT && w >= 16 && h >= 16 && !red) fgok = 0;   /* the line drawings */
            if ((id == 0 || id > DD_SP_LAST) && any) nothing = 0;
            gs_free(&g);
        }
        GS z; gs_make(&z, 50, 50, 0, 0x222222);                        /* nothing for a zero or negative side */
        dd_sprite(&z.s, id, 5, 5, 0, 20, 0xFF0000); dd_sprite(&z.s, id, 5, 5, 20, 0, 0xFF0000);
        dd_sprite(&z.s, id, 5, 5, -3, 20, 0xFF0000); dd_sprite(&z.s, id, 5, 5, 20, -3, 0xFF0000);
        for (int i = 0; i < 2500; i++) if (z.s.px[i] != 0x222222) nothing = 0;
        gs_free(&z);
    }
    chk("sprite_clipped_equals_canvas", equiv);
    chk("sprite_inside_its_box", boxed);
    chk("sprite_draws_ink", ink);
    chk("sprite_uses_fg", fgok);
    chk("sprite_unknown_id_or_empty_box_draws_nothing", nothing);
    GS e; gs_make(&e, 10, 10, 0, 0);
    Surface none = { 0, 0, 0, 0, 0, 0 };                               /* empty surface, NULL surface */
    dd_sprite(&none, DD_SP_COUNTER, 0, 0, 20, 20, 1);
    dd_sprite(NULL, DD_SP_COUNTER, 0, 0, 20, 20, 1);
    dd_sprite(&none, DD_SP_TORUS, 0, 0, 20, 20, 1);
    dd_sprite(NULL, DD_SP_TORUS, 0, 0, 20, 20, 1);
    chk("sprite_empty_or_null_surface", gs_guard_ok(&e));
    gs_free(&e);
    return 0;
}

static void dump_layout(Dd* d) {
    printf("H\t%d\n", (int)d->height);
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        printf("%d\t%d\t%d\t%d\t%d\n", (int)e->kind, e->x, e->y, e->w, e->h);
    }
    dump_segs(d);
}

/* lay W op...: parse stdin, lay out at W, run the ops (hit:x:y prints the index or -1,
   tog:i prints the result and lays out again if it says so, stale:i toggles without laying out), print the layout */
static int lay_main(int argc, char** argv) {
    char* buf = malloc(DD_MAX_SOURCE + 64);
    size_t n = fread(buf, 1, DD_MAX_SOURCE + 64, stdin);
    Dd* d = dd_parse(buf, n);
    if (!d) return 3;
    I32 width = atoi(argv[2]);
    for (int a = 3; a < argc; a++) if (!strcmp(argv[a], "oom")) { calls = 0; fail_at = 1; }   /* the layout's first allocation fails */
    dd_layout(d, width);
    fail_at = 0;
    if (!segs_ok(d, width < 8 ? 8 : width)) return 5;
    for (int a = 3; a < argc; a++) {
        int x, y, i;
        if (sscanf(argv[a], "hit:%d:%d", &x, &y) == 2) {
            DdEntry* h = dd_hit(d, x, y);
            printf("HIT\t%d\n", h ? (int)(h - d->e) : -1);
        } else if (sscanf(argv[a], "tog:%d", &i) == 1 || sscanf(argv[a], "stale:%d", &i) == 1) {
            Bool r = dd_toggle(d, &d->e[i]);
            printf("TOG\t%d\t%d\n", (int)r, (int)d->e[i].checked);
            if (r && argv[a][0] == 't') dd_layout(d, width);   /* stale: leave the old layout in place */
        }
    }
    dump_layout(d);
    dd_free(d);
    free(buf);
    return live == 0 ? 0 : 2;
}

/* svc.c is linked as it is, with shims for the console and the string functions */
#include <stdarg.h>
void kprintf(const char* fmt, ...);
long long ksnprintf(char* buf, size_t max, const char* fmt, ...);
static void fmt_fix(const char* fmt, char* out) {      /* %u and %d take 64-bit values in the kernel */
    for (; *fmt; fmt++) {
        if (*fmt == '%' && (fmt[1] == 'u' || fmt[1] == 'd')) { *out++ = '%'; *out++ = 'l'; *out++ = 'l'; *out++ = fmt[1]; fmt++; }
        else *out++ = *fmt;
    }
    *out = 0;
}
void kprintf(const char* fmt, ...) {
    char f[256]; va_list ap; fmt_fix(fmt, f); va_start(ap, fmt); vprintf(f, ap); va_end(ap);
}
long long ksnprintf(char* buf, size_t max, const char* fmt, ...) {
    char f[256]; va_list ap; fmt_fix(fmt, f); va_start(ap, fmt); int n = vsnprintf(buf, max, f, ap); va_end(ap); return n;
}
char*  StrNCpy(char* d, const char* s, size_t n) { return strncpy(d, s, n); }
size_t StrLen(const char* s) { return strlen(s); }
int    StrNCmp(const char* a, const char* b, size_t n) { return strncmp(a, b, n); }
/* the `svc` console command and its registration (svc.c since the audio services): nothing to run on the host */
void   shell_register(const void* ext) { (void)ext; }
long long shell_is_prefix(const char* prefix, const char* s) { return strncmp(s, prefix, strlen(prefix)) == 0; }

static char s_arg[64];
static void act_rec(const char* arg) { snprintf(s_arg, sizeof s_arg, "%s", arg); }
static void val_one(char* out, U32 max) { snprintf(out, max, "one"); }

// The real svc_audio.c and svc_files.c over a fake volume, clock and sound.
static const char* fv_names[200];
static U32 fv_n, fv_scans;
static U64 fv_now = 10000;
static int fa_fail, fa_paused;
static AudioDoneFn fa_done;
static U0* fa_ctx;
static HdaState fa_state;
U32 vfs_list_dir(const char* path, VFSEntry* out, U32 max) {
    (void)path; fv_scans++;
    U32 n = 0;
    for (; n < fv_n && n < max; n++) { memset(&out[n], 0, sizeof out[n]); out[n].type = VFS_TYPE_FILE; snprintf(out[n].name, sizeof out[n].name, "%s", fv_names[n]); }
    return n;
}
U64 timer_get_uptime_ms(void) { return fv_now; }
HdaState* hda_state(void) { return &fa_state; }
U0 hda_cancel(U0) {}
const char* audio_start_file(const char* path, AudioDoneFn done, U0* ctx) {
    printf("start %s %s\n", path, fa_fail ? "fail" : "ok");
    if (fa_fail) return "cannot open";
    fa_done = done; fa_ctx = ctx; fa_paused = 0;
    return NULL;
}
Bool audio_pause(Bool on) { printf("pause %d\n", (int)on); fa_paused = on; return TRUE; }
Bool audio_paused(U0) { return fa_paused; }
Bool audio_position(U32* p) { *p = 0; return TRUE; }
U32 hda_queued_frames(U0) { return 12000; }
static int fa_peeks;
I32 hda_peek(I16* out, U32 frames) { fa_peeks++; for (U32 i = 0; i < 2 * frames; i++) out[i] = (I16)i; return (I32)frames; }
Bool audio_clock(U32* heard, U32* total) { *heard = 83500; *total = 3600000; return TRUE; }
Bool audio_format(char* out, U32 max) { snprintf(out, max, "44100 Hz 16-bit mono"); return TRUE; }
static void audio_val(const char* n) {
    char v[80] = ""; svc_find(n)->value(v, sizeof v); printf("%s=[%s]\n", n, v);
}
static int audio_main(void) {
    static const char* abc[] = { "A.WAV", "B.WAV", "C.WAV" };
    static char many[140][12];
    char row[80];
    fa_state.ready = TRUE;
    svc_audio_register();
    svc_files_register();
    const SvcItem* music = svc_find("files.music");
    memcpy(fv_names, abc, sizeof abc); fv_n = 3;
    // every track fails: one pass, stopped, and nothing more at the polls
    fa_fail = 1;
    svc_act("audio.play", "0");
    for (int i = 0; i < 5; i++) svc_audio_poll();
    audio_val("audio.state");
    {   // stopped: the studio's values and source say so
        const SvcSource* src = svc_source_find("audio.peek");
        I16 buf[8]; U32 rate = 0;
        audio_val("audio.time"); audio_val("audio.format"); audio_val("audio.ring"); audio_val("audio.underruns");
        printf("peek_found %d stopped %d peeks %d\n", src != NULL, src ? (int)src->peek(buf, 4, &rate) : -9, fa_peeks);
    }
    printf("mark allfail\n");
    // a track ends, and Play on another row comes before the poll: that end is not acted on
    fa_fail = 0;
    svc_act("audio.play", "0");
    fa_done("", 0, FALSE, fa_ctx);
    svc_act("audio.play", "2");
    svc_audio_poll();
    audio_val("audio.title");
    printf("mark advance\n");
    // Play on the paused track resumes; another row plays; the same row with another file there plays it
    svc_act("audio.play", "1");
    svc_act("audio.pause", "");
    {   // paused: no samples
        I16 buf[8]; U32 rate = 0;
        printf("paused_peek %d\n", (int)svc_source_find("audio.peek")->peek(buf, 4, &rate));
    }
    svc_act("audio.play", "1");
    audio_val("audio.state");
    {   // playing: the values from the sound, and the ring's frames
        I16 buf[8] = { 0 }; U32 rate = 0;
        fa_state.running = TRUE; fa_state.rate = 48000; fa_state.underruns = 3;
        audio_val("audio.time"); audio_val("audio.format"); audio_val("audio.ring"); audio_val("audio.underruns");
        I32 n = svc_source_find("audio.peek")->peek(buf, 4, &rate);
        printf("playing_peek %d rate %u last %d\n", (int)n, rate, buf[7]);
        fa_state.running = FALSE;
    }
    printf("mark resume\n");
    svc_act("audio.pause", "");
    svc_act("audio.play", "0");
    audio_val("audio.title");
    printf("mark other\n");
    svc_act("audio.pause", "");
    static const char* moved[] = { "0.WAV", "A.WAV", "B.WAV", "C.WAV" };
    memcpy(fv_names, moved, sizeof moved); fv_n = 4;
    svc_act("audio.play", "0");                 // row 0 is now 0.WAV, not the paused A.WAV
    audio_val("audio.title");
    printf("mark moved\n");
    // the listing is read again at row 0 only, once it is 2 s old
    music->list(0, row, sizeof row);
    fv_scans = 0;
    fv_now += 3000;
    music->list(1, row, sizeof row);
    printf("scans_row1 %u\n", fv_scans);
    music->list(0, row, sizeof row);
    printf("scans_row0 %u\n", fv_scans);
    // more entries than are looked at: one console line, however many scans
    for (int i = 0; i < 140; i++) { snprintf(many[i], 12, "M%03d.WAV", i); fv_names[i] = many[i]; }
    fv_n = 140;
    printf("mark cut\n");
    for (int i = 0; i < 3; i++) svc_files_music_scan();
    fv_n = 3;
    svc_files_music_scan();
    return 0;
}

static int svc_main(void) {
    static SvcItem t[SVC_MAX_ITEMS + 8];
    static char names[SVC_MAX_ITEMS + 8][8];
    for (int i = 0; i < SVC_MAX_ITEMS + 8; i++) { snprintf(names[i], 8, "i%d", i); t[i] = (SvcItem){ names[i], val_one, NULL, NULL }; }
    t[SVC_MAX_ITEMS - 2] = (SvcItem){ "act", NULL, NULL, act_rec };
    SvcItem bad[2] = { { "a", NULL, NULL, NULL }, { "", NULL, NULL, NULL } };
    printf("badname %d find_a %d\n", (int)svc_register(bad, 2), svc_find("a") != NULL);
    printf("empty %d null %d\n", (int)svc_register(t, 0), (int)svc_register(NULL, 3));
    char last[8], next[8];
    snprintf(last, 8, "i%d", SVC_MAX_ITEMS - 1); snprintf(next, 8, "i%d", SVC_MAX_ITEMS);
    printf("fill %d\n", (int)svc_register(t, SVC_MAX_ITEMS - 2));
    printf("three %d find_act %d\n", (int)svc_register(t + SVC_MAX_ITEMS - 2, 3), svc_find("act") != NULL);
    printf("two %d find_last %d find_next %d\n", (int)svc_register(t + SVC_MAX_ITEMS - 2, 2), svc_find(last) != NULL, svc_find(next) != NULL);
    printf("one_more %d\n", (int)svc_register(t + SVC_MAX_ITEMS, 1));
    printf("find_none %d find_null %d\n", svc_find("zz") != NULL, svc_find(NULL) != NULL);
    printf("act_unknown %d noact %d\n", (int)svc_act("zz", "1"), (int)svc_act("i3", "1"));
    printf("act %d", (int)svc_act("act", "7")); printf(" arg=[%s]", s_arg);
    printf(" act_null %d", (int)svc_act("act", NULL)); printf(" arg=[%s]\n", s_arg);
    for (int i = 0; i < 16; i++) { char c[64]; snprintf(c, sizeof c, "n%d v%d", i, i); svc_doc_set(c); }
    svc_doc_set("n99 full");
    svc_doc_set("n3   spaced  out ");
    char big[128]; memset(big, 'a', 41); big[41] = 0; strcat(big, " v"); svc_doc_set(big);
    memset(big, 'v', 64); big[64] = 0; char c2[128]; snprintf(c2, sizeof c2, "n1 %s", big); svc_doc_set(c2);
    svc_doc_set(""); svc_doc_set("   ");
    svc_doc_set("n4");
    char v[80];
    const SvcItem* it = svc_find("shell.n3"); v[0] = 0; if (it) it->value(v, sizeof v);
    printf("n3=[%s] n1_unchanged=", v);
    it = svc_find("shell.n1"); v[0] = 0; if (it) it->value(v, sizeof v);
    printf("[%s] n4=", v);
    it = svc_find("shell.n4"); v[0] = 0; if (it) it->value(v, 2);
    printf("[%s] n99=%d\n", v, svc_find("shell.n99") != NULL);
    it = svc_find("shell.n7"); v[0] = 0; if (it) it->value(v, 2);
    printf("n7_in_2_bytes=[%s]\n", v);
    return 0;
}

/* "pure": one line of stdin per call; "bar<TAB>text" or "act<TAB>text" */
static int pure_main(void) {
    char line[1024];
    while (fgets(line, sizeof line, stdin)) {
        size_t n = strlen(line);
        if (n && line[n - 1] == '\n') line[--n] = 0;
        char* tab = strchr(line, '\t');
        if (!tab) return 5;
        *tab++ = 0;
        if (!strcmp(line, "bar")) printf("%d\n", (int)dd_bar_value(tab));
        else {
            char name[16], arg[16];
            Bool ok = dd_split_action(tab, name, sizeof name, arg, sizeof arg);
            printf("%d\t%s\t%s\n", (int)ok, name, arg);
        }
    }
    return 0;
}

/* one tag body per line: dd_app_line's verdict, title and sprite */
static int app_main(void) {
    char line[512];
    while (fgets(line, sizeof line, stdin)) {
        size_t n = strlen(line);
        if (n && line[n - 1] == '\n') line[--n] = 0;
        char t[DD_TITLE_MAX];
        I32 sp = -1;
        Bool ok = dd_app_line(line, n, t, sizeof t, &sp);
        printf("%d\t%s\t%d\n", (int)ok, ok ? t : "", ok ? (int)sp : -1);
    }
    return 0;
}

/* icon id W H x y w h: dd_sprite on a W x H canvas of 0x123456, fg 0xE2E8F0; the pixels in hex */
static int icon_main(char** argv) {
    int id = atoi(argv[2]), W = atoi(argv[3]), H = atoi(argv[4]);
    U32* px = malloc((size_t)W * H * 4);
    for (int i = 0; i < W * H; i++) px[i] = 0x123456;
    Surface s = { px, W, H, (U32)W, 0, 0 };
    dd_sprite(&s, (U32)id, atoi(argv[5]), atoi(argv[6]), atoi(argv[7]), atoi(argv[8]), 0xE2E8F0);
    for (int i = 0; i < W * H; i++) printf("%06x\n", px[i]);
    free(px);
    return 0;
}

int main(int argc, char** argv) {
    if (argc > 8 && !strcmp(argv[1], "icon")) return icon_main(argv);
    if (argc > 1 && !strcmp(argv[1], "pure")) return pure_main();
    if (argc > 1 && !strcmp(argv[1], "app")) return app_main();
    if (argc > 1 && !strcmp(argv[1], "svc")) return svc_main();
    if (argc > 1 && !strcmp(argv[1], "audio")) return audio_main();
    if (argc > 2 && !strcmp(argv[1], "lay")) return lay_main(argc, argv);
    if (argc > 1 && !strcmp(argv[1], "just")) return just_main();
    if (argc > 1 && !strcmp(argv[1], "line")) return line_main();
    if (argc > 1 && !strcmp(argv[1], "sprite")) return sprite_main();
    int fuzz = argc > 1 && !strcmp(argv[1], "fuzz");
    if (!fuzz) {                                   /* one document on stdin: print it */
        char* buf = malloc(DD_MAX_SOURCE + 64);
        size_t n = fread(buf, 1, DD_MAX_SOURCE + 64, stdin);
        Dd* d = dd_parse(buf, n);
        if (!d) { printf("NULL\n"); free(buf); return 0; }
        if (!check(d)) { printf("INVALID\n"); return 1; }
        dump(d);
        dd_free(d);
        free(buf);
        return live == 0 ? 0 : 2;
    }
    long docs = 0;                                 /* records: u32 length, bytes */
    for (;;) {
        unsigned int len;
        if (fread(&len, 4, 1, stdin) != 1) break;
        char* buf = malloc(len ? len : 1);
        if (fread(buf, 1, len, stdin) != len) return 3;
        fail_at = 0; calls = 0;                    /* once clean, counting the allocations */
        Dd* d0 = dd_parse(buf, len);
        long total = calls;
        if (!check(d0) || (!d0 && len <= DD_MAX_SOURCE)) { fprintf(stderr, "bad result, doc %ld\n", docs); return 1; }
        if (d0 && !layouts_ok(d0, docs)) return 4;
        dd_free(d0);
        if (live) { fprintf(stderr, "leak %ld, doc %ld\n", live, docs); return 2; }
        for (long fa = 1; fa <= total; fa++) {     /* then fail each allocation in turn */
            fail_at = fa; calls = 0;
            Dd* d = dd_parse(buf, len);
            if (d || !check(d)) { fprintf(stderr, "failed allocation %ld not reported, doc %ld\n", fa, docs); return 1; }
            if (live) { fprintf(stderr, "leak %ld after failed allocation %ld, doc %ld\n", live, fa, docs); return 2; }
        }
        fail_at = 0;
        free(buf);
        docs++;
    }
    printf("FUZZ %ld\n", docs);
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
    exe = os.path.join(d, "dd_host")
    subprocess.run(["clang", "-O1", "-g", "-Wall", "-Wextra", "-fno-builtin", "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all", "-I", os.path.join(CORE, "include"), "-I", os.path.join(ROOT, "include"),
                    drv] + [os.path.join(ROOT, "src", f) for f in ("dd_parse.c", "dd_layout.c", "dd_justify.c", "dd_sprite.c", "dd_icons.c", "surface.c", "svc.c", "svc_audio.c", "svc_files.c")] + ["-o", exe], check=True)
    return exe


class Entry:
    def __init__(self, f):
        self.kind = KINDS[int(f[0])]
        self.fg, self.bg, self.num = int(f[1]), int(f[2]), int(f[3])
        self.checked, self.collapsed = bool(int(f[4])), bool(int(f[5]))
        self.w, self.h = int(f[6]), int(f[7])
        self.text, self.action = f[8], f[9]


class Doc:
    def __init__(self, count, justify, sprite, title, entries):
        self.count, self.justify, self.sprite, self.title, self.entries = count, justify, sprite, title, entries


def parse(src):
    data = src if isinstance(src, bytes) else src.encode()
    r = subprocess.run([EXE], input=data, capture_output=True)
    out = r.stdout.decode().split("\n")
    if r.returncode != 0 or out[0] in ("NULL", "INVALID"):
        raise RuntimeError(f"driver exit {r.returncode}: {out[0]} {r.stderr.decode()[:300]}")
    h = out[0].split("\t")
    return Doc(int(h[0]), bool(int(h[1])), int(h[2]), h[3] if len(h) > 3 else "",
               [Entry((l.split("\t") + [""])[:10]) for l in out[1:1 + int(h[0])]])


def kinds(src):
    return [e.kind for e in parse(src).entries]


def entry(src):
    return parse(src).entries[0]


class Lay:
    def __init__(self, height, rows, ops, segs=()):
        self.height, self.rows, self.ops, self.segs = height, rows, ops, list(segs)


def layout(src, width, *ops):
    """Lay out src at width, run ops ('hit:x:y', 'tog:i'); returns Lay with .rows [(kind,x,y,w,h)], .ops [str]."""
    data = src if isinstance(src, bytes) else src.encode()
    r = subprocess.run([EXE, "lay", str(width), *ops], input=data, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"driver exit {r.returncode}: {r.stderr.decode()[:300]}")
    lines = r.stdout.decode().split("\n")
    got = [l.split("\t") for l in lines if l]
    ops_out = [l[1:] for l in got if l[0] in ("HIT", "TOG")]
    h = [l for l in got if l[0] == "H"][0]
    rows = [(KINDS[int(l[0])],) + tuple(int(v) for v in l[1:]) for l in got if l[0] not in ("H", "HIT", "TOG", "S")]
    segs = [tuple(int(v) for v in l[1:]) for l in got if l[0] == "S"]
    return Lay(int(h[1]), rows, ops_out, segs)


def pure(*calls):
    """dd_bar_value ('bar', text) and dd_split_action ('act', text) one line each; returns the output lines."""
    r = subprocess.run([EXE, "pure"], input="".join(f"{k}\t{t}\n" for k, t in calls).encode(), capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"driver exit {r.returncode}: {r.stderr.decode()[:300]}")
    return r.stdout.decode().split("\n")[:-1]


def svc_run(mode="svc"):
    r = subprocess.run([EXE, mode], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"driver exit {r.returncode}: {r.stderr.decode()[:300]}")
    return r.stdout.decode()


def test_audio_queue():
    """svc_audio.c and svc_files.c as they are, over a fake volume, clock and sound."""
    parts = {}
    rest = svc_run("audio")
    for tag in ("allfail", "advance", "resume", "other", "moved", "cut"):
        parts[tag], rest = rest.split(f"mark {tag}\n")
    parts["end"] = rest
    a = parts["allfail"]
    check(a.count("start") == 3 and a.count("skipped") == 3 and "audio.state=[stopped]" in a,
          "a queue where no track starts: one pass over it (3 tries, 3 lines), then stopped, and the polls do nothing")
    a = parts["advance"]
    check(a.count("start /MUSIC/C.WAV") == 1 and "start /MUSIC/D" not in a and "audio.title=[C.WAV]" in a,
          "Play on a row before the poll saw a track end: that end is dropped, nothing is skipped")
    a = parts["allfail"]
    check("audio.time=[0:00 / 0:00]" in a and "audio.format=[]" in a and "audio.ring=[idle]" in a and "audio.underruns=[0]" in a
          and "peek_found 1 stopped 0 peeks 0" in a,
          "stopped: audio.time 0:00 / 0:00, no format, the ring idle, underruns 0; audio.peek exists and gives nothing, the ring untouched")
    a = parts["resume"]
    check("paused_peek 0" in a, "paused: audio.peek gives nothing")
    check("audio.time=[1:23 / 60:00]" in a and "audio.format=[44100 Hz 16-bit mono]" in a
          and "audio.ring=[12000 / 16384 frames, 250 ms]" in a and "audio.underruns=[3]" in a and "playing_peek 4 rate 48000 last 7" in a,
          "playing: audio.time m:ss / m:ss, the format, the ring's fill in frames and ms, the underruns; audio.peek gives the ring's frames and the rate")
    check(a.count("start /MUSIC/B.WAV") == 1 and "pause 1\npaused_peek 0\npause 0" in a and "audio.state=[playing]" in a,
          "audio.play with the row of the paused track resumes it: no second start")
    a = parts["other"]
    check("start /MUSIC/A.WAV" in a and "audio.title=[A.WAV]" in a, "audio.play with another row while paused plays that row")
    a = parts["moved"]
    check("start /MUSIC/0.WAV" in a and "audio.title=[0.WAV]" in a,
          "the same row number with another file in it now plays that file: compared by name")
    a = parts["cut"]
    check("scans_row1 0" in a and "scans_row0 1" in a, "files.music reads /MUSIC again at row 0 only, once it is 2 s old")
    a = parts["end"]
    check(a.count("only the first 128 entries") == 1, f"a /MUSIC over SCAN_MAX: one console line for three scans ({a.count('only the first 128 entries')})")


def hit(src, width, x, y, *ops):
    """Index of the entry dd_hit finds after ops, or -1."""
    return int(layout(src, width, *ops, f"hit:{x}:{y}").ops[-1][0])



# ---- justification: the cost, a brute force, and the layout from the rules ----------------------

def demerit(slack, width, last):
    """The lab's Knuth-Plass demerits (yesos-lab/doldoc/doldoc_knuth_plass.c), integer; 100000 for an overfull single word."""
    if slack < 0:
        return 100000
    if last:
        return 10
    ratio = slack * 100 // width
    return (1 + ratio ** 3 // 10000) ** 2


def cost_of(ws, ends, width, space):
    """Total cost of breaking at ends (one past each line's last word), None if a line of several words does not fit."""
    total, a = 0, 0
    for b in ends:
        nat = sum(ws[a:b]) + (b - a - 1) * space
        if b - a > 1 and nat > width:
            return None
        total += demerit(width - nat, width, b == len(ws))
        a = b
    return total


def brute(ws, width, space):
    n, best = len(ws), None
    for mask in range(1 << (n - 1)):
        ends = [i + 1 for i in range(n - 1) if mask >> i & 1] + [n]
        c = cost_of(ws, ends, width, space)
        if c is not None and (best is None or c < best):
            best = c
    return best


def run_justify(cases):
    text = f"{len(cases)}\n" + "".join(f"{w} {sp} {len(ws)} " + " ".join(map(str, ws)) + "\n" for w, sp, ws in cases)
    r = subprocess.run([EXE, "just"], input=text.encode(), capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"just: exit {r.returncode} {r.stderr.decode()[:400]}")
    return [[int(v) for v in l.split()] for l in r.stdout.decode().strip("\n").split("\n")]


def test_justify():
    rng = random.Random(5)
    cases = []
    for _ in range(300):
        n = rng.randrange(1, 13)
        ws = [rng.randrange(1, 121) for _ in range(n)]
        cases.append((rng.randrange(max(ws), max(ws) + 300), rng.randrange(1, 11), ws))
    got = run_justify(cases)
    ok_shape = ok_fit = ok_cost = True
    worst = ""
    for (width, sp, ws), g in zip(cases, got):
        cnt, ends = g[0], g[1:]
        if cnt != len(ends) or cnt < 1 or ends[-1] != len(ws) or any(b <= a for a, b in zip([0] + ends, ends)):
            ok_shape = False
            continue
        c = cost_of(ws, ends, width, sp)
        if c is None:
            ok_fit = False
        elif c != brute(ws, width, sp):
            ok_cost = False
            worst = f"{width} {sp} {ws}: got {c}, best {brute(ws, width, sp)}"
    check(ok_shape, "dd_justify: 300 random paragraphs, line ends strictly increase to n and match the count")
    check(ok_fit, "dd_justify: every line fits the width")
    check(ok_cost, "dd_justify: the total cost equals the minimum over every set of breaks (brute force, 300 paragraphs of up to 12 words) " + worst)
    # words wider than the width: a line of its own, everything else still optimal
    cases = []
    for _ in range(80):
        n = rng.randrange(1, 11)
        ws = [rng.randrange(1, 121) for _ in range(n)]
        cases.append((rng.randrange(1, 130), rng.randrange(1, 11), ws))
    got = run_justify(cases)
    ok = True
    for (width, sp, ws), g in zip(cases, got):
        ends = g[1:]
        c = cost_of(ws, ends, width, sp) if ends and g[0] == len(ends) and ends[-1] == len(ws) else None
        ok = ok and c is not None and c == brute(ws, width, sp)
    check(ok, "dd_justify: with words wider than the width, still the minimum; the wide word is a line of its own")
    r = run_justify([(100, 8, []), (100, 8, [1] * 513), (100, 8, [1] * 512), (2147483647, 8, [1] * 512),
                     (0, 8, [10, 20, 30]), (-5, 8, [10, 20]), (100, -3, [10, 20, 30]), (100, 8, [0, 0, 0]), (100, 8, [65535] * 3)])
    check(r[0] == [0] and r[1] == [0], "dd_justify: no words, or more than DD_MAX_WORDS, give 0 lines")
    check(r[2][0] >= 1 and r[2][-1] == 512 and r[3] == [1, 512], "dd_justify: 512 words are fine; a huge width makes one line")
    check(r[4] == [3, 1, 2, 3] and r[5] == [2, 1, 2], "dd_justify: width 0 or negative: a line a word, no crash")
    check(r[6][-1] == 3 and r[7] == [1, 3] and r[8] == [3, 1, 2, 3], "dd_justify: negative space, zero-width words, 65535-wide words")


def seg_words(L, texts):
    """Group the pieces of a Lay into words (a word continues into the next entry when the piece ends its entry and the
    next starts the next entry), then into lines by y. texts[i] is entry i's text. -> [[(x, y, width_px)]] per line."""
    words, prev = [], None
    for (ent, off, ln, x, y) in L.segs:
        glued = (prev is not None and prev[0] + 1 == ent and prev[1] + prev[2] == len(texts[prev[0]]) and off == 0
                 and prev[4] == y and x == prev[3] + prev[2] * 8)
        if glued:
            words[-1][2] += ln * 8
        else:
            words.append([x, y, ln * 8])
        prev = (ent, off, ln, x, y)
    lines = {}
    for w in words:
        lines.setdefault(w[1], []).append(tuple(w))
    return [v for _, v in sorted(lines.items())]


def check_paragraph(src, texts, width, expect_words, label):
    """A justified paragraph at the start of src laid out at width: words as given, lines every 18 px, the cost minimal,
    spare pixels to the first gaps, the last line left-aligned with one-cell spaces."""
    L = layout(src, width)
    lines = seg_words(L, texts)
    flat = [w for ln in lines for w in ln]
    ws = [w[2] for w in flat]
    if ws != [len(w) * 8 for w in expect_words]:
        check(False, f"{label}: words {ws} are not {[len(w) * 8 for w in expect_words]}")
        return False
    ends, k = [], 0
    for ln in lines:
        k += len(ln)
        ends.append(k)
    eff = max(width, 8)
    ok = [ln[0][1] for ln in lines] == [18 * i for i in range(len(lines))]
    c = cost_of(ws, ends, eff, 8)
    if c is None or c != brute(ws, eff, 8):
        ok = False
    for i, ln in enumerate(lines):
        nat = sum(w[2] for w in ln) + 8 * (len(ln) - 1)
        gaps = len(ln) - 1
        last = i == len(lines) - 1
        if ln[0][0] != 0:
            ok = False
        if last or gaps == 0:
            extra = [0] * gaps
        else:
            sl = eff - nat
            extra = [sl // gaps + (1 if g < sl % gaps else 0) for g in range(gaps)]
        x = 0
        for j, w in enumerate(ln):
            ok = ok and w[0] == x
            x += w[2] + (8 + extra[j] if j < gaps else 0)
    check(ok, f"{label}: minimal cost, first gaps get the spare pixels, last line left-aligned")
    return ok


def test_justified_layout():
    rng = random.Random(77)
    base = "aa bb cc dd ee ff gg hh ii jj kk ll"
    ju = "$$JU,1$$"
    check(layout(ju + base, 80).segs != [] and layout(base, 80).segs == [] and layout("$$JU,1$$$$JU,0$$" + base, 80).segs == [],
          "justify: pieces only with JU,1 as the last JU tag; none without a tag or after JU,0")
    for w in (80, 100, 203, 640):
        check(layout("$$JU,1$$$$JU,0$$" + base, w).rows == layout(base, w).rows and layout("$$JU,1$$$$JU,0$$" + base, w).height == layout(base, w).height,
              f"justify off: the layout is the plain one (width {w})")
    ok = True
    for t in range(60):
        words = ["".join(rng.choice("abcdefghijkl") for _ in range(rng.randrange(1, 9))) for _ in range(rng.randrange(1, 13))]
        text = " ".join(words)
        width = rng.choice([rng.randrange(80, 400), 80 + 8 * rng.randrange(0, 40)])
        if max(len(w) for w in words) * 8 > width:
            continue
        cuts = sorted(rng.sample(range(1, len(text)), min(len(text) - 1, rng.randrange(0, 4)))) if len(text) > 1 else []
        src, pieces, last = ju, [], 0
        for c in cuts + [len(text)]:
            pieces.append(text[last:c])
            last = c
        pieces = [p for p in pieces if p]
        src += "$$RED$$".join(pieces)
        if not check_paragraph(src, pieces, width, words, f"justify random #{t} width {width} {len(cuts)} colour changes"):
            ok = False
    # known paragraph
    check_paragraph(ju + "a bb ccc dddd eeeee ff g hhh ii jjjjjj kk l mmmm", ["a bb ccc dddd eeeee ff g hhh ii jjjjjj kk l mmmm"], 120,
                    "a bb ccc dddd eeeee ff g hhh ii jjjjjj kk l mmmm".split(), "justify known paragraph at 120")
    # the last line is left-aligned with plain spaces
    L = layout(ju + "aaaa bbbb cccc dddd eeee ff", 100)
    lines = seg_words(L, ["aaaa bbbb cccc dddd eeee ff"])
    last = lines[-1] if lines else []
    check(len(lines) >= 2 and last[0][0] == 0 and all(b[0] - (a[0] + a[2]) == 8 for a, b in zip(last, last[1:])),
          f"justify: the last line has plain one-cell spaces ({lines})")
    check(any(len(ln) > 1 and (ln[-1][0] + ln[-1][2]) == 100 for ln in lines[:-1]), "justify: a full line ends exactly at the width")
    # a paragraph ends at a newline: each is set on its own, the last line of each left-aligned
    one = layout(ju + "aa bb cc dd ee ff gg", 100)
    two = layout(ju + "aa bb cc dd ee ff gg\n" + "aa bb cc dd ee ff gg", 100)
    n1 = len(one.segs)
    second = [(o, l_, x, y - two.rows[2][2]) for (e, o, l_, x, y) in two.segs[n1:]]
    check(n1 == 7 and len(two.segs) == 14 and two.segs[:n1] == one.segs and second == [(o, l_, x, y) for (e, o, l_, x, y) in one.segs],
          "justify: a paragraph ends at a newline, the next is set on its own")
    # a paragraph ends at a non-text entry; text that starts after it, mid-line, is wrapped as before
    L = layout(ju + 'aa bb cc dd ee ff gg $$BT,"Go","x"$$ hh ii jj kk', 100)
    ents = {s_[0] for s_ in L.segs}
    check(ents == {0} and L.rows[2][0] == "TEXT" and L.rows[2][1:] != (0, 0, 0, 0) and
          layout(ju + 'aa bb cc dd ee ff gg $$BT,"Go","x"$$ hh ii jj kk', 100).rows[2][0] == "TEXT",
          "justify: a button ends the paragraph; the text after it, mid-line, is not justified")
    L = layout(ju + 'aa bb cc\n$$BT,"Go","x"$$', 100)
    check(hit(ju + 'aa bb cc\n$$BT,"Go","x"$$', 100, 4, L.rows[2][2] + 4) == 2, "justify: a button below a paragraph is hit where it is")
    L = layout(ju + 'aa bb cc dd ee ff\n$$LK,"l","x"$$ gg hh', 100)
    check({s_[0] for s_ in L.segs} == {0}, "justify: text after a link, mid-line, is not justified")
    # a text entry that is only spaces, and one that is empty of words
    L = layout(ju + "   $$RED$$aa bb\n", 80)
    check(L.segs and L.segs[0][3] == 0, "justify: leading spaces are dropped, the first word at x 0")
    # words wider than the window: the paragraph is wrapped as in layout (no pieces), same boxes as without JU
    wide = "aa bb " + "w" * 20 + " cc dd"
    check(layout(ju + wide, 80).segs == [] and layout(ju + wide, 80).rows == layout(wide, 80).rows, "justify: a word wider than the window: wrapped as before, not justified")
    check(layout(ju + "aa bb " + "w" * 10 + " cc", 80).segs != [], "justify: a word exactly the window's width is justified")
    # 512 words and 513 words
    for n, expect in ((512, True), (513, False)):
        src = ju + " ".join(["a"] * n)
        L = layout(src, 200)
        check((len(L.segs) == n) == expect and (expect or (L.segs == [] and L.rows == layout(" ".join(["a"] * n), 200).rows)),
              f"justify: {n} words in a paragraph are {'justified' if expect else 'wrapped as before'}")
    # more pieces than DD_MAX_SEGS: nothing is justified
    big = (ju + ("a b c d e f g h\n" * 1100))[:200000]
    check(layout(big, 200).segs == [] or len(layout(big, 200).segs) <= 8192, "justify: over DD_MAX_SEGS pieces never overflow")
    # no memory: the paragraph is wrapped as before
    L = layout(ju + base, 80, "oom")
    check(L.segs == [] and L.rows == layout(base, 80).rows, "justify: when the pieces cannot be allocated, the layout is the plain one")
    # layout twice (widths change): old pieces are replaced, not added
    d2 = layout(ju + base, 80)
    check(d2.segs == layout(ju + base, 80).segs and len(d2.segs) == 12, "justify: 12 words, 12 pieces")
    # a sprite among text, and a tree: other entries are unaffected
    L = layout(ju + '$$TR,"T"$$\naa bb cc dd ee ff gg hh\n$$SP,"torus"$$ x', 100, "tog:0")
    check(L.segs == [] and L.rows[2][1:] == (0, 0, 0, 0), "justify: nothing is justified in a folded tree")


def fuzz(seeds):
    rng = random.Random(20260111)
    valid = [
        '$$APP,"Player",3$$\n$$RED$$Hello $$WHITE$$world\n$$BT,"Go","open:A.DD"$$ $$LK,"x","audio.pause"$$\n',
        '$$TR,"Section"$$\n$$CB,"opt",12,1$$ $$SP,"torus",32,32$$\n$$VAL,"time"$$ $$BAR,"vol",300$$ $$LIST,"files",8$$\n',
        '$$JU,1$$' + 'word ' * 80 + '\n$$GOLD$$$$EMERALD$$$$MAGENTA$$$$CYAN$$$$YELLOW$$$$BLUE$$$$GREEN$$',
        '$$SPECTRUM,"audio.peek",24,96$$$$SCOPE,"audio.peek",488,72$$$$SCOPE,"audio.peek",80,72,"xy"$$\n$$SCOPE,"a"$$x\n',
    ]
    recs = []
    for i in range(seeds):
        m = i % 4
        if m == 0:
            doc = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 600)))
        elif m == 1:                                   # random bytes biased to the syntax
            alpha = b'$$$"",,0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ\n -'
            doc = bytes(rng.choice(alpha) for _ in range(rng.randrange(0, 400)))
        else:                                          # mutated valid document
            b = bytearray(rng.choice(valid).encode())
            for _ in range(rng.randrange(1, 12)):
                op = rng.randrange(4)
                p = rng.randrange(len(b) + 1)
                if op == 0 and b:
                    b[p % len(b)] = rng.randrange(256)
                elif op == 1:
                    b[p:p] = rng.choice([b"$$", b'"', b",", b"9" * rng.randrange(1, 30), b"A" * rng.randrange(250, 270)])
                elif op == 2 and b:
                    del b[p % len(b):p % len(b) + rng.randrange(1, 20)]
                else:
                    b = b[:p]
            doc = bytes(b)
        recs.append(doc)
    recs.append(b"a\n" * 10000)
    recs.append(b"a\n" * 100)                      # growth 16 -> 32 -> 64 -> 128: each Malloc fails in turn
    recs.append(b"$$" * 5000)
    recs.append(b"$$" + b"A" * 100000)
    recs.append(b"x" * DD_MAX_SOURCE)
    recs.append(b"\x00" * 1000)
    blob = b"".join(len(r).to_bytes(4, "little") + r for r in recs)
    r = subprocess.run([EXE, "fuzz"], input=blob, capture_output=True)
    return r.returncode, r.stdout.decode().strip(), r.stderr.decode()[:600]



def test_surface():
    for mode, labels in (("line", None), ("sprite", None)):
        r = subprocess.run([EXE, mode], capture_output=True)
        out = r.stdout.decode()
        res = [l.split("\t") for l in out.split("\n") if l.startswith("CHK")]
        check(r.returncode == 0 and bool(res), f"{mode} driver ran under the sanitizers (exit {r.returncode}) {r.stderr.decode()[:300]}")
        for _, name, v in res:
            check(v == "1", f"{'surf_line' if mode == 'line' else 'dd_sprite'}: {name}")


# ---- the palette: every text readable on the ground it sits on ---------------------------------

def read_defines(*paths):
    """{NAME: expression} for every `#define NAME expr` in the files (comments cut)."""
    defs = {}
    for path in paths:
        for line in open(os.path.join(ROOT, path)):
            m = re.match(r"\s*#define\s+([A-Z][A-Z0-9_]*)\s+(.*?)\s*(//.*)?$", line)
            if m and m.group(2):
                defs[m.group(1)] = m.group(2)
    return defs


def resolve(defs, expr):
    """The number an expression stands for: a hex literal or a macro defined as one; None if undefined."""
    expr = expr.strip().strip("()")
    if re.fullmatch(r"0[xX][0-9A-Fa-f]+", expr):
        return int(expr, 16) & 0xFFFFFF
    return resolve(defs, defs[expr]) if expr in defs else None


def luminance(rgb):
    """WCAG relative luminance (floating point on the host only, never in the kernel)."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(rgb >> 16 & 255) + 0.7152 * lin(rgb >> 8 & 255) + 0.0722 * lin(rgb & 255)


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def readable(defs, label, fg, bg):
    """fg and bg are macro names or numbers; passes when the contrast is at least 4.5."""
    f = fg if isinstance(fg, int) else resolve(defs, fg)
    b = bg if isinstance(bg, int) else resolve(defs, bg)
    if f is None or b is None:
        check(False, f"readable_on_card: {label}: {fg} or {bg} is not defined")
        return
    c = contrast(f, b)
    check(c >= 4.5, f"readable_on_card: {label} ({f:06X} on {b:06X}) has contrast {c:.2f} (>= 4.5)")


def test_readable_on_card():
    defs = read_defines("include/theme.h", "include/desktop.h", "include/terminal.h", "include/files.h",
                        "src/dd_parse.c", "src/dd_paint.c", "src/dd_window.c")
    card = resolve(defs, "THEME_CARD")
    check(card == 0x0F172A and resolve(defs, "WIN_PAPER") == card, "the window paper is THEME_CARD")
    parse_c = open(os.path.join(ROOT, "src", "dd_parse.c")).read()
    table = re.search(r"colors\[\]\s*=\s*\{(.*?)\};", parse_c, re.S).group(1)
    names = re.findall(r'\{"([A-Z]+)",\s*(DD_C_[A-Z]+)\}', table)
    check(len(names) >= 9, f"the colour table was read from dd_parse.c ({len(names)} names)")
    for name, macro in names + [("(default text)", "DD_C_DEFAULT"), ("(link)", "DD_C_LINK"),
                                ("(error)", "DD_PAINT_ERROR")]:
        readable(defs, f"colour {name} on THEME_CARD", macro, card)
    for label, fg, bg in [("files text on the paper", "FILES_TEXT", "WIN_PAPER"),
                          ("files selected row", "FILES_SEL_TEXT", "FILES_SEL_BG"),
                          ("files status line", "FILES_STATUS_TEXT", "FILES_STATUS_BG"),
                          ("document selected list row", "DD_LIST_SEL_FG", "DD_LIST_SEL_BG"),
                          ("document status line", "DD_STATUS_TEXT", "DD_STATUS_BG"),
                          ("document button", "DD_C_BTN_FG", "DD_C_BTN_BG"),
                          ("focused title, top of its gradient", "WIN_TITLE_TEXT", "WIN_TITLE_TOP"),
                          ("focused title, bottom of its gradient", "WIN_TITLE_TEXT", "WIN_TITLE_BOTTOM"),
                          ("console text", "TERMINAL_FG", "TERMINAL_BG")]:
        readable(defs, label, fg, bg)
    # The title of a window that is not focused is THEME_MUTED on a darker gradient (the plan's colours):
    # 3.57 to 4.02, under the 4.5 asked of text on the card; it is held to 3, the WCAG figure for an
    # inactive control.
    for end in ("WIN_TITLE_OFF_TOP", "WIN_TITLE_OFF_BOTTOM"):
        f, b = resolve(defs, "WIN_TITLE_OFF_TEXT"), resolve(defs, end)
        c = contrast(f, b) if f is not None and b is not None else 0
        check(c >= 3.0, f"readable_on_card: unfocused title on {end} ({f or 0:06X} on {b or 0:06X}) has contrast {c:.2f} (>= 3)")
    term_c = open(os.path.join(ROOT, "src", "terminal.c")).read()
    pal = re.search(r"s_palette\[8\]\s*=\s*\{(.*?)\};", term_c, re.S).group(1)
    ansi = [resolve(defs, t) for t in re.findall(r"[A-Za-z_0-9]+", pal)]
    check(len(ansi) == 8 and None not in ansi, "the eight ANSI colours were read from terminal.c")
    for i, rgb in enumerate(ansi):
        if rgb is not None:
            readable(defs, f"console ANSI colour {i}", rgb, "TERMINAL_BG")
    desk = open(os.path.join(ROOT, "src", "desktop.c")).read()
    check("con->paper = TERMINAL_BG" in desk, "the console window is painted with TERMINAL_BG, as with `desktop off`")


def test_shell_tags():
    """Phase 2: SP and VAL with an action (dock icons, top bar badges), the new sprite names."""
    e = entry('$$SP,"terminal",32,32,"dock.open :console"$$')
    check((e.kind, e.num, e.w, e.h, e.action) == ("SPRITE", 7, 32, 32, "dock.open :console"), "SP with an action: kept, sprite 7, 32 x 32")
    check(entry('$$SP,"files",32,32$$').action == "", "SP without an action has none")
    for name, sid in (("system", 10), ("clock", 11), ("logo", 12), ("generic", 13), ("counter", 1), ("info", 14)):
        check(entry(f'$$SP,"{name}"$$').num == sid, f"SP name {name} is sprite {sid}")
    for bad in ('$$SP,"torus",32,32,""$$', '$$SP,"torus",32,"a"$$', '$$SP,"torus",32,32,"a",1$$', '$$SP,"torus",32,32,a$$'):
        check(kinds(bad) == ["ERROR"], f"SP refused: {bad}")
    e = entry('$$VAL,"topbar.heap",16,"topbar.report"$$')
    check((e.kind, e.num, e.action) == ("VALUE", 16, "topbar.report"), "VAL with an action: a badge, its action kept")
    for bad in ('$$VAL,"x",4,""$$', '$$VAL,"x","a"$$', '$$VAL,"x",4,"a",1$$'):
        check(kinds(bad) == ["ERROR"], f"VAL refused: {bad}")
    L = layout('$$VAL,"a",12,"x"$$$$VAL,"b",16,"y"$$$$VAL,"c",4$$', 1000)
    check([r[1:5] for r in L.rows] == [(0, 0, 112, 17), (120, 0, 144, 17), (272, 0, 32, 16)],
          f"a badge is (chars + 2) cells wide and 17 high, with the gap after it; a plain VAL is not ({[r[1:5] for r in L.rows]})")
    L = layout('$$VAL,"a",100,"x"$$', 200)
    check(L.rows[0][1:5] == (0, 0, 816, 17), f"a badge wider than the window does not wrap ({L.rows[0][1:5]})")
    src = '$$SP,"torus",32,32,"a"$$$$SP,"torus",32,32$$ $$VAL,"v",4,"b"$$$$VAL,"w",4$$'
    check(hit(src, 1000, 5, 5) == 0 and hit(src, 1000, 45, 5) == -1, "a sprite with an action is hit, one without is not")
    L = layout(src, 1000)
    vx = L.rows[3][1]
    check(hit(src, 1000, vx + 2, 3) == 3 and hit(src, 1000, L.rows[4][1] + 2, 3) == -1,
          "a badge is hit, a plain VAL is not")


def test_widget_tags():
    """Phase 3: CLOCK[,size] and GAUGE,"name",size[,"label"]: live elements with bounded sizes."""
    e = entry("$$CLOCK$$")
    check((e.kind, e.num, e.text) == ("CLOCK", 96, "sys.time"), f"CLOCK: the default size 96, bound to sys.time ({e.kind}, {e.num}, {e.text})")
    e = entry("$$CLOCK,120$$")
    check((e.kind, e.num) == ("CLOCK", 120), "CLOCK,120: the size kept")
    for bad in ("$$CLOCK,23$$", "$$CLOCK,257$$", '$$CLOCK,"a"$$', "$$CLOCK,96,1$$", "$$CLOCK,$$"):
        check(kinds(bad) == ["ERROR"], f"CLOCK refused: {bad}")
    check(kinds("$$CLOCK,24$$$$CLOCK,256$$") == ["CLOCK", "CLOCK"], "CLOCK sizes 24 and 256 are the bounds")
    e = entry('$$GAUGE,"sys.hart.0",56,"H0"$$')
    check((e.kind, e.text, e.num, e.action) == ("GAUGE", "sys.hart.0", 56, "H0"), "GAUGE with a label: name, size and label kept")
    check(entry('$$GAUGE,"x",24$$').action == "", "GAUGE without a label has none")
    for bad in ('$$GAUGE,"x"$$', '$$GAUGE,"x",23$$', '$$GAUGE,"x",129$$', '$$GAUGE,"x",56,"123456789"$$',
                '$$GAUGE,"x",56,"a",1$$', '$$GAUGE,x,56$$'):
        check(kinds(bad) == ["ERROR"], f"GAUGE refused: {bad}")
    L = layout('$$CLOCK,40$$$$GAUGE,"a",56$$$$GAUGE,"b",100$$', 1000)
    check([r[1:5] for r in L.rows] == [(0, 0, 40, 40), (48, 0, 64, 74), (120, 0, 100, 118)],
          f"CLOCK is size x size, GAUGE max(size, 64) x (size + 18), each with the gap after it ({[r[1:5] for r in L.rows]})")
    many = "".join('$$GAUGE,"g",24$$' for _ in range(70))
    k = kinds(many)
    check(k.count("GAUGE") == 64 and "ERROR" in k, "CLOCK and GAUGE count as live elements: the 65th is an error")


def test_studio_tags():
    """Phase 4: SPECTRUM,"name",bands[,h] and SCOPE,"name"[,w,h[,"xy"|"wave"]]: live elements, at most 4 a document."""
    e = entry('$$SPECTRUM,"audio.peek",24$$')
    check((e.kind, e.text, e.num) == ("SPECTRUM", "audio.peek", 24), f"SPECTRUM: name and bands ({e.kind}, {e.text}, {e.num})")
    check(kinds('$$SPECTRUM,"a",4$$$$SPECTRUM,"a",32,256$$$$SPECTRUM,"a",8,48$$') == ["SPECTRUM"] * 3, "SPECTRUM: 4..32 bands, heights 48..256")
    for bad in ('$$SPECTRUM,"a"$$', '$$SPECTRUM,"a",3$$', '$$SPECTRUM,"a",33$$', '$$SPECTRUM,"a",24,47$$', '$$SPECTRUM,"a",24,257$$',
                '$$SPECTRUM,"a",24,96,1$$', '$$SPECTRUM,a,24$$', '$$SPECTRUM$$'):
        check(kinds(bad) == ["ERROR"], f"SPECTRUM refused: {bad}")
    check(entry('$$SCOPE,"audio.peek"$$').kind == "SCOPE", "SCOPE with a name only")
    check(kinds('$$SCOPE,"a",0,32$$$$SCOPE,"a",32,256$$$$SCOPE,"a",1024,40,"xy"$$$$SCOPE,"a",80,80,"wave"$$') == ["SCOPE"] * 4,
          "SCOPE: width 0 (the line's) or 32..1024, height 32..256, \"xy\" or \"wave\"")
    for bad in ('$$SCOPE,"a",31,40$$', '$$SCOPE,"a",1025,40$$', '$$SCOPE,"a",40$$', '$$SCOPE,"a",40,31$$', '$$SCOPE,"a",40,257$$',
                '$$SCOPE,"a",40,40,"yx"$$', '$$SCOPE,"a",40,40,"xy",1$$', '$$SCOPE,a$$', '$$SCOPE$$'):
        check(kinds(bad) == ["ERROR"], f"SCOPE refused: {bad}")
    L = layout('x$$SPECTRUM,"a",24,96$$$$SCOPE,"a",100,50$$$$SCOPE,"a",60,40,"xy"$$\n$$SCOPE,"a"$$y', 600)
    rows = [r[:5] for r in L.rows]
    check(rows == [("TEXT", 0, 0, 8, 16), ("SPECTRUM", 0, 18, 600, 96), ("SCOPE", 0, 114, 100, 50), ("SCOPE", 108, 114, 60, 40),
                   ("NEWLINE", 176, 114, 0, 16), ("SCOPE", 0, 164, 600, 96), ("TEXT", 0, 260, 8, 16)],
          f"SPECTRUM takes a line of its own, the window's width; SCOPE w x h with the gap after it, or a line of its own ({rows})")
    k = kinds('$$SCOPE,"a"$$' * 6)
    check(k.count("SCOPE") == 4 and k.count("ERROR") == 2, f"at most 4 studio elements a document; the 5th and 6th are errors ({k})")
    k = kinds('$$GAUGE,"g",24$$' * 62 + '$$SCOPE,"a"$$' * 3)
    check(k.count("SCOPE") == 2 and k.count("ERROR") == 1, "studio elements count as live elements: the 65th is an error")


def icon_pixels(sid, cw, ch, x, y, w, h):
    r = subprocess.run([EXE, "icon", str(sid), str(cw), str(ch), str(x), str(y), str(w), str(h)], capture_output=True)
    vals = [int(v, 16) for v in r.stdout.decode().split()]
    return r.returncode, np.array(vals, np.int64).reshape(ch, cw) if len(vals) == cw * ch else None


def test_icons():
    """The bitmap icons drawn by src/dd_sprite.c equal tools/icon_model.py, pixel for pixel: the 32 x 32 one in
    a 32 x 32 box, centred in a larger box, cut by the canvas edge; the 16 x 16 one in a 16 x 16 box, in a box
    under 32 on one side, and cut (not overflowing) by a box smaller than 16."""
    import icon_model as im
    cases = [(32 + 8, 32 + 8, 4, 4, 32, 32), (44, 40, 0, 0, 44, 40), (30, 30, -6, 10, 32, 32), (24, 24, 2, 2, 20, 18),
             (20, 20, 2, 2, 16, 16), (40, 40, 3, 1, 31, 36), (20, 20, 5, 4, 10, 7), (12, 12, -3, -2, 9, 13)]
    for sid in (1, 7, 8, 9, 10, 11, 12, 13, 14):
        for cw, ch, x, y, w, h in cases:
            rc, got = icon_pixels(sid, cw, ch, x, y, w, h)
            img = np.zeros((ch, cw, 3), np.uint8)
            img[:] = (0x12, 0x34, 0x56)
            im.draw(img, sid, x, y, w, h, 0xE2E8F0)
            want = (img[..., 0].astype(np.int64) << 16) | (img[..., 1].astype(np.int64) << 8) | img[..., 2].astype(np.int64)
            bad = -1 if got is None else int((got != want).sum())
            check(rc == 0 and bad == 0, f"icon {sid} in the box ({x},{y},{w},{h}) on {cw}x{ch}: {bad} pixel(s) differ from the model")
            if got is not None:
                yy, xx = np.nonzero(got != 0x123456)
                out = int(((xx < x) | (xx >= x + w) | (yy < y) | (yy >= y + h)).sum())
                check(out == 0 and len(xx) > 0, f"icon {sid} in the box ({x},{y},{w},{h}): drawn, nothing outside the box ({out})")
    check(im.is_icon(2) and im.is_icon(1) and im.is_icon(14) and not im.is_icon(3), "the model: torus, counter and info are bitmaps, the checkbox is not")
    gen = os.path.join(HERE, "gen_icons.py")
    if shutil.which("rsvg-convert"):
        r = subprocess.run([sys.executable, gen, "--check"], capture_output=True)
        check(r.returncode == 0, f"tools/gen_icons.py regenerates src/dd_icons.c identically ({r.stdout.decode().strip()})")
    else:
        print("note: rsvg-convert not found, the regeneration check of src/dd_icons.c is skipped")


def main():
    global EXE
    EXE = build(tempfile.mkdtemp(prefix="yesos_dd_"))
    check(kinds("Hello") == ["TEXT"], "plain text is one TEXT entry")
    check(kinds("") == [], "empty document has no entries")
    d = parse("$$RED$$a$$WHITE$$b")
    check([e.kind for e in d.entries] == ["TEXT", "TEXT"] and d.entries[0].fg != d.entries[1].fg
          and d.entries[0].fg == 0x00EF4444 and d.entries[1].fg == 0x00E2E8F0, "colour tags change fg between texts")
    check(entry("x").fg == 0x00E2E8F0, "default text colour is the palette's text colour (readable on the card)")
    check(entry('$$LK,"l","a"$$').fg == 0x0038BDF8 and entry('$$CB,"c",1$$').fg == 0x00E2E8F0
          and entry('$$TR,"t"$$').fg == 0x00E2E8F0, "link, checkbox and tree default colours are readable on the card")
    check(entry('$$MAGENTA$$$$CB,"c",1$$').fg == 0x00EF4444, "checkbox takes the current colour tag")
    e = entry('$$BT,"Go","open:A.DD"$$')
    check((e.kind, e.text, e.action) == ("BUTTON", "Go", "open:A.DD"), "BT: label and action")
    e = entry('$$BT,"Go",5$$')
    check((e.kind, e.text, e.action, e.num) == ("BUTTON", "Go", "", 5), "BT with a number: no action string, n kept (an event for the cell)")
    check(entry('$$BT,"Go",0$$').num == 0 and entry('$$BT,"Go",1073741823$$').num == 1073741823
          and entry('$$BT,"Go",1073741823$$').kind == "BUTTON", "BT with a number: 0 and the largest n (below 0x40000000) are buttons")
    for bad in ('$$BT,"Go",1073741824$$', '$$BT,"Go",99999999999$$', '$$BT,"Go",-1$$', '$$BT,"Go",5x$$', '$$BT,"Go",$$',
                '$$BT,"Go",5,6$$', '$$BT,"Go", 5$$', '$$LK,"Go",5$$'):
        check(kinds(bad) == ["ERROR"], f"BT with a number out of range or malformed is an error marker: {bad!r}")
    e = entry('$$BT,"Go","5"$$')
    check((e.action, e.num) == ("5", 0), "BT with the string \"5\" is still an action name, not a number")
    e = entry('$$LK,"Docs","open:B.DD"$$')
    check((e.kind, e.text, e.action) == ("LINK", "Docs", "open:B.DD"), "LK: label and action")
    e = entry('$$CB,"x",12,1$$')
    check(e.kind == "CHECK" and e.num == 12 and e.checked, "CB: multi-digit id and checked state")
    check(entry('$$CB,"x",2147483647$$').num == 2147483647 and not entry('$$CB,"x",3$$').checked, "CB: largest id, default unchecked")
    check(kinds('$$CB,"x",2147483648$$') == ["ERROR"], "CB: id over the limit is an error")
    check(entry('$$TR,"Sec"$$').kind == "TREE" and not entry('$$TR,"Sec"$$').collapsed, "TR: tree header, open")
    e = entry('$$SP,"torus",40,30$$')
    check((e.kind, e.text, e.w, e.h) == ("SPRITE", "torus", 40, 30), "SP: name and size")
    e = entry('$$SP,"torus"$$')
    check((e.w, e.h) == (24, 24), "SP: default size 24x24")
    check([entry(f'$$SP,"{n}"$$').num for n in ("counter", "torus", "terminal", "files", "audio", "info")] == [1, 2, 7, 8, 9, 14],
          "SP: the names map to DD_SP_COUNTER, TORUS, TERMINAL, FILES, AUDIO, INFO")
    for bad in ("cross", "box", "Counter", "check", "tree", "", "info ", "torus2", "x" * 40):
        check(kinds(f'$$SP,"{bad}",20,20$$') == ["ERROR"] and kinds(f'$$SP,"{bad}"$$') == ["ERROR"],
              f"SP: unknown name {bad[:12]!r} is an error")
    e = entry('$$VAL,"clock"$$')
    check((e.kind, e.text) == ("VALUE", "clock"), "VAL: name")
    e = entry('$$BAR,"vol",250$$')
    check((e.kind, e.text, e.num) == ("BAR", "vol", 250), "BAR: name and width")
    e = entry('$$LIST,"files",7$$')
    check((e.kind, e.text, e.num) == ("LIST", "files", 7), "LIST: name and rows")
    check(parse("$$JU,1$$x").justify and not parse("$$JU,1$$$$JU,0$$x").justify, "JU toggles justify")
    d = parse('$$APP,"Player",3$$\nx')
    check(d.title == "Player" and d.sprite == 3 and [e.kind for e in d.entries] == ["NEWLINE", "TEXT"],
          "APP: title and sprite, no entry of its own")
    # the APP grammar is one: dd_app_line (the launcher's reader) and the tag handler of dd_parse agree
    import random
    bodies = ['APP,"T"', 'APP,"T",3', 'APP,"",0', 'APP,"T",', 'APP,"T",x', 'APP,"T",1x', 'APP,"T" junk', 'APP,"T",1 ',
              'APP,"T",-1', 'APP,"T",2147483647', 'APP,"T",2147483648', 'APP,"T",99999999999', 'APP,"' + "t" * 31 + '"',
              'APP,"' + "t" * 32 + '"', 'APP', 'APP,', 'APP,T', 'APP,"T', 'APP,"T""', 'APP ,"T"', 'app,"T"', 'APP,"a$b",1',
              'APP,"T",1,2', 'APP,"T"1']
    rnd = random.Random(8)
    alpha = 'APP,"T"0123456789 x-$'
    for _ in range(150):
        b = list(rnd.choice(bodies[:3]))
        for _ in range(rnd.randint(1, 3)):
            b.insert(rnd.randrange(len(b) + 1), rnd.choice(alpha))
        bodies.append("".join(b))
    out = subprocess.run([EXE, "app"], input="\n".join(bodies).encode() + b"\n", capture_output=True).stdout.decode().split("\n")
    bad = []
    for body, line in zip(bodies, out):
        ok = line.split("\t")[0] == "1"
        d = parse("$$" + body + "$$")
        if body.startswith("APP,") and "$$" not in body:
            parsed = d.count == 0 and (not ok or (d.title, d.sprite) == (line.split("\t")[1], int(line.split("\t")[2])))
            if ok != (d.count == 0) or (ok and not parsed):
                bad.append(body)
    check(len(out) > len(bodies) and not bad, f"APP: dd_app_line and dd_parse accept the same tags, with the same title and sprite ({bad[:3]})")
    got = {b: out[i].split("\t")[0] for i, b in enumerate(bodies[:len(bodies) - 150])}
    check([got[b] for b in ('APP,"T"', 'APP,"T",3', 'APP,"T",2147483647')] == ["1", "1", "1"] and
          all(got[b] == "0" for b in ('APP,"T",', 'APP,"T",x', 'APP,"T" junk', 'APP,"T",2147483648', 'APP,"' + "t" * 32 + '"')),
          "APP: the sprite is optional, a non-number, trailing text, a number over DD_NUM_MAX or a long title is not valid")
    check(parse("a\nb").count == 3 and kinds("a\nb") == ["TEXT", "NEWLINE", "TEXT"], "newline splits text")
    check(kinds("x" * 600) == ["TEXT"] * 3 and [len(e.text) for e in parse("x" * 600).entries] == [256, 256, 88],
          "text over DD_TEXT_MAX splits into several entries")
    check(parse(b"a\tb\x01\xff\x00c\r").entries[0].text == "a b???c", "control and high bytes shown as space or '?'")
    for bad in ("$$NOPE$$", '$$BT,"open', "$$$$", '$$BT,"a"$$', '$$BT,"a","b","c"$$', "$$RED,1$$", "$$JU,2$$",
                '$$CB,"x"$$', '$$BAR,"v",$$', '$$LIST,"v",-1$$', '$$APP,"' + "t" * 40 + '",1$$', "$$red$$"):
        check(kinds(bad) == ["ERROR"], f"malformed tag is a visible error: {bad[:30]!r}")
    check(kinds("$$" + "A" * 300 + "$$") == ["ERROR"], "tag over DD_TAG_MAX is one error")
    long_ok = '$$BT,"' + "A" * 200 + '","' + "B" * 60 + '"$$'     # well formed in every part, 270 characters
    check(len(long_ok) - 4 > 256 and [(e.kind, e.text) for e in parse(long_ok).entries] == [("ERROR", "[tag too long]")],
          "a well-formed tag over DD_TAG_MAX is still refused")
    check(entry('$$BT,"' + "A" * 200 + '","' + "B" * 30 + '"$$').kind == "BUTTON", "a tag just under DD_TAG_MAX is accepted")
    check(kinds("$$" + "A" * 300 + "$$ok") == ["ERROR", "TEXT"], "text after an over-long tag survives")
    check(kinds("a$$RED") == ["TEXT", "ERROR"], "unterminated tag after text")
    k = kinds('$$VAL,"a",1$$' * 30 + '$$BAR,"b",10$$' * 30 + '$$LIST,"c",1024$$' * 4 + '$$VAL,"d",1$$$$BAR,"e",9$$$$LIST,"f",9$$')
    check(k.count("VALUE") + k.count("BAR") + k.count("LIST") == 64 and k[-3:] == ["ERROR"] * 3,
          "a document keeps DD_MAX_LIVE live elements (64); the 65th of any kind and the rest are visible errors")
    check("ERROR" not in kinds('$$VAL,"x",1$$' * 64), "exactly 64 live elements: no error")
    check(parse('$$LIST,"c",9$$' * 65).entries[-1].text == "[too many live elements]", "the marker says why")
    test_audio_queue()
    d = parse("a\n" * 10000)
    check(d.count == DD_MAX_ENTRIES and d.entries[-1].kind == "ERROR", "entries capped at DD_MAX_ENTRIES, last is ERROR")
    r = subprocess.run([EXE], input=b"x" * (DD_MAX_SOURCE + 1), capture_output=True)
    check(r.stdout.startswith(b"NULL"), "source over DD_MAX_SOURCE returns NULL")
    check(parse(b"x" * DD_MAX_SOURCE).count > 0, "source of exactly DD_MAX_SOURCE parses")
    # layout and hit test
    L = layout("ab\ncd", 80)
    check(L.rows[0][1:3] == (0, 0) and L.rows[2][1:3] == (0, 18), "layout: a newline moves the next line down 18")
    check(L.rows[0][3:] == (16, 16) and L.height == 36, "layout: text is 8 wide per character, 16 high; height 36")
    check(layout("", 80).height == 0, "layout: empty document has height 0")
    L = layout('$$BT,"Go","x"$$', 80)
    check(L.rows[0] == ("BUTTON", 0, 0, 32, 20), "layout: button is (len+2)*8 by 20")
    check(hit('$$BT,"Go","x"$$', 80, 2, 2) == 0 and hit('$$BT,"Go","x"$$', 80, 31, 19) == 0, "hit: inside a button")
    check(hit('$$BT,"Go","x"$$', 80, 32, 2) == -1 and hit('$$BT,"Go","x"$$', 80, 2, 20) == -1
          and hit('$$BT,"Go","x"$$', 80, -1, 2) == -1, "hit: the box is half open, outside is nothing")
    check(hit('$$BT,"Go","x"$$', 80, 79, 40) == -1, "hit: empty space is nothing")
    check(hit("plain text", 80, 2, 2) == -1, "hit: text is not clickable")
    L = layout('$$BT,"a","x"$$$$BT,"b","y"$$', 80)
    check([r[1] for r in L.rows] == [0, 32], "layout: a gap of one cell after a button")
    L = layout('$$BT,"a","x"$$$$BT,"b","y"$$', 50)
    check(L.rows[1][1:3] == (0, 20) and L.height == 40, "layout: the second button wraps, the first line is 20 high")
    words = " ".join(["longerword"] * 30)
    L = layout(words, 80)
    check(all(r[1] + r[3] <= 80 for r in L.rows) and L.rows[0][3] == 80 and L.height > 18,
          "layout: long text stays inside the width (breaks at the width)")
    L = layout("w" * 200, 80)
    check(L.rows[0][1:] == (0, 0, 80, 20 * 18 - 2) and L.height == 360, "layout: a word wider than the window breaks at the width")
    check(layout("w" * 200, 0).rows[0][3] == 8 and layout("w" * 200, -50).rows[0][3] == 8
          and layout("w" * 200, 7).rows[0][3] == 8 and layout("w" * 200, 15).rows[0][3] == 8,
          "layout: width below 8 counts as 8, cells whole")
    L = layout('x$$BT,"a","x"$$', 4)
    check(L.rows[1][1:3] == (0, 18) and L.rows[1][3] == 24, "layout: an over-wide button sits at x 0 and overflows")
    L = layout('$$VAL,"time"$$$$BAR,"v",100$$$$SP,"torus",30,40$$$$LIST,"l",3$$$$NOPE$$', 500)
    check(L.rows[0] == ("VALUE", 0, 0, 192, 16) and L.rows[1] == ("BAR", 192, 0, 100, 16)
          and L.rows[2] == ("SPRITE", 300, 0, 30, 40), "layout: VAL (24 characters reserved), BAR and SP boxes")
    check(L.rows[3] == ("LIST", 0, 40, 500, 54) and L.rows[4][2] == 94, "layout: LIST is full width, rows*18 high, on its own line")
    L = layout('$$VAL,"a",5$$$$VAL,"b",200$$', 2000)
    check(L.rows[0][3] == 40 and L.rows[1][3] == 200 * 8, "layout: VAL width is its characters")
    check(entry('$$VAL,"x"$$').num == 24 and entry('$$VAL,"x",7$$').num == 7 and entry('$$VAL,"x",256$$').num == 256,
          "VAL: 24 characters reserved unless the tag gives them")
    check(kinds('$$VAL,"x",0$$') == ["ERROR"] and kinds('$$VAL,"x",257$$') == ["ERROR"] and kinds('$$VAL,"x",$$') == ["ERROR"]
          and kinds('$$VAL,"x",-1$$') == ["ERROR"], "VAL: characters 1..256, anything else is an error marker")
    L = layout('$$VAL,"x",100$$', 80)
    check(L.rows[0][1:] == (0, 0, 80, 10 * 18 - 2), "layout: a VAL wider than the window is a block broken at the width")
    pure_bar = {"0": 0, "1": 1, "500": 500, "1000": 1000, "1001": 1000, "99999999999999999999": 1000,
                "-1": 0, "-500": 0, "": 0, "abc": 0, "12abc": 0, "1.5": 0, " 7": 0, "7 ": 0, "+": 0, "-": 0, "0007": 7,
                "+300": 300}
    got = pure(*[("bar", k) for k in pure_bar])
    check(got == [str(v) for v in pure_bar.values()], f"BAR value: decimal 0..1000, clamped, non-numeric is 0 ({got})")
    acts = [("open:A.DD", "1\topen:A.DD\t"), ("audio.pause", "1\taudio.pause\t"), ("pick 7", "1\tpick\t7"),
            ("pick   7 8", "1\tpick\t7 8"), ("pick ", "1\tpick\t"), ("", "0\t\t"), (" x", "0\t\t"),
            ("a" * 40, "1\t" + "a" * 15 + "\t"), ("p " + "9" * 40, "1\tp\t" + "9" * 15)]
    sv = svc_run()
    check("badname 0 find_a 0" in sv and "empty 0 null 0" in sv, "svc: a table with an empty name, an empty or a NULL table adds nothing")
    check("fill 1" in sv and "three 0 find_act 0" in sv and "two 1 find_last 1 find_next 0" in sv,
          f"svc: {SVC_MAX_ITEMS} items in all; a table that does not fit adds none of its items")
    check("one_more 0" in sv and f"[SVC] register: 1 items do not fit ({SVC_MAX_ITEMS} of {SVC_MAX_ITEMS} used)" in sv,
          f"svc: item {SVC_MAX_ITEMS + 1} returns FALSE with a console line")
    check("find_none 0 find_null 0" in sv and "act_unknown 0 noact 0" in sv, "svc: an unknown name or an item without an action: FALSE, nothing runs")
    check("act 1 arg=[7] act_null 1 arg=[]" in sv, "svc: svc_act runs the action with its argument, \"\" for NULL")
    check(sv.count("[DOC] shell.n") == 18 and "doc set: all 16 shell values are in use" in sv and "n99=0" in sv,
          "svc: doc set keeps 16 values; the 17th says so and is not stored")
    check('n3=[spaced  out ]' in sv and "n1_unchanged=[v1]" in sv, "svc: an existing value is replaced, the text after the name kept as it is")
    check("name too long (at most 40" in sv and "value too long (at most 63" in sv and sv.count("usage: doc set") == 2
          and "n4=[]" in sv and "n7_in_2_bytes=[v]" in sv, "svc: names and values are bounded, no name is the usage, a value is cut to the caller's room")
    got = pure(*[("act", a) for a, _ in acts])
    check(got == [w for _, w in acts], f"action split: name, then the rest after the spaces, both bounded ({got})")
    L = layout('$$VAL,"time"$$$$BAR,"v",100$$$$SP,"torus",30,40$$$$LIST,"l",3$$$$NOPE$$', 500)
    check(L.rows[4][0] == "ERROR" and L.rows[4][3] > 0 and L.rows[4][4] == 16, "layout: ERROR is text sized")
    check(layout('$$SP,"torus"$$', 80).rows[0][3:] == (24, 24), "layout: SP default 24x24")
    tr = '$$TR,"T"$$\n$$BT,"a","x"$$'
    L = layout(tr, 200)
    check(L.rows[0] == ("TREE", 0, 0, 40, 18) and L.rows[2][1:3] == (0, 36), "layout: tree header on its own line")
    pos = (4, 40)
    check(hit(tr, 200, 4, 40) == 2 and hit(tr, 200, 4, 4) == 0, "hit: button and tree header found")
    check(layout(tr, 200, "tog:0").ops[0] == ["1", "0"], "toggle: a tree asks for a new layout")
    check(hit(tr, 200, *pos, "tog:0") == -1, "hit: nothing inside a collapsed tree")
    check(hit(tr, 200, *pos, "stale:0") == -1, "hit: a collapsed tree hides its entries even before the layout runs again")
    check(hit(tr, 200, 4, 4, "tog:0") == 0, "hit: a collapsed tree header is still hit")
    L = layout(tr, 200, "tog:0")
    check(L.rows[2][1:] == (0, 0, 0, 0) and L.rows[1][1:] == (0, 0, 0, 0),
          "layout: entries inside a collapsed tree are zeroed")
    check(L.height == 18, "layout: a collapsed tree shrinks the height")
    check(hit(tr, 200, *pos, "tog:0", "tog:0") == 2, "toggle: opening the tree again restores the hit")
    cb = '$$CB,"opt",1$$'
    L = layout(cb, 200, "tog:0", "hit:2:2")
    check(L.ops == [["0", "1"], ["0"]], "toggle: a checkbox flips, no new layout; it is hit")
    check(layout("abc", 80, "tog:0").ops[0] == ["0", "0"], "toggle: text does nothing")
    check(layout('x$$SP,"files",9,9$$$$TR,"T"$$$$SP,"audio",50,60$$', 100, "tog:1").rows[3][3:] == (50, 60),
          "layout: a sprite in a collapsed tree keeps its size")
    L = layout('a $$LK,"l","x"$$', 80)
    check(hit('a $$LK,"l","x"$$', 80, 20, 5) == 1 and L.rows[1][1] == 16, "hit: a link")
    test_justify()
    test_justified_layout()
    test_surface()
    test_shell_tags()
    test_widget_tags()
    test_studio_tags()
    test_icons()
    test_readable_on_card()
    rc, out, err = fuzz(20000)
    check(rc == 0 and out.startswith("FUZZ 20006"), f"fuzz: 20000 random/mutated documents + 6 limit cases, OOM injection, "
          f"no sanitizer report, no leak, layout and hit invariants at 18 widths (exit {rc} {out} {err})")
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
