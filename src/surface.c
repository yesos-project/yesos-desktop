// ============================================================================
// YesOS Desktop - drawing on surfaces (see surface.h). Integer only; rows are
// filled and copied by yesmath (core module "math": RVV when the hart has V).
// ============================================================================

#include "surface.h"
#include "font.h"
#include "yesmath.h"

// Clip (x, y, w, h) to the surface; FALSE if nothing is left. 64-bit inside,
// so a huge position or size cannot wrap around.
static Bool clip(const Surface* s, I32* x, I32* y, I32* w, I32* h) {
    I64 x0 = *x, y0 = *y, x1 = x0 + *w, y1 = y0 + *h;
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > s->w) x1 = s->w;
    if (y1 > s->h) y1 = s->h;
    if (x1 <= x0 || y1 <= y0) return FALSE;
    *x = (I32)x0; *y = (I32)y0; *w = (I32)(x1 - x0); *h = (I32)(y1 - y0);
    return TRUE;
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
