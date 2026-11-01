// ============================================================================
// YesOS Desktop - DolDoc painting (see doldoc.h). Draws the laid-out entries
// of a document onto a surface, the document scrolled up by scroll_y pixels.
// Integer only. Everything clips to the surface. Text and error entries
// wider than the window are a block broken at w / 8 characters, as
// dd_layout made them; a wider button, link, bar or checkbox sits at x = 0
// and is cut by the surface.
// ============================================================================

#include "doldoc.h"
#include "surface.h"

#define DD_CW        8                 // FONT_WIDTH
#define DD_CH        16                // FONT_HEIGHT
#define DD_LINE      (DD_CH + 2)       // line height, as in dd_layout
#define DD_BEVEL_LIGHT  0x00FFFFFF
#define DD_BEVEL_DARK   0x00555555
#define DD_PAINT_ERROR  0x00B02020     // dark red: DD_ERROR's own light red cannot be read on the paper

static I32 text_len(const char* s) {
    I32 n = 0;
    while (n < DD_TEXT_MAX && s[n]) n++;
    return n;
}

// "mark" (4 characters) then text, as one line.
static U0 marked(Surface* s, I32 x, I32 y, const char* mark, const char* text, U32 fg) {
    char buf[DD_TEXT_MAX + 5];
    I32 k = 0;
    for (; mark[k]; k++) buf[k] = mark[k];
    for (I32 i = 0; text[i] && i < DD_TEXT_MAX; i++) buf[k++] = text[i];
    buf[k] = 0;
    surf_text(s, x, y, buf, fg);
}

static U0 outline(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 rgb) {
    surf_fill(s, x, y, w, 1, rgb);
    surf_fill(s, x, y + h - 1, w, 1, rgb);
    surf_fill(s, x, y, 1, h, rgb);
    surf_fill(s, x + w - 1, y, 1, h, rgb);
}

U0 dd_paint(Dd* d, Surface* s, I32 scroll_y) {
    if (!d || !s) return;
    Bool folded = FALSE;
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if (e->kind == DD_TREE) folded = e->collapsed;
        else if (folded) continue;                         // a folded sprite keeps its size but is not shown
        I32 x = e->x, y = e->y - scroll_y;
        if (y + e->h <= 0 || y >= s->h) continue;
        switch (e->kind) {
        case DD_TEXT:
        case DD_ERROR: {
            U32 fg = e->kind == DD_ERROR ? DD_PAINT_ERROR : e->fg;
            I32 len = text_len(e->text), cols = e->w / DD_CW;
            if (len > cols) {                              // a block: break by character
                if (cols < 1) break;
                for (I32 k = 0; k < len; k++)
                    surf_glyph(s, x + (k % cols) * DD_CW, y + (k / cols) * DD_LINE, (U32)(U8)e->text[k], fg, 0, FALSE);
            } else {
                surf_text(s, x, y, e->text, fg);
            }
            break;
        }
        case DD_BUTTON:
            surf_fill(s, x, y, e->w, e->h, e->bg);
            surf_fill(s, x, y, e->w, 1, DD_BEVEL_LIGHT);
            surf_fill(s, x, y, 1, e->h, DD_BEVEL_LIGHT);
            surf_fill(s, x, y + e->h - 1, e->w, 1, DD_BEVEL_DARK);
            surf_fill(s, x + e->w - 1, y, 1, e->h, DD_BEVEL_DARK);
            surf_text(s, x + DD_CW, y + 2, e->text, e->fg);
            break;
        case DD_LINK:
            surf_text(s, x, y, e->text, e->fg);
            surf_fill(s, x, y + DD_CH - 1, e->w, 1, e->fg);
            break;
        case DD_CHECK:
            marked(s, x, y, e->checked ? "[X] " : "[ ] ", e->text, e->fg);
            break;
        case DD_TREE:
            marked(s, x, y, e->collapsed ? "[+] " : "[-] ", e->text, e->fg);
            break;
        case DD_SPRITE:                                    // a placeholder until sprites are drawn
            outline(s, x, y, e->w, e->h, e->fg);
            break;
        default:                                           // NEWLINE; VALUE, BAR, LIST come later
            break;
        }
    }
}
