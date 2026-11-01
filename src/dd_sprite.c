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
    if (!s || !s->px || id < DD_SP_CROSS || id > DD_SP_AUDIO || w < 1 || h < 1) return;
    if (w > SP_MAX) w = SP_MAX;
    if (h > SP_MAX) h = SP_MAX;
    I64 x0 = x < 0 ? 0 : x, y0 = y < 0 ? 0 : y;                   // the box cut to the surface
    I64 x1 = (I64)x + w, y1 = (I64)y + h;
    if (x1 > s->w) x1 = s->w;
    if (y1 > s->h) y1 = s->h;
    if (x1 <= x0 || y1 <= y0) return;
    Surface v = surf_view(s, (I32)x0, (I32)y0, (I32)(x1 - x0), (I32)(y1 - y0));
    Pen p = { &v, (I32)((I64)x - x0), (I32)((I64)y - y0), w, h, fg };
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
