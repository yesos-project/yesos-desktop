// ============================================================================
// YesOS Desktop - the sound studio's elements (see doldoc.h): SPECTRUM, bars
// of lit segments with a peak cap over log-spaced bands, and SCOPE, the
// waveform of both channels or their XY (mid/side) picture. They draw what
// src/dd_window.c hands them (levels, peaks, samples) and nothing else.
// Integer only. Everything is drawn through a view of the element's box, so
// nothing lands outside it. The pixel model of every rule here is in
// tools/test_studio_host.py.
// ============================================================================

#include "doldoc.h"
#include "studio.h"
#include "theme.h"
#include "surface.h"

#define DD_CW        8
#define VIZ_BG       THEME_DEEP
#define VIZ_EDGE     THEME_BORDER
#define VIZ_LABEL    THEME_MUTED
#define VIZ_GRID     THEME_CARD
#define VIZ_AXIS     THEME_RAISED
#define SPEC_OFF     THEME_RAISED      // an unlit segment
#define SPEC_LOW     THEME_ACCENT      // below 60% of the height
#define SPEC_MID     THEME_AMBER       // below 85%
#define SPEC_HIGH    THEME_RUBY
#define SPEC_PEAK    THEME_TEXT
#define SCOPE_L      THEME_ACCENT
#define SCOPE_R      THEME_AMBER
#define SPEC_HEAD    18                // the title row
#define SPEC_FOOT    18                // the frequency labels
#define SPEC_SEG     3                 // a segment: 2 rows lit, 1 row gap
#define SCOPE_HEAD   18

// The frequency labels and where each sits along the bands, in thousandths of the span:
// 1000 * ln(f / F_LO) / ln(F_HI / F_LO), rounded.
static const struct { const char* t; I32 pos; } s_labels[] = {
    { "30", 27 }, { "80", 169 }, { "220", 317 }, { "550", 450 },
    { "1k4", 586 }, { "4k", 739 }, { "11k", 886 }, { "22k", 987 },
};

static I32 len_of(const char* t) { I32 n = 0; while (t[n]) n++; return n; }

static U0 text_at(Surface* s, I32 x, I32 y, const char* t, U32 rgb) {
    for (I32 k = 0; t[k]; k++) surf_glyph(s, x + k * DD_CW, y, (U32)(U8)t[k], rgb, 0, FALSE);
}

// The panel every element sits in: the dark ground and a one-pixel edge.
static U0 panel(Surface* v, I32 ox, I32 oy, I32 w, I32 h) {
    surf_fill(v, ox, oy, w, h, VIZ_BG);
    surf_fill(v, ox, oy, w, 1, VIZ_EDGE);
    surf_fill(v, ox, oy + h - 1, w, 1, VIZ_EDGE);
    surf_fill(v, ox, oy, 1, h, VIZ_EDGE);
    surf_fill(v, ox + w - 1, oy, 1, h, VIZ_EDGE);
}

// A view of the box and where the box's (0, 0) is in it (negative when the box starts off the surface).
static Surface box_view(Surface* s, I32 x, I32 y, I32 w, I32 h, I32* ox, I32* oy) {
    *ox = x < 0 ? x : 0;
    *oy = y < 0 ? y : 0;
    return surf_view(s, x, y, w, h);
}

U0 dd_spectrum_draw(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 bands, const I16* level, const I16* peak) {
    if (!s || w < DD_SPECTRUM_W_MIN || h < DD_SPECTRUM_H_MIN || bands < STUDIO_BANDS_MIN || bands > STUDIO_BANDS_MAX) return;
    I32 ox, oy;
    Surface v = box_view(s, x, y, w, h, &ox, &oy);
    if (!v.px) return;
    panel(&v, ox, oy, w, h);
    text_at(&v, ox + 8, oy + 2, "SPECTRUM", VIZ_LABEL);
    if (w >= 16 + 9 * DD_CW + 13 * DD_CW) text_at(&v, ox + w - 8 - 13 * DD_CW, oy + 2, "0 to -60 dBFS", VIZ_LABEL);
    I32 nseg = (h - SPEC_HEAD - SPEC_FOOT) / SPEC_SEG;
    I32 base = oy + SPEC_HEAD + nseg * SPEC_SEG;
    I32 iw = w - 16, cw = iw / (I32)bands, span = cw * (I32)bands;
    I32 x0 = ox + 8 + (iw - span) / 2;
    I32 bw = cw - (cw >= 12 ? 3 : cw >= 4 ? 1 : 0);
    for (U32 b = 0; b < bands; b++) {
        I32 lv = level ? level[b] : 0, pv = peak ? peak[b] : 0;
        if (lv < 0) lv = 0;
        if (lv > 1000) lv = 1000;
        if (pv < 0) pv = 0;
        if (pv > 1000) pv = 1000;
        I32 lit = (lv * nseg + 500) / 1000, pk = (pv * nseg + 500) / 1000;
        I32 bx = x0 + (I32)b * cw;
        for (I32 k = 0; k < nseg; k++) {
            U32 c = SPEC_OFF;
            if (k < lit) c = k * 100 < nseg * 60 ? SPEC_LOW : k * 100 < nseg * 85 ? SPEC_MID : SPEC_HIGH;
            if (pk > 0 && k == pk - 1) c = SPEC_PEAK;
            surf_fill(&v, bx, base - SPEC_SEG * k - SPEC_SEG, bw, 2, c);
        }
    }
    for (U32 i = 0; i < sizeof(s_labels) / sizeof(s_labels[0]); i++) {
        I32 n = len_of(s_labels[i].t);
        I32 lx = x0 + span * s_labels[i].pos / 1000 - n * DD_CW / 2;
        if (lx > ox + w - 1 - n * DD_CW) lx = ox + w - 1 - n * DD_CW;
        if (lx < ox + 1) lx = ox + 1;
        text_at(&v, lx, base + 1, s_labels[i].t, VIZ_LABEL);
    }
}

U0 dd_scope_draw(Surface* s, I32 x, I32 y, I32 w, I32 h, Bool xy, const I16* st, U32 frames) {
    if (!s || w < DD_SCOPE_MIN || h < DD_SCOPE_MIN) return;
    I32 ox, oy;
    Surface v = box_view(s, x, y, w, h, &ox, &oy);
    if (!v.px) return;
    panel(&v, ox, oy, w, h);
    if (!st) frames = 0;
    if (xy) {                                           // mid up, side across: a mono sound is a vertical line
        I32 cx = ox + w / 2, cy = oy + h / 2, r = (w < h ? w : h) / 2 - 3;
        surf_ring(&v, cx, cy, r, VIZ_GRID, 255);
        surf_ring(&v, cx, cy, r / 2, VIZ_GRID, 255);
        surf_fill(&v, cx, cy - r, 1, 2 * r + 1, VIZ_AXIS);
        surf_fill(&v, cx - r, cy, 2 * r + 1, 1, VIZ_AXIS);
        if (h >= 48) {
            text_at(&v, cx + 4, oy + 2, "M", VIZ_LABEL);
            text_at(&v, ox + w - 12, cy + 2, "S", VIZ_LABEL);
        }
        if (!frames) { surf_fill(&v, cx - 1, cy - 1, 2, 2, VIZ_LABEL); return; }
        for (U32 i = 0; i < frames; i++) {
            I32 l = st[2 * i], rr = st[2 * i + 1];
            I32 px = cx + (rr - l) * r / 65536, py = cy - (l + rr) * r / 65536;
            surf_fill(&v, px, py, 1, 1, SCOPE_L);
        }
        return;
    }
    I32 px0 = ox + 1, pw = w - 2, py0 = oy + SCOPE_HEAD, ph = h - SCOPE_HEAD - 1;
    text_at(&v, ox + 8, oy + 2, "SCOPE", VIZ_LABEL);
    if (w >= 16 + 5 * DD_CW + 4 * DD_CW) {
        text_at(&v, ox + w - 32, oy + 2, "L", SCOPE_L);
        text_at(&v, ox + w - 16, oy + 2, "R", SCOPE_R);
    }
    if (ph < 4) return;
    I32 mid = py0 + ph / 2, amp = ph / 2 - 1;
    for (I32 i = 1; i < 8; i++) surf_fill(&v, px0 + pw * i / 8, py0, 1, ph, VIZ_GRID);
    surf_fill(&v, px0, py0 + ph / 4, pw, 1, VIZ_GRID);
    surf_fill(&v, px0, py0 + ph * 3 / 4, pw, 1, VIZ_GRID);
    surf_fill(&v, px0, mid, pw, 1, VIZ_AXIS);
    if (frames < 2) { surf_fill(&v, px0, mid, pw, 1, VIZ_LABEL); return; }
    for (I32 ch = 1; ch >= 0; ch--) {                   // R under L
        I32 prev = 0;
        for (I32 c = 0; c < pw; c++) {
            U32 i = pw > 1 ? (U32)((U64)c * (frames - 1) / (U64)(pw - 1)) : 0;
            I32 yv = mid - st[2 * i + (U32)ch] * amp / 32768;
            if (c) surf_line(&v, px0 + c - 1, prev, px0 + c, yv, ch ? SCOPE_R : SCOPE_L);
            prev = yv;
        }
    }
}

U32 dd_scope_take(const I16* st, U32 frames, I16* out) {
    if (!st || !out) return 0;
    U32 t = 0;                                          // the first rising zero crossing of L in the first half
    for (U32 i = 0; i + 1 < frames / 2; i++)
        if (st[2 * i] <= 0 && st[2 * i + 2] > 0) { t = i + 1; break; }
    U32 n = frames - t < DD_SCOPE_FRAMES ? frames - t : DD_SCOPE_FRAMES;
    for (U32 i = 0; i < 2 * n; i++) out[i] = st[2 * t + i];
    return n;
}

U0 dd_spectrum_step(I16* level, I16* peak, I16* hold, const I16* now, U32 bands) {
    if (bands > STUDIO_BANDS_MAX) bands = STUDIO_BANDS_MAX;
    for (U32 b = 0; b < bands; b++) {
        I32 v = now ? now[b] : 0, l = level[b] - DD_BAR_FALL;
        level[b] = (I16)(v > l ? v : l > 0 ? l : 0);
        if (level[b] >= peak[b]) { peak[b] = level[b]; hold[b] = DD_PEAK_HOLD; }
        else if (hold[b] > 0) hold[b]--;
        else { I32 p = peak[b] - DD_PEAK_FALL; peak[b] = (I16)(p > level[b] ? p : level[b]); }
    }
}
