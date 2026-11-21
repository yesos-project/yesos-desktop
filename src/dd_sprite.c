// ============================================================================
// YesOS Desktop - DolDoc sprites (see doldoc.h). Small vector pictures drawn
// with surf_line and surf_fill only, in the box they are given; the shapes
// are the lab's (yesos-lab/doldoc/doldoc_bezier.c, bezier_draw_doc_sprite and
// bezier_draw_app_icon) drawn afresh. The torus keeps the lab's cubic curves,
// evaluated by de Casteljau in Q16.16 integers. Integer only; it needs
// nothing from the kernel but surface.h and types.h (the host test builds it).
//
// Every shape is written in the box's own coordinates (0,0 is its top-left
// corner, W x H its size) on a view of the surface already cut to the box, so
// nothing can land outside the box or the surface, whatever the position,
// and a position or size that wraps cannot happen: a box off the surface is
// refused before anything is computed, and the sides count at most 4096.
// Divisions are of positive numbers only, so C and a model agree.
// ============================================================================

#include "doldoc.h"
#include "theme.h"

#define SP_MAX      4096                // longest side taken
#define SP_YELLOW   0x00FFFF55          // the halo
#define SP_WHITE    0x00FFFFFF
#define SP_NODE     0x002AA6C8          // the torus's momentum node
#define SP_SCREEN   0x00030D1A          // the terminal's screen
#define SP_PHOSPHOR 0x0038BDF8          // its prompt
#define SP_STEPS    16                  // segments per curve

typedef struct {
    Surface* v;                         // the box cut to the surface
    I32      ox, oy;                    // where the box's corner is in v (0 or negative)
    I32      W, H;
    U32      fg;
} Pen;

static U0 fill(Pen* p, I32 x, I32 y, I32 w, I32 h, U32 c) {
    surf_fill(p->v, x + p->ox, y + p->oy, w, h, c);
}

static U0 line(Pen* p, I32 x0, I32 y0, I32 x1, I32 y1, U32 c) {
    surf_line(p->v, x0 + p->ox, y0 + p->oy, x1 + p->ox, y1 + p->oy, c);
}

static U0 outline(Pen* p, I32 x, I32 y, I32 w, I32 h, U32 c) {
    fill(p, x, y, w, 1, c);
    fill(p, x, y + h - 1, w, 1, c);
    fill(p, x, y, 1, h, c);
    fill(p, x + w - 1, y, 1, h, c);
}

typedef struct { I64 x, y; } Pt;        // Q16.16

static Pt lerp(Pt a, Pt b, I64 t) {
    I64 u = 65536 - t;
    Pt r = { (u * a.x + t * b.x) >> 16, (u * a.y + t * b.y) >> 16 };
    return r;
}

// The cubic p0..p3 as SP_STEPS lines (de Casteljau, t = i / SP_STEPS).
static U0 curve(Pen* p, I32 x0, I32 y0, I32 x1, I32 y1, I32 x2, I32 y2, I32 x3, I32 y3, U32 c) {
    Pt a = { (I64)x0 * 65536, (I64)y0 * 65536 }, b = { (I64)x1 * 65536, (I64)y1 * 65536 };
    Pt d = { (I64)x2 * 65536, (I64)y2 * 65536 }, e = { (I64)x3 * 65536, (I64)y3 * 65536 };
    I32 px = x0, py = y0;
    for (I32 i = 1; i <= SP_STEPS; i++) {
        I64 t = (I64)i * (65536 / SP_STEPS);
        Pt q0 = lerp(a, b, t), q1 = lerp(b, d, t), q2 = lerp(d, e, t);
        Pt r0 = lerp(q0, q1, t), r1 = lerp(q1, q2, t);
        Pt s = lerp(r0, r1, t);
        I32 sx = (I32)(s.x >> 16), sy = (I32)(s.y >> 16);
        line(p, px, py, sx, sy, c);
        px = sx; py = sy;
    }
}

// ---- the 32 x 32 icons (the reference's, drawn afresh with the surface primitives) ---------------

// The part (x, y, w, h) of the pen's box as a view of the surface, and where (x, y) is in that view
// (0, or negative when the surface cuts it).
static Surface sub(Pen* p, I32 x, I32 y, I32 w, I32 h, I32* sx, I32* sy) {
    I32 X = x + p->ox, Y = y + p->oy;
    *sx = X < 0 ? X : 0;
    *sy = Y < 0 ? Y : 0;
    return surf_view(p->v, X, Y, w, h);
}

static U0 grad(Pen* p, I32 x, I32 y, I32 w, I32 h, U32 top, U32 bottom) {
    surf_gradient_v(p->v, x + p->ox, y + p->oy, w, h, top, bottom);
}

static U0 disc(Pen* p, I32 cx, I32 cy, I32 r, U32 c) { surf_circle(p->v, cx + p->ox, cy + p->oy, r, c); }

static U0 shade(Pen* p, I32 x, I32 y, I32 w, I32 h, U32 c, U8 a) { surf_tint(p->v, x + p->ox, y + p->oy, w, h, c, a); }

// A CRT: a bordered screen with a gradient, a ">_" prompt in the accent, a stand.
static U0 ic_terminal(Pen* p) {
    fill(p, 1, 3, 30, 24, THEME_BORDER);
    grad(p, 2, 4, 28, 22, THEME_DEEP, THEME_CARD);
    for (I32 d = 0; d < 2; d++) {
        line(p, 6 + d, 9, 10 + d, 13, THEME_ACCENT);
        line(p, 10 + d, 13, 6 + d, 17, THEME_ACCENT);
    }
    fill(p, 14, 16, 8, 2, THEME_ACCENT);
    fill(p, 12, 27, 8, 2, THEME_BORDER);
    fill(p, 9, 29, 14, 1, THEME_BORDER);
}

// A folder: the back and its tab darkened, the front flap in amber with a light edge.
static U0 ic_files(Pen* p) {
    fill(p, 3, 6, 11, 4, THEME_AMBER);
    fill(p, 3, 9, 26, 18, THEME_AMBER);
    shade(p, 3, 6, 26, 21, THEME_DEEP, 90);
    fill(p, 3, 12, 26, 15, THEME_AMBER);
    shade(p, 3, 12, 26, 1, 0xFFFFFF, 70);
}

// A speaker and two sound waves (circles cut to their right-hand part).
static U0 ic_audio(Pen* p) {
    fill(p, 4, 12, 6, 8, p->fg);
    for (I32 c = 0; c < 8; c++) {
        I32 top = 12 - c * 6 / 7, bot = 20 + c * 6 / 7;
        fill(p, 10 + c, top, 1, bot - top, p->fg);
    }
    I32 sx, sy;
    Surface w = sub(p, 20, 2, 12, 28, &sx, &sy);
    surf_ring(&w, 14 - 20 + sx, 16 - 2 + sy, 7, THEME_ACCENT, 255);
    surf_ring(&w, 14 - 20 + sx, 16 - 2 + sy, 11, THEME_ACCENT, 255);
}

// A chip: a raised square in a border, four pins a side, an accent core.
static U0 ic_system(Pen* p) {
    fill(p, 8, 8, 16, 16, THEME_BORDER);
    fill(p, 9, 9, 14, 14, THEME_RAISED);
    for (I32 i = 0; i < 4; i++) {
        I32 q = 10 + 4 * i;
        fill(p, q, 4, 2, 4, p->fg);
        fill(p, q, 24, 2, 4, p->fg);
        fill(p, 4, q, 4, 2, p->fg);
        fill(p, 24, q, 4, 2, p->fg);
    }
    disc(p, 16, 16, 4, THEME_ACCENT);
}

// A clock face: a ring, four ticks, two hands, an accent hub. A picture, not the time.
static U0 ic_clock(Pen* p) {
    disc(p, 16, 16, 14, THEME_BORDER);
    disc(p, 16, 16, 12, THEME_CARD);
    fill(p, 15, 5, 2, 3, p->fg);
    fill(p, 15, 24, 2, 3, p->fg);
    fill(p, 5, 15, 3, 2, p->fg);
    fill(p, 24, 15, 3, 2, p->fg);
    line(p, 16, 16, 16, 7, p->fg);
    line(p, 16, 16, 22, 12, p->fg);
    disc(p, 16, 16, 2, THEME_ACCENT);
}

// YesOS: a Y, three pixels thick, cut out of an accent disc.
static U0 ic_logo(Pen* p) {
    disc(p, 16, 16, 14, THEME_ACCENT);
    for (I32 d = -1; d <= 1; d++) {
        line(p, 10 + d, 8, 16 + d, 16, THEME_DEEP);
        line(p, 22 + d, 8, 16 + d, 16, THEME_DEEP);
    }
    fill(p, 15, 16, 3, 9, THEME_DEEP);
}

// Any window: a frame, a title bar with two buttons, three lines of text.
static U0 ic_generic(Pen* p) {
    fill(p, 3, 5, 26, 22, THEME_BORDER);
    fill(p, 4, 6, 24, 20, THEME_CARD);
    grad(p, 4, 6, 24, 5, THEME_RAISED, THEME_CARD);
    fill(p, 22, 8, 2, 2, THEME_AMBER);
    fill(p, 25, 8, 2, 2, THEME_RUBY);
    fill(p, 7, 14, 14, 1, THEME_MUTED);
    fill(p, 7, 18, 18, 1, THEME_MUTED);
    fill(p, 7, 22, 10, 1, THEME_MUTED);
}

// The lab's temple cross: a halo, a beam, a crossbar, a star.
static U0 sp_cross(Pen* p) {
    static const I32 ring[8][2] = { {10, 0}, {7, 7}, {0, 10}, {-7, 7}, {-10, 0}, {-7, -7}, {0, -10}, {7, -7} };
    I32 cx = p->W / 2, hy = p->H / 2 - p->H / 6, r = p->W / 4;
    if (r >= 2) {
        for (I32 k = 0; k < 8; k++) {
            const I32* a = ring[k];
            const I32* b = ring[(k + 1) & 7];
            I32 x0 = cx + (a[0] < 0 ? -(r * -a[0] / 10) : r * a[0] / 10), y0 = hy + (a[1] < 0 ? -(r * -a[1] / 10) : r * a[1] / 10);
            I32 x1 = cx + (b[0] < 0 ? -(r * -b[0] / 10) : r * b[0] / 10), y1 = hy + (b[1] < 0 ? -(r * -b[1] / 10) : r * b[1] / 10);
            line(p, x0, y0, x1, y1, SP_YELLOW);
        }
    }
    fill(p, cx - 2, 2, 4, p->H - 4, p->fg);
    fill(p, 3, p->H / 3, p->W - 6, 4, p->fg);
    fill(p, cx, p->H / 3 + 1, 1, 1, SP_WHITE);
}

// The lab's symplectic torus: two cubic arcs round a node.
static U0 sp_torus(Pen* p) {
    I32 W = p->W, H = p->H, cx = W / 2, cy = H / 2;
    curve(p, 2, cy, 4, 2, W - 4, 2, W - 2, cy, p->fg);
    curve(p, W - 2, cy, W - 4, H - 2, 4, H - 2, 2, cy, p->fg);
    fill(p, cx - 1, cy - 2, 3, 5, SP_NODE);
    fill(p, cx - 2, cy - 1, 5, 3, SP_NODE);
}

static U0 sp_check(Pen* p, Bool on) {
    I32 W = p->W, H = p->H;
    outline(p, 0, 0, W, H, p->fg);
    if (on) {                                                      // a mark two pixels thick
        for (I32 d = 0; d < 2; d++) {
            line(p, 3 + d, H / 2, W / 2 - 1 + d, H - 5, p->fg);
            line(p, W / 2 - 1 + d, H - 5, W - 4 + d, 4, p->fg);
        }
    }
}

static U0 sp_tree(Pen* p, Bool open) {
    I32 W = p->W, H = p->H;
    outline(p, 1, 2, W - 2, H - 4, p->fg);
    line(p, 3, H / 2, W - 4, H / 2, p->fg);
    if (!open) line(p, W / 2, 4, W / 2, H - 5, p->fg);
}

// The lab's CRT: a frame, a dark screen, a ">_" prompt, a stand.
static U0 sp_terminal(Pen* p) {
    I32 W = p->W, H = p->H, mw = W - 4, mh = H - 4;
    I32 sx = 5, sy = 5, sw = mw - 6, sh = mh - 7;
    if (sh < 0) sh = 0;
    I32 my = sy + sh / 2;
    outline(p, 2, 2, mw, mh, p->fg);
    fill(p, sx, sy, sw, sh, SP_SCREEN);
    line(p, sx + 3, my - 2, sx + 7, my, SP_PHOSPHOR);
    line(p, sx + 7, my, sx + 3, my + 2, SP_PHOSPHOR);
    line(p, sx + 10, my + 2, sx + 15, my + 2, SP_PHOSPHOR);
    fill(p, W / 2 - 3, H - 4, 6, 2, p->fg);
}

// A folder: a tab, a body, three index lines.
static U0 sp_files(Pen* p) {
    I32 W = p->W, H = p->H;
    fill(p, 2, 3, W / 3, 3, p->fg);
    outline(p, 2, 5, W - 4, H - 9, p->fg);
    for (I32 k = 0; k < 3; k++) line(p, 5, 9 + 3 * k, W - 6, 9 + 3 * k, p->fg);
}

// The lab's speaker: a box and a cone that opens to the right.
static U0 sp_audio(Pen* p) {
    I32 W = p->W, H = p->H, bx = 3, by = H / 4, bw = W / 3, bh = H / 2;
    I32 cw = W - 4 - (bx + bw);
    I32 up = by > 2 ? by - 2 : 0, down = H - 2 > by + bh ? H - 2 - (by + bh) : 0;
    fill(p, bx, by, bw, bh, p->fg);
    for (I32 c = 0; c < cw; c++) {
        I32 top = by - up * c / cw, bot = by + bh + down * c / cw;
        fill(p, bx + bw + c, top, 1, bot - top, p->fg);
    }
}

U0 dd_sprite(Surface* s, U32 id, I32 x, I32 y, I32 w, I32 h, U32 fg) {
    if (!s || !s->px || id < DD_SP_CROSS || id > DD_SP_LAST || w < 1 || h < 1) return;
    if (w > SP_MAX) w = SP_MAX;
    if (h > SP_MAX) h = SP_MAX;
    I64 x0 = x < 0 ? 0 : x, y0 = y < 0 ? 0 : y;                   // the box cut to the surface
    I64 x1 = (I64)x + w, y1 = (I64)y + h;
    if (x1 > s->w) x1 = s->w;
    if (y1 > s->h) y1 = s->h;
    if (x1 <= x0 || y1 <= y0) return;
    Surface v = surf_view(s, (I32)x0, (I32)y0, (I32)(x1 - x0), (I32)(y1 - y0));
    Pen p = { &v, (I32)((I64)x - x0), (I32)((I64)y - y0), w, h, fg };
    Bool icon = id >= DD_SP_SYSTEM || ((id == DD_SP_TERMINAL || id == DD_SP_FILES || id == DD_SP_AUDIO) && w >= DD_ICON && h >= DD_ICON);
    if (icon) {                                                    // the 32 x 32 picture, centred in the box
        p.ox += w >= DD_ICON ? (w - DD_ICON) / 2 : -((DD_ICON - w) / 2);
        p.oy += h >= DD_ICON ? (h - DD_ICON) / 2 : -((DD_ICON - h) / 2);
        p.W = p.H = DD_ICON;
        switch (id) {
        case DD_SP_TERMINAL: ic_terminal(&p); break;
        case DD_SP_FILES:    ic_files(&p); break;
        case DD_SP_AUDIO:    ic_audio(&p); break;
        case DD_SP_SYSTEM:   ic_system(&p); break;
        case DD_SP_CLOCK:    ic_clock(&p); break;
        case DD_SP_LOGO:     ic_logo(&p); break;
        default:             ic_generic(&p); break;
        }
        if (s->damage) s->damage(s, (I32)x0, (I32)y0, (I32)(x1 - x0), (I32)(y1 - y0));
        return;
    }
    switch (id) {
    case DD_SP_CROSS:     sp_cross(&p); break;
    case DD_SP_TORUS:     sp_torus(&p); break;
    case DD_SP_CHECK_ON:  sp_check(&p, TRUE); break;
    case DD_SP_CHECK_OFF: sp_check(&p, FALSE); break;
    case DD_SP_TREE_OPEN: sp_tree(&p, TRUE); break;
    case DD_SP_TREE_SHUT: sp_tree(&p, FALSE); break;
    case DD_SP_TERMINAL:  sp_terminal(&p); break;
    case DD_SP_FILES:     sp_files(&p); break;
    case DD_SP_AUDIO:     sp_audio(&p); break;
    default: return;
    }
    if (s->damage) s->damage(s, (I32)x0, (I32)y0, (I32)(x1 - x0), (I32)(y1 - y0));
}
