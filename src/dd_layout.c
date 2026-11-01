// ============================================================================
// YesOS Desktop - DolDoc layout and hit test (see doldoc.h). Lines of
// entries, wrapped at the window width, in document coordinates. Integer
// only; needs nothing from the kernel but types.h (the host test builds it
// that way), so the font cell is repeated here and must match core/include/font.h.
// ============================================================================

#include "doldoc.h"

#define DD_CW        8                 // FONT_WIDTH
#define DD_CH        16                // FONT_HEIGHT
#define DD_LINE      (DD_CH + 2)       // line height, as in the lab
#define DD_GAP       DD_CW             // after a button, link, checkbox, sprite, bar
#define DD_MIN_W     8
#define DD_SP_DEFAULT 24               // as in the parser

typedef struct {
    I32  width;
    I32  x, y;                         // where the next entry goes
    I32  lh;                           // height of the current line so far
    Bool used;                         // the current line holds an entry
} Lay;

static I32 text_len(const char* s) {
    I32 n = 0;
    while (n < DD_TEXT_MAX && s[n]) n++;
    return n;
}

static U0 brk(Lay* l) {
    l->y += l->lh;
    l->x = 0;
    l->lh = DD_LINE;
    l->used = FALSE;
}

static U0 zero(DdEntry* e) {
    e->x = e->y = 0;
    if (e->kind != DD_SPRITE) e->w = e->h = 0;   // a sprite keeps the size it asked for
}

static Bool clickable(const DdEntry* e) {
    return e->kind == DD_BUTTON || e->kind == DD_LINK || e->kind == DD_CHECK || e->kind == DD_TREE;
}

U0 dd_layout(Dd* d, I32 width) {
    if (!d) return;
    Lay l;
    l.width = width < DD_MIN_W ? DD_MIN_W : width;
    l.x = l.y = 0;
    l.lh = DD_LINE;
    l.used = FALSE;
    Bool folded = FALSE;

    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if (e->kind == DD_TREE) folded = e->collapsed;
        else if (folded) { zero(e); continue; }

        if (e->kind == DD_NEWLINE) {
            e->x = l.x < l.width ? l.x : l.width;
            e->y = l.y;
            e->w = 0;
            e->h = DD_CH;
            brk(&l);
            continue;
        }

        I32  w, h, gap = 0;
        Bool own_line = FALSE, wraps = FALSE;
        I32  len = text_len(e->text);
        switch (e->kind) {
        case DD_BUTTON: w = (len + 2) * DD_CW; h = DD_CH + 4; gap = DD_GAP; break;
        case DD_LINK:   w = len * DD_CW; h = DD_CH; gap = DD_GAP; break;
        case DD_CHECK:  w = (len + 4) * DD_CW; h = DD_LINE; gap = DD_GAP; break;
        case DD_TREE:   w = (len + 4) * DD_CW; h = DD_LINE; own_line = TRUE; break;
        case DD_SPRITE:
            if (e->w <= 0) e->w = DD_SP_DEFAULT;
            if (e->h <= 0) e->h = DD_SP_DEFAULT;
            w = e->w; h = e->h; gap = DD_GAP; break;
        case DD_BAR:    w = e->num > 0 ? e->num : 0; h = DD_CH; gap = DD_GAP; break;
        case DD_LIST:   w = l.width; h = (e->num > 0 ? e->num : 0) * DD_LINE; own_line = TRUE; break;
        default:        w = len * DD_CW; h = DD_CH; wraps = TRUE; break;   // TEXT, VALUE, ERROR
        }

        if (wraps && w > l.width) {                 // too wide for any line: break at the width
            if (l.used) brk(&l);
            I32 cols = l.width / DD_CW;
            I32 rows = (len + cols - 1) / cols;
            e->x = 0;
            e->y = l.y;
            e->w = cols * DD_CW;
            e->h = rows * DD_LINE - 2;
            l.y += rows * DD_LINE;
            continue;
        }
        if (l.used && (own_line || (I64)l.x + w > l.width)) brk(&l);
        e->x = l.x;
        e->y = l.y;
        e->w = w;
        e->h = h;
        l.x += w + gap;
        l.used = TRUE;
        if (h > l.lh) l.lh = h;
        if (own_line) brk(&l);
    }
    d->height = l.y + (l.used ? l.lh : 0);
}

DdEntry* dd_hit(Dd* d, I32 x, I32 y) {
    if (!d) return NULL;
    Bool folded = FALSE;
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if (e->kind == DD_TREE) folded = e->collapsed;     // the header itself stays visible
        else if (folded) continue;
        if (!clickable(e)) continue;
        if ((I64)x >= e->x && (I64)x < (I64)e->x + e->w && (I64)y >= e->y && (I64)y < (I64)e->y + e->h)
            return e;
    }
    return NULL;
}

Bool dd_toggle(Dd* d, DdEntry* e) {
    if (!d || !e || !d->count || e < d->e || e >= d->e + d->count) return FALSE;
    if (e->kind == DD_TREE) { e->collapsed = !e->collapsed; return TRUE; }
    if (e->kind == DD_CHECK) e->checked = !e->checked;
    return FALSE;
}
