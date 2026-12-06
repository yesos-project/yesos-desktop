// ============================================================================
// YesOS Desktop - DolDoc sprites (see doldoc.h). The app icons and the torus
// are bitmaps (dd_icons.h, generated from art/icons/ by tools/gen_icons.py)
// blended in with surf_blit_masked; the checkbox and tree marks are small
// vector pictures drawn with surf_line and surf_fill only, in the box they
// are given. Integer only; it needs nothing from the kernel but surface.h
// and types.h (the host test builds it).
//
// Every shape is written in the box's own coordinates (0,0 is its top-left
// corner, W x H its size) on a view of the surface already cut to the box, so
// nothing can land outside the box or the surface, whatever the position,
// and a position or size that wraps cannot happen: a box off the surface is
// refused before anything is computed, and the sides count at most 4096.
// Divisions are of positive numbers only, so C and a model agree.
// ============================================================================

#include "doldoc.h"
#include "dd_icons.h"

#define SP_MAX      4096                // longest side taken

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

// The icon for id at the size the box takes (DD_ICON_BIG when both sides are at least that, else
// DD_ICON_SMALL), centred in the box as the pen's offset says, blended in; the view cuts it to the
// box. FALSE if id has no bitmap.
static Bool icon(Pen* p, U32 id) {
    const DdIcon* ic = 0;
    for (U32 i = 0; i < DD_ICON_COUNT; i++) if (dd_icons[i].id == id) ic = &dd_icons[i];
    if (!ic) return FALSE;
    Bool big = p->W >= DD_ICON_BIG && p->H >= DD_ICON_BIG;
    I32 S = big ? DD_ICON_BIG : DD_ICON_SMALL;
    Surface src = { (U32*)(big ? ic->rgb32 : ic->rgb16), S, S, (U32)S, 0, 0 };
    I32 x = p->ox + (p->W >= S ? (p->W - S) / 2 : -((S - p->W) / 2));
    I32 y = p->oy + (p->H >= S ? (p->H - S) / 2 : -((S - p->H) / 2));
    surf_blit_masked(p->v, x, y, &src, big ? ic->a32 : ic->a16, (U32)S);
    return TRUE;
}

U0 dd_sprite(Surface* s, U32 id, I32 x, I32 y, I32 w, I32 h, U32 fg) {
    if (!s || !s->px || id < DD_SP_COUNTER || id > DD_SP_LAST || w < 1 || h < 1) return;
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
    case DD_SP_CHECK_ON:  sp_check(&p, TRUE); break;
    case DD_SP_CHECK_OFF: sp_check(&p, FALSE); break;
    case DD_SP_TREE_OPEN: sp_tree(&p, TRUE); break;
    case DD_SP_TREE_SHUT: sp_tree(&p, FALSE); break;
    default: if (!icon(&p, id)) return; break;
    }
    if (s->damage) s->damage(s, (I32)x0, (I32)y0, (I32)(x1 - x0), (I32)(y1 - y0));
}
