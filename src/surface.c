// ============================================================================
// YesOS Desktop - drawing on surfaces (see surface.h). Integer only; rows are
// filled and copied by yesmath (core module "math": RVV when the hart has V).
// ============================================================================

#include "surface.h"
#include "font.h"
#include "yesmath.h"

// Clip the box [x0, x1) x [y0, y1) (64-bit, any values) to the surface; FALSE if
// nothing is left.
static Bool clip_box(const Surface* s, I64 x0, I64 y0, I64 x1, I64 y1, I32* x, I32* y, I32* w, I32* h) {
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > s->w) x1 = s->w;
    if (y1 > s->h) y1 = s->h;
    if (x1 <= x0 || y1 <= y0) return FALSE;
    *x = (I32)x0; *y = (I32)y0; *w = (I32)(x1 - x0); *h = (I32)(y1 - y0);
    return TRUE;
}

// Clip (x, y, w, h) to the surface; FALSE if nothing is left. 64-bit inside,
// so a huge position or size cannot wrap around.
static Bool clip(const Surface* s, I32* x, I32* y, I32* w, I32* h) {
    I64 x0 = *x, y0 = *y;
    return clip_box(s, x0, y0, x0 + *w, y0 + *h, x, y, w, h);
}

static U0 damaged(Surface* s, I32 x, I32 y, I32 w, I32 h) {
    if (s->damage) s->damage(s, x, y, w, h);
}

Surface surf_view(const Surface* s, I32 x, I32 y, I32 w, I32 h) {
    Surface v = { 0, 0, 0, s->pitch, 0, 0 };
    if (clip(s, &x, &y, &w, &h)) {
        v.px = s->px + (U64)y * s->pitch + x;
        v.w = w;
        v.h = h;
    }
    return v;
}

U0 surf_fill(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 rgb) {
    if (!clip(s, &x, &y, &w, &h)) return;
    for (I32 r = 0; r < h; r++) {
        ym_fill32(s->px + (U64)(y + r) * s->pitch + x, rgb, (U64)w);
    }
    damaged(s, x, y, w, h);
}

U0 surf_glyph(Surface* s, I32 x, I32 y, U32 cp, U32 fg, U32 bg, Bool opaque) {
    const U8* rows = font_glyph(cp);
    I32 cx = x, cy = y, cw = FONT_WIDTH, ch = FONT_HEIGHT;
    if (!clip(s, &cx, &cy, &cw, &ch)) return;
    for (I32 r = cy - y; r < cy - y + ch; r++) {
        U32* px = s->px + (U64)(y + r) * s->pitch + x;
        U8 bits = rows[r];
        for (I32 c = cx - x; c < cx - x + cw; c++) {
            if (bits & (0x80 >> c)) px[c] = fg;
            else if (opaque) px[c] = bg;
        }
    }
    damaged(s, cx, cy, cw, ch);
}

I32 surf_text(Surface* s, I32 x, I32 y, const char* t, U32 fg) {
    while (t && *t) {
        surf_glyph(s, x, y, font_utf8_next(&t), fg, 0, FALSE);
        x += FONT_WIDTH;
    }
    return x;
}

U0 surf_scroll(Surface* s, I32 x, I32 y, I32 w, I32 h, I32 dy, U32 bg) {
    if (!clip(s, &x, &y, &w, &h)) return;
    if (dy > h) dy = h;
    if (dy < -h) dy = -h;
    if (dy >= 0) {
        for (I32 r = 0; r + dy < h; r++) {                // top to bottom: the source is below
            U32* dst = s->px + (U64)(y + r) * s->pitch + x;
            ym_memcpy(dst, dst + (U64)dy * s->pitch, (U64)w * 4);      // different rows: no overlap
        }
    } else {
        for (I32 r = h - 1; r + dy >= 0; r--) {           // bottom to top: the source is above
            U32* dst = s->px + (U64)(y + r) * s->pitch + x;
            ym_memcpy(dst, dst + (I64)dy * s->pitch, (U64)w * 4);
        }
    }
    SurfaceDamageFn d = s->damage;                        // one report for the whole move
    s->damage = 0;
    if (dy >= 0) surf_fill(s, x, y + h - dy, w, dy, bg);
    else surf_fill(s, x, y, w, -dy, bg);
    s->damage = d;
    damaged(s, x, y, w, h);
}

U0 surf_blit(Surface* dst, I32 x, I32 y, const Surface* src) {
    I32 cx = x, cy = y, cw = src->w, ch = src->h;
    if (!src->px || !clip(dst, &cx, &cy, &cw, &ch)) return;
    for (I32 r = 0; r < ch; r++) {
        ym_memcpy(dst->px + (U64)(cy + r) * dst->pitch + cx,
                  src->px + (U64)(cy - y + r) * src->pitch + (cx - x), (U64)cw * 4);
    }
    damaged(dst, cx, cy, cw, ch);
}

// floor and remainder of (2 * minor * k + major) / (2 * major), for k up to 2^32
// and both sides up to 2^32, without leaving 64 bits.
static U0 line_start(I64 minor, I64 major, I64 k, I64* q, I64* r) {
    I64 a = 2 * minor, d = 2 * major;
    I64 t = a * (k >> 16);                         // < 2^33 * 2^16
    I64 low = (t % d) * 65536 + a * (k & 0xFFFF) + major;   // < 2^50
    *q = (t / d) * 65536 + low / d;
    *r = low % d;
}

U0 surf_line(Surface* s, I32 x0, I32 y0, I32 x1, I32 y1, U32 rgb) {
    if (!s || !s->px || s->w <= 0 || s->h <= 0) return;
    I64 dx = x1 > x0 ? (I64)x1 - x0 : (I64)x0 - x1, dy = y1 > y0 ? (I64)y1 - y0 : (I64)y0 - y1;
    Bool xm = dx >= dy;                            // step along x, or along y when that is longer
    I64 a0 = xm ? x0 : y0, b0 = xm ? y0 : x0;      // start along and across
    I64 sa = (xm ? x1 >= x0 : y1 >= y0) ? 1 : -1;
    I64 sb = (xm ? y1 >= y0 : x1 >= x0) ? 1 : -1;
    I64 la = xm ? dx : dy, lb = xm ? dy : dx;      // length along and across
    I64 amax = xm ? s->w : s->h, bmax = xm ? s->h : s->w;
    I64 k0 = sa > 0 ? -a0 : a0 - (amax - 1), k1 = sa > 0 ? amax - 1 - a0 : a0;   // steps with a on the surface
    if (k0 < 0) k0 = 0;
    if (k1 > la) k1 = la;
    if (k0 > k1) return;
    I64 q = 0, r = 0;
    if (la > 0) line_start(lb, la, k0, &q, &r);
    I64 minx = s->w, miny = s->h, maxx = -1, maxy = -1;
    for (I64 k = k0; k <= k1; k++) {
        I64 a = a0 + sa * k, b = b0 + sb * q;
        if (b >= 0 && b < bmax) {
            I64 px = xm ? a : b, py = xm ? b : a;
            s->px[(U64)py * s->pitch + (U64)px] = rgb;
            if (px < minx) minx = px;
            if (px > maxx) maxx = px;
            if (py < miny) miny = py;
            if (py > maxy) maxy = py;
        }
        r += 2 * lb;
        if (r >= 2 * la) { r -= 2 * la; q++; }
    }
    if (maxx >= 0) damaged(s, (I32)minx, (I32)miny, (I32)(maxx - minx + 1), (I32)(maxy - miny + 1));
}

// ---- blending and shapes ----------------------------------------------------

// src over dst by a/255, per channel, rounded to nearest: the result is 0x00RRGGBB.
static U32 mix(U32 dst, U32 src, U32 a) {
    U32 out = 0;
    for (I32 sh = 0; sh <= 16; sh += 8) {
        U32 sc = (src >> sh) & 255, dc = (dst >> sh) & 255;
        out |= ((sc * a + dc * (255 - a) + 127) / 255) << sh;
    }
    return out;
}

U0 surf_tint(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 rgb, U8 alpha) {
    if (!s || !s->px || !clip(s, &x, &y, &w, &h)) return;
    for (I32 r = 0; r < h; r++) {
        U32* px = s->px + (U64)(y + r) * s->pitch + x;
        for (I32 c = 0; c < w; c++) px[c] = mix(px[c], rgb, alpha);
    }
    damaged(s, x, y, w, h);
}

U0 surf_gradient_v(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 top, U32 bottom) {
    I32 full = h, oy = y;
    if (!s || !s->px || !clip(s, &x, &y, &w, &h)) return;
    for (I32 r = 0; r < h; r++) {
        I64 i = (I64)y - oy + r;                         // the row's place in the whole gradient
        U32 c = top;
        if (full > 1) {
            c = 0;
            for (I32 sh = 0; sh <= 16; sh += 8) {
                I64 t = (top >> sh) & 255, b = (bottom >> sh) & 255;
                c |= (U32)(t + (b - t) * i / (full - 1)) << sh;     // C division truncates toward zero
            }
        }
        ym_fill32(s->px + (U64)(y + r) * s->pitch + x, c, (U64)w);
    }
    damaged(s, x, y, w, h);
}

typedef unsigned __int128 U128;                          // only for squares of 36-bit distances

// Filled circle centred on the point (cx, cy), radius r. A pixel's coverage is
// counted on 4x4 sample points; a sample counts when it is at most r from the centre.
U0 surf_circle(Surface* s, I32 cx, I32 cy, I32 r, U32 rgb) {
    I32 x, y, w, h;
    if (!s || !s->px || r <= 0) return;
    if (!clip_box(s, (I64)cx - r, (I64)cy - r, (I64)cx + r, (I64)cy + r, &x, &y, &w, &h)) return;
    U128 r2 = (U128)((U64)r * 64) * (U64)r;              // (8r)^2: distances are in eighths of a pixel
    for (I32 py = y; py < y + h; py++) {
        U32* row = s->px + (U64)py * s->pitch;
        for (I32 pxl = x; pxl < x + w; pxl++) {
            U32 n = 0;
            for (I32 j = 0; j < 4; j++) {
                I64 dy = (I64)py * 8 + 2 * j + 1 - (I64)cy * 8;
                U64 ady = (U64)(dy < 0 ? -dy : dy);
                for (I32 i = 0; i < 4; i++) {
                    I64 dx = (I64)pxl * 8 + 2 * i + 1 - (I64)cx * 8;
                    U64 adx = (U64)(dx < 0 ? -dx : dx);
                    if ((U128)adx * adx + (U128)ady * ady <= r2) n++;
                }
            }
            if (n) row[pxl] = mix(row[pxl], rgb, n * 255 / 16);
        }
    }
    damaged(s, x, y, w, h);
}

typedef struct { I64 minx, miny, maxx, maxy; } Extent;

static U0 ring_plot(Surface* s, Extent* e, I64 px, I64 py, U32 rgb, U32 alpha) {
    if (px < 0 || py < 0 || px >= s->w || py >= s->h) return;
    U32* p = s->px + (U64)py * s->pitch + (U64)px;
    *p = mix(*p, rgb, alpha);
    if (px < e->minx) e->minx = px;
    if (px > e->maxx) e->maxx = px;
    if (py < e->miny) e->miny = py;
    if (py > e->maxy) e->maxy = py;
}

// (cx +- a, cy +- b), each distinct pixel once
static U0 ring_plot4(Surface* s, Extent* e, I64 cx, I64 cy, I64 a, I64 b, U32 rgb, U32 alpha) {
    ring_plot(s, e, cx + a, cy + b, rgb, alpha);
    if (a) ring_plot(s, e, cx - a, cy + b, rgb, alpha);
    if (b) ring_plot(s, e, cx + a, cy - b, rgb, alpha);
    if (a && b) ring_plot(s, e, cx - a, cy - b, rgb, alpha);
}

static I64 far_side(I64 c, I64 n) {                      // the farthest of pixels 0..n-1 from c
    I64 a = c < 0 ? -c : c, b = (n - 1 > c) ? n - 1 - c : c - (n - 1);
    return a > b ? a : b;
}

// One pixel wide circle of radius r around the pixel (cx, cy): the midpoint
// algorithm, the 8 symmetric points of each step, every pixel once.
U0 surf_ring(Surface* s, I32 cx, I32 cy, I32 r, U32 rgb, U8 alpha) {
    if (!s || !s->px || r < 0 || s->w <= 0 || s->h <= 0) return;
    if ((I64)cx - r >= s->w || (I64)cx + r < 0 || (I64)cy - r >= s->h || (I64)cy + r < 0) return;
    I64 inner = (I64)r * 7 / 10 - 2;                     // every ring pixel is at least this far along x or y
    if (far_side(cx, s->w) < inner && far_side(cy, s->h) < inner) return;
    Extent e = { s->w, s->h, -1, -1 };
    I64 x = r, y = 0, d = 1 - (I64)r;
    while (y <= x) {
        ring_plot4(s, &e, cx, cy, x, y, rgb, alpha);
        if (x != y) ring_plot4(s, &e, cx, cy, y, x, rgb, alpha);
        y++;
        if (d < 0) d += 2 * y + 1;
        else { x--; d += 2 * (y - x) + 1; }
    }
    if (e.maxx >= 0) damaged(s, (I32)e.minx, (I32)e.miny, (I32)(e.maxx - e.minx + 1), (I32)(e.maxy - e.miny + 1));
}

U0 surf_mask(Surface* dst, I32 x, I32 y, const U8* mask, I32 w, I32 h, U32 mask_pitch, U32 rgb) {
    I32 ox = x, oy = y;
    if (!dst || !dst->px || !mask || !clip(dst, &x, &y, &w, &h)) return;
    for (I32 r = 0; r < h; r++) {
        U32* px = dst->px + (U64)(y + r) * dst->pitch + x;
        const U8* m = mask + (U64)(y - oy + r) * mask_pitch + (x - ox);
        for (I32 c = 0; c < w; c++) if (m[c]) px[c] = mix(px[c], rgb, m[c]);
    }
    damaged(dst, x, y, w, h);
}

U0 surf_blit_masked(Surface* dst, I32 x, I32 y, const Surface* src, const U8* mask, U32 mask_pitch) {
    I32 ox = x, oy = y, w = src ? src->w : 0, h = src ? src->h : 0;
    if (!dst || !dst->px || !src || !src->px || !mask || !clip(dst, &x, &y, &w, &h)) return;
    for (I32 r = 0; r < h; r++) {
        U32* px = dst->px + (U64)(y + r) * dst->pitch + x;
        const U32* sp = src->px + (U64)(y - oy + r) * src->pitch + (x - ox);
        const U8* m = mask + (U64)(y - oy + r) * mask_pitch + (x - ox);
        for (I32 c = 0; c < w; c++) if (m[c]) px[c] = mix(px[c], sp[c], m[c]);
    }
    damaged(dst, x, y, w, h);
}
