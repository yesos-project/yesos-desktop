// ============================================================================
// YesOS Desktop - window frames: rounded corners, the shadow, the title bar's
// ground (see frame.h). Corners and shadow are tables made once; drawing them
// is lookups, surf_mask and surf_blit_masked.
// ============================================================================

#include "frame.h"
#include "desktop.h"
#include "memory.h"

#define R FRAME_RADIUS
#define S FRAME_SHADOW
#define N (FRAME_RADIUS + FRAME_SHADOW)    // the shadow table's side: from there on there is no shadow

// The inside's corners (WIN_BORDER in) may only be partly covered where the border's corners are drawn.
_Static_assert(WIN_BORDER == 1, "frame.c draws a border one pixel wide");

enum { TL, TR, BL, BR };                    // the corners, each R x R, rows R bytes apart
#define CORNER(k) (s_corner + (k) * R * R)

static U8 s_square[4 * R * R] = { [0 ... 4 * R * R - 1] = 255 };   // no memory: square corners
static const U8* s_corner = s_square;
static const U8* s_shadow;                  // s_shadow[cy * N + cx]; NULL: no shadow

static I32 isqrt(I32 n) {
    I32 r = 0;
    while ((r + 1) * (r + 1) <= n) r++;
    return r;
}

static I64 max3(I64 a, I64 b, I64 c) { I64 m = a > b ? a : b; return m > c ? m : c; }

const U8* wframe_corners(U0) { return s_corner; }

Bool wframe_init(U0) {
    if (s_shadow) return TRUE;
    U8* m = (U8*)Malloc(4 * R * R + N * N);
    if (!m) return FALSE;
    // The top-left corner is surf_circle's coverage: drawn in blue 255 on black, a pixel's blue is its opacity.
    U32 px[R * R];
    Surface c = { px, R, R, R, NULL, NULL };
    surf_fill(&c, 0, 0, R, R, 0);
    surf_circle(&c, R, R, R, 0x0000FF);
    for (I32 j = 0; j < R; j++)
        for (I32 i = 0; i < R; i++) {
            U8 a = (U8)(px[j * R + i] & 255);
            m[TL * R * R + j * R + i] = a;
            m[TR * R * R + j * R + (R - 1 - i)] = a;
            m[BL * R * R + (R - 1 - j) * R + i] = a;
            m[BR * R * R + (R - 1 - j) * R + (R - 1 - i)] = a;
        }
    U8* sh = m + 4 * R * R;
    for (I32 cy = 0; cy < N; cy++)
        for (I32 cx = 0; cx < N; cx++) {
            I32 d = isqrt(cx * cx + cy * cy) - R;
            if (d < 0) d = 0;
            sh[cy * N + cx] = d < S ? (U8)(FRAME_SHADOW_ALPHA * (S - d) * (S - d) / (S * S)) : 0;
        }
    s_corner = m;
    s_shadow = sh;
    return TRUE;
}

// A side n pixels long: its corner part at the start (lo) and at the end (hi). They meet in the middle
// when n < 2R, so no pixel is in both.
static I32 lo_part(I32 n) { return n < 2 * R ? (n + 1) / 2 : R; }
static I32 hi_part(I32 n) { return n < 2 * R ? n / 2 : R; }

static Bool meets(const Surface* v, I64 x, I64 y, I64 w, I64 h) {
    return x < v->w && y < v->h && x + w > 0 && y + h > 0;
}

// The pixels [x0, x1) of row py darkened by the shadow of the window (X, w), cy from its rows.
static U0 shadow_run(Surface* v, I64 py, I64 x0, I64 x1, I64 X, I64 w, I64 cy) {
    if (x1 <= x0 || x1 <= 0 || x0 >= v->w) return;
    U8 m[R + S];                            // a run is at most S outside and R inside
    for (I64 px = x0; px < x1; px++) {
        I64 cx = max3(X + R - px, px - (X + w - 1 - R), 0);
        m[px - x0] = cx < N ? s_shadow[cy * N + cx] : 0;
    }
    surf_mask(v, (I32)x0, (I32)py, m, (I32)(x1 - x0), 1, (U32)(x1 - x0), 0x000000);
}

U0 wframe_shadow(Surface* v, I32 x, I32 y, I32 w, I32 h) {
    if (!s_shadow || !v || !v->px || w <= 0 || h <= 0) return;
    I64 X = x, Y = y;
    if (!meets(v, X - S, Y - S, (I64)w + 2 * S, (I64)h + 2 * S)) return;
    I64 lw = lo_part(w), rw = hi_part(w);
    I64 y0 = Y - S < 0 ? 0 : Y - S, y1 = Y + h + S > v->h ? v->h : Y + h + S;
    for (I64 py = y0; py < y1; py++) {
        I64 cy = max3(Y + R - py, py - (Y + h - 1 - R), 0);
        if (cy >= N) continue;
        Bool inside = py >= Y && py < Y + h;
        I64 dy = py - Y < Y + h - 1 - py ? py - Y : Y + h - 1 - py;
        if (inside && dy >= R) {            // beside the straight sides: the body is opaque between
            shadow_run(v, py, X - S, X, X, w, cy);
            shadow_run(v, py, X + w, X + w + S, X, w, cy);
            continue;
        }
        shadow_run(v, py, X - S, X + lw, X, w, cy);   // the corners, inside the window too
        shadow_run(v, py, X + w - rw, X + w + S, X, w, cy);
        U8 a = s_shadow[cy * N];
        if (!inside && a && lw + rw < w)    // above or below the straight sides: one opacity
            surf_tint(v, (I32)(X + lw), (I32)py, (I32)(w - lw - rw), 1, 0x000000, a);
    }
}

// The four corners of the w x h rounded rectangle at (x, y), rgb through their coverage.
static U0 corners(Surface* v, I32 x, I32 y, I32 w, I32 h, U32 rgb) {
    I32 lw = lo_part(w), rw = hi_part(w), th = lo_part(h), bh = hi_part(h);
    surf_mask(v, x, y, CORNER(TL), lw, th, R, rgb);
    surf_mask(v, x + w - rw, y, CORNER(TR) + (R - rw), rw, th, R, rgb);
    surf_mask(v, x, y + h - bh, CORNER(BL) + (R - bh) * R, lw, bh, R, rgb);
    surf_mask(v, x + w - rw, y + h - bh, CORNER(BR) + (R - bh) * R + (R - rw), rw, bh, R, rgb);
}

// Row i of an h-row gradient, as surf_gradient_v.
static U32 row_colour(U32 top, U32 bottom, I32 i, I32 h) {
    if (h <= 1) return top;
    U32 c = 0;
    for (I32 sh = 0; sh <= 16; sh += 8) {
        I32 t = (I32)((top >> sh) & 255), b = (I32)((bottom >> sh) & 255);
        c |= (U32)(t + (b - t) * i / (h - 1)) << sh;
    }
    return c;
}

U0 wframe_body(Surface* v, I32 x, I32 y, I32 w, I32 h, Bool focused) {
    if (!v || !v->px || w <= 2 * WIN_BORDER || h <= 2 * WIN_BORDER + WIN_TITLE_H) return;
    if (!meets(v, x, y, w, h)) return;
    U32 border = focused ? WIN_BORDER_RGB : WIN_BORDER_OFF_RGB;
    U32 top = focused ? WIN_TITLE_TOP : WIN_TITLE_OFF_TOP, bottom = focused ? WIN_TITLE_BOTTOM : WIN_TITLE_OFF_BOTTOM;
    I32 lw = lo_part(w), rw = hi_part(w), th = lo_part(h), bh = hi_part(h);
    corners(v, x, y, w, h, border);         // the border: its corners and straight sides
    surf_fill(v, x + lw, y, w - lw - rw, WIN_BORDER, border);
    surf_fill(v, x + lw, y + h - WIN_BORDER, w - lw - rw, WIN_BORDER, border);
    surf_fill(v, x, y + th, WIN_BORDER, h - th - bh, border);
    surf_fill(v, x + w - WIN_BORDER, y + th, WIN_BORDER, h - th - bh, border);
    // The title bar: the inside's top rows, its corners through the coverage.
    I32 ix = x + WIN_BORDER, iy = y + WIN_BORDER, iw = w - 2 * WIN_BORDER, ih = h - 2 * WIN_BORDER;
    I32 ilw = lo_part(iw), irw = hi_part(iw), ith = lo_part(ih);
    for (I32 r = 0; r < WIN_TITLE_H; r++) {
        if (iy + r < 0) continue;
        if (iy + r >= v->h) break;
        U32 c = row_colour(top, bottom, r, WIN_TITLE_H);
        if (r < ith) {
            surf_mask(v, ix, iy + r, CORNER(TL) + r * R, ilw, 1, R, c);
            surf_fill(v, ix + ilw, iy + r, iw - ilw - irw, 1, c);
            surf_mask(v, ix + iw - irw, iy + r, CORNER(TR) + r * R + (R - irw), irw, 1, R, c);
        } else {
            surf_fill(v, ix, iy + r, iw, 1, c);
        }
    }
    surf_tint(v, x + WIN_HILITE_INSET, iy, w - 2 * WIN_HILITE_INSET, 1, WIN_HILITE_RGB, WIN_HILITE_ALPHA);
}

U0 wframe_contents(Surface* v, I32 x, I32 y, I32 w, I32 h, const Surface* c) {
    if (!v || !v->px || !c || !c->px || !meets(v, x, y, w, h)) return;
    I32 cx = x + WIN_BORDER, cy = y + WIN_BORDER + WIN_TITLE_H, cw = c->w, ch = c->h;
    I32 bh = hi_part(WIN_TITLE_H + ch), lw = lo_part(cw), rw = hi_part(cw);   // the inside's bottom corners
    if (ch < bh) {
        surf_blit(v, cx, cy, c);
        return;
    }
    Surface part = surf_view(c, 0, 0, cw, ch - bh);
    surf_blit(v, cx, cy, &part);
    part = surf_view(c, lw, ch - bh, cw - lw - rw, bh);
    surf_blit(v, cx + lw, cy + ch - bh, &part);
    part = surf_view(c, 0, ch - bh, lw, bh);
    surf_blit_masked(v, cx, cy + ch - bh, &part, CORNER(BL) + (R - bh) * R, R);
    part = surf_view(c, cw - rw, ch - bh, rw, bh);
    surf_blit_masked(v, cx + cw - rw, cy + ch - bh, &part, CORNER(BR) + (R - bh) * R + (R - rw), R);
}
