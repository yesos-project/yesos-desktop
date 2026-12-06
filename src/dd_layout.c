// ============================================================================
// YesOS Desktop - DolDoc layout and hit test (see doldoc.h). Lines of
// entries, wrapped at the window width, in document coordinates; with
// d->justify, paragraphs of text are set by dd_justify. Integer only; needs
// nothing from the kernel but types.h, Malloc and Free (the host test builds
// it that way), so the font cell is repeated here and must match core/include/font.h.
// ============================================================================

#include "doldoc.h"
#include "memory.h"

#define DD_CW        8                 // FONT_WIDTH
#define DD_CH        16                // FONT_HEIGHT
#define DD_LINE      (DD_CH + 2)       // line height, as in the lab
#define DD_GAP       DD_CW             // after a button, link, checkbox, sprite, bar
#define DD_MIN_W     8
#define DD_SP_DEFAULT 24               // as in the parser
#define DD_PILL_H    (DD_CH + 1)       // a badge's pill: 17 rows (dd_paint.c)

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

// A sprite or a value with an action is clickable too (a dock icon, a badge).
static Bool clickable(const DdEntry* e) {
    return e->kind == DD_BUTTON || e->kind == DD_LINK || e->kind == DD_CHECK || e->kind == DD_TREE ||
           ((e->kind == DD_SPRITE || e->kind == DD_VALUE) && e->action[0]);
}

// Justification keeps the entries as they are and records where each word
// went in d->segs (one piece per run of non-space characters of an entry), so
// hit testing and repainting see the same entries as without it.
//
// The paragraph that starts at entry i (consecutive TEXT entries, not folded,
// starting a line) is set if it can be: every word at most `width` wide and at
// most DD_MAX_WORDS of them, the pieces fit what dd_layout allocated. *end is
// one past the paragraph either way. FALSE (nothing written) means "wrap it as
// usual".
static Bool set_paragraph(Dd* d, Lay* l, U32 i, U32* end) {
    static U16 word_w[DD_MAX_WORDS];
    static U16 line_end[DD_MAX_WORDS];
    static U32 word_seg[DD_MAX_WORDS + 1];           // first piece of each word
    U32 j = i;
    while (j < d->count && d->e[j].kind == DD_TEXT) j++;
    *end = j;

    U32 words = 0, pieces = 0;
    Bool glue = FALSE;                               // the last character seen was not a space
    I64 wpx = 0;
    for (U32 k = i; k < j; k++) {
        const DdEntry* e = &d->e[k];
        I32 tl = text_len(e->text), pos = 0;
        while (pos < tl) {
            if (e->text[pos] == ' ') { pos++; glue = FALSE; continue; }
            I32 run = 0;
            while (pos + run < tl && e->text[pos + run] != ' ') run++;
            if (d->nsegs + pieces >= d->capsegs) return FALSE;
            if (!(glue && pos == 0)) {               // a new word (else it goes on the one before)
                if (words) word_w[words - 1] = (U16)wpx;
                if (words >= DD_MAX_WORDS) return FALSE;
                word_seg[words++] = d->nsegs + pieces;
                wpx = 0;
            }
            wpx += (I64)run * DD_CW;
            if (wpx > l->width || wpx > 65535) return FALSE;        // a word wider than the window: wrapped as before
            DdSeg* g = &d->segs[d->nsegs + pieces++];
            g->entry = k; g->off = (U16)pos; g->len = (U16)run; g->x = 0; g->y = 0;
            pos += run;
            glue = pos == tl;
        }
    }
    if (!words) return FALSE;
    word_w[words - 1] = (U16)wpx;
    word_seg[words] = d->nsegs + pieces;

    U32 lines = dd_justify(word_w, words, l->width, DD_CW, line_end);
    if (!lines) return FALSE;

    // Place the words: spare pixels to the first gaps of every line but the last.
    U32 a = 0;
    I32 x = 0;
    for (U32 ln = 0; ln < lines; ln++) {
        U32 b = line_end[ln];
        I64 natural = (I64)(b - a - 1) * DD_CW;
        for (U32 w = a; w < b; w++) natural += word_w[w];
        U32 gaps = b - a - 1;
        I64 spare = l->width - natural;
        I32 q = 0, r = 0;
        if (ln + 1 < lines && gaps && spare > 0) { q = (I32)(spare / gaps); r = (I32)(spare % gaps); }
        x = 0;
        for (U32 w = a; w < b; w++) {
            for (U32 g = word_seg[w]; g < word_seg[w + 1]; g++) {
                DdSeg* sg = &d->segs[g];
                sg->x = x;
                sg->y = l->y + (I32)ln * DD_LINE;
                x += sg->len * DD_CW;
            }
            if (w + 1 < b) x += DD_CW + q + ((w - a) < (U32)r ? 1 : 0);
        }
        a = b;
    }

    // The entries: the box of their pieces, and which pieces are theirs (the pieces are in entry order).
    U32 g = d->nsegs;
    for (U32 k = i; k < j; k++) {
        DdEntry* e = &d->e[k];
        e->seg0 = g;
        e->segn = 0;
        I32 x0 = 0, y0 = l->y, x1 = 0, y1 = l->y;
        while (g < d->nsegs + pieces && d->segs[g].entry == k) {
            const DdSeg* sg = &d->segs[g++];
            if (!e->segn) { x0 = sg->x; y0 = sg->y; x1 = sg->x + sg->len * DD_CW; y1 = sg->y + DD_CH; }
            e->segn++;
            if (sg->x < x0) x0 = sg->x;
            if (sg->x + sg->len * DD_CW > x1) x1 = sg->x + sg->len * DD_CW;
            if (sg->y + DD_CH > y1) y1 = sg->y + DD_CH;
        }
        e->x = x0; e->y = y0; e->w = x1 - x0; e->h = y1 - y0;
    }
    d->nsegs += pieces;

    // What follows continues the last line, as plain text would: after trailing spaces.
    const DdSeg* lastg = &d->segs[d->nsegs - 1];
    I32 trailing = text_len(d->e[lastg->entry].text) - (lastg->off + lastg->len);
    for (U32 k = lastg->entry + 1; k < j; k++) trailing += text_len(d->e[k].text);
    l->y += (I32)(lines - 1) * DD_LINE;
    l->x = x + trailing * DD_CW;
    l->lh = DD_LINE;
    l->used = TRUE;
    return TRUE;
}

U0 dd_layout(Dd* d, I32 width) {
    if (!d) return;
    if (d->segs) { Free(d->segs); d->segs = NULL; }
    d->nsegs = d->capsegs = 0;
    for (U32 i = 0; i < d->count; i++) d->e[i].seg0 = d->e[i].segn = 0;
    if (d->justify) {                                // room for a piece per run of non-space characters
        U32 runs = 0;
        for (U32 i = 0; i < d->count && runs <= DD_MAX_SEGS; i++) {
            if (d->e[i].kind != DD_TEXT) continue;
            I32 tl = text_len(d->e[i].text);
            for (I32 k = 0; k < tl; k++) if (d->e[i].text[k] != ' ' && (k == 0 || d->e[i].text[k - 1] == ' ')) runs++;
        }
        if (runs && runs <= DD_MAX_SEGS) {
            d->segs = (DdSeg*)Malloc((size_t)runs * sizeof(DdSeg));
            if (d->segs) d->capsegs = runs;
        }
    }
    U32 plain_until = 0;                             // entries before this were refused a justified setting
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

        if (e->kind == DD_TEXT && d->capsegs && !l.used && i >= plain_until) {
            U32 end;
            if (set_paragraph(d, &l, i, &end)) { i = end - 1; continue; }
            plain_until = end;
        }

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
        I32  len = e->kind == DD_VALUE && e->num > 0 ? e->num : text_len(e->text);   // VAL: the characters it reserves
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
        case DD_VALUE:
            if (e->action[0]) { w = (len + 2) * DD_CW; h = DD_PILL_H; gap = DD_GAP; break; }   // a badge: never wraps
            w = len * DD_CW; h = DD_CH; wraps = TRUE; break;
        case DD_LIST:   w = l.width; h = (e->num > 0 ? e->num : 0) * DD_LINE; own_line = TRUE; break;
        case DD_CLOCK:  w = h = e->num; gap = DD_GAP; break;
        case DD_GAUGE:  w = e->num > DD_GAUGE_W_MIN ? e->num : DD_GAUGE_W_MIN; h = e->num + DD_GAUGE_TEXT_H; gap = DD_GAP; break;
        case DD_SPECTRUM: w = l.width; h = e->ah; own_line = TRUE; break;
        case DD_SCOPE:
            if (e->aw > 0) { w = e->aw; h = e->ah; gap = DD_GAP; break; }
            w = l.width; h = e->ah; own_line = TRUE; break;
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

// ---- pure helpers for live elements (host-tested with the layout) ----------------------

I32 dd_bar_value(const char* t) {
    if (!t) return 0;
    Bool neg = FALSE;
    if (*t == '-' || *t == '+') { neg = *t == '-'; t++; }
    if (!*t) return 0;
    I32 v = 0;
    for (; *t; t++) {
        if (*t < '0' || *t > '9') return 0;
        if (v <= 1000) v = v * 10 + (*t - '0');          // stops growing once over: no overflow
    }
    if (neg) return 0;
    return v > 1000 ? 1000 : v;
}

Bool dd_split_action(const char* a, char* name, U32 nmax, char* arg, U32 amax) {
    if (nmax) name[0] = '\0';
    if (amax) arg[0] = '\0';
    if (!a || !nmax || !amax || !*a || *a == ' ') return FALSE;
    U32 n = 0;
    while (*a && *a != ' ') { if (n + 1 < nmax) name[n++] = *a; a++; }
    name[n] = '\0';
    while (*a == ' ') a++;
    n = 0;
    while (*a) { if (n + 1 < amax) arg[n++] = *a; a++; }
    arg[n] = '\0';
    return TRUE;
}
