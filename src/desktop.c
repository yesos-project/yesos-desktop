// ============================================================================
// YesOS Desktop - the desktop and its windows (see desktop.h).
// ============================================================================

#include "desktop.h"
#include "doldoc.h"
#include "display.h"
#include "frame.h"
#include "terminal.h"
#include "font.h"
#include "kprintf.h"
#include "memory.h"
#include "shell.h"
#include "timer.h"
#include "yesmath.h"

U0 (*desktop_on_start)(U0);
U0 (*desktop_on_windows)(U0);
U0 (*desktop_on_mode)(U0);

static DesktopState g;
static Window s_win[WIN_MAX];
static U32    s_z[WIN_MAX];                 // indices into s_win, bottom to top
static U32    s_nz;
static U32    s_last_buttons;
static U32    s_click_id = 0xFFFFFFFF;      // the last press in a window's contents, for double clicks
static I32    s_click_x, s_click_y;
static U64    s_click_ms;
// The wallpaper, the whole screen built once (3.6 MB at 1280x720, Malloc'd here and rebuilt on a mode
// change); compose() copies the zone from it. px == NULL when Malloc failed: the zone is a flat THEME_DEEP.
static Surface s_wall;
static Window  s_panel[PANEL_MAX];
static U32     s_top, s_bottom;             // the margins (desktop_set_margins)

DesktopState* desktop_state(U0) { return &g; }

Window* desktop_window(U32 id) {
    for (U32 i = 0; i < WIN_MAX; i++)
        if (s_win[i].used && s_win[i].id == id) return &s_win[i];
    return NULL;
}

static Window* top(U0) { return s_nz ? &s_win[s_z[s_nz - 1]] : NULL; }

// The highest window not minimised.
static Window* top_shown(U0) {
    for (U32 i = s_nz; i-- > 0;) if (!s_win[s_z[i]].minimized) return &s_win[s_z[i]];
    return NULL;
}

// The top margin, as far as the mode allows.
static I32 top_y(U0) {
    DisplayState* d = display_state();
    return s_top < d->height ? (I32)s_top : 0;
}

// The work area's height: the screen between the margins (what maximise fills and new windows fit in).
static I32 usable_h(U0) {
    DisplayState* d = display_state();
    return d->height > s_top + s_bottom ? (I32)(d->height - s_top - s_bottom) : (I32)d->height;
}

// Whole on the screen, never above the top margin (a window may reach under a bottom panel).
static U0 clamp(const Window* w, I32* x, I32* y) {
    DisplayState* d = display_state();
    I32 maxx = (I32)d->width - (I32)w->w, maxy = (I32)d->height - (I32)w->h;
    if (*x > maxx) *x = maxx;
    if (*y > maxy) *y = maxy;
    if (*x < 0) *x = 0;
    if (*y < top_y()) *y = top_y();
}

U0 desktop_set_margins(U32 top, U32 bottom) {
    s_top = top;
    s_bottom = bottom;
}

U32 desktop_top(U0) { return (U32)top_y(); }

// The largest text area that fits the mode with a 16-pixel margin.
static U0 fit(U32* cols, U32* rows) {
    DisplayState* d = display_state();
    U32 fc = d->width > 2 * WIN_BORDER + 32 ? (d->width - 2 * WIN_BORDER - 32) / FONT_WIDTH : 1;
    U32 uh = (U32)usable_h();
    U32 fr = uh > 2 * WIN_BORDER + WIN_TITLE_H + 32
           ? (uh - 2 * WIN_BORDER - WIN_TITLE_H - 32) / FONT_HEIGHT : 1;
    if (*cols > fc) *cols = fc;
    if (*rows > fr) *rows = fr;
    if (*cols == 0) *cols = 1;
    if (*rows == 0) *rows = 1;
}

static U0 set_size(Window* w, U32 cols, U32 rows) {
    w->cols = cols;
    w->rows = rows;
    w->w = 2 * WIN_BORDER + cols * FONT_WIDTH;
    w->h = 2 * WIN_BORDER + WIN_TITLE_H + rows * FONT_HEIGHT;
}

// The largest text area a maximised window can have: the frame (border and title bar) fills the width
// and the work area's height, in whole characters.
static U0 max_size(U32* cols, U32* rows) {
    DisplayState* d = display_state();
    U32 c = d->width > 2 * WIN_BORDER ? (d->width - 2 * WIN_BORDER) / FONT_WIDTH : 1;
    U32 uh = (U32)usable_h();
    U32 r = uh > 2 * WIN_BORDER + WIN_TITLE_H ? (uh - 2 * WIN_BORDER - WIN_TITLE_H) / FONT_HEIGHT : 1;
    *cols = c < WIN_MIN_COLS ? WIN_MIN_COLS : c;
    *rows = r < WIN_MIN_ROWS ? WIN_MIN_ROWS : r;
}

// The title bar's buttons, left to right: minimise, maximise (only if the window can be resized; else its
// slot stays empty) and close if the window has one. Their centres are WIN_BTN_STEP apart, the last WIN_BTN_RIGHT from the right edge, on the
// title bar's middle line; a button that would reach the left corner is left out. Returns how many, with
// their kinds and centres (from the window's left).
enum { BTN_MIN, BTN_MAX, BTN_CLOSE };
#define BTN_CY (WIN_BORDER + WIN_TITLE_H / 2)
static U32 title_buttons(const Window* w, U32* kind, I32* cx) {
    U32 all = w->closable ? 3 : 2, n = 0;
    for (U32 k = 0; k < all; k++) {
        if (k == BTN_MAX && !w->resizable) continue;
        I32 c = (I32)w->w - WIN_BTN_RIGHT - WIN_BTN_STEP * (I32)(all - 1 - k);
        if (c - WIN_BTN_R < FRAME_RADIUS) continue;
        kind[n] = k;
        cx[n++] = c;
    }
    return n;
}

// The button whose hit box (WIN_BTN_HIT square round its centre) holds (rx, ry), relative to the
// window: its kind, or -1.
static I32 button_at(const Window* w, I32 rx, I32 ry) {
    U32 kind[3];
    I32 cx[3];
    U32 n = title_buttons(w, kind, cx);
    if (ry < BTN_CY - WIN_BTN_HIT / 2 || ry >= BTN_CY + WIN_BTN_HIT / 2) return -1;
    for (U32 k = 0; k < n; k++)
        if (rx >= cx[k] - WIN_BTN_HIT / 2 && rx < cx[k] + WIN_BTN_HIT / 2) return (I32)kind[k];
    return -1;
}

// Windows in the order they were opened (their ids).
static U32 by_id(Window** out) {
    U32 n = 0;
    for (U32 i = 0; i < WIN_MAX; i++) if (s_win[i].used) out[n++] = &s_win[i];
    for (U32 i = 1; i < n; i++)
        for (U32 j = i; j > 0 && out[j - 1]->id > out[j]->id; j--) { Window* t = out[j]; out[j] = out[j - 1]; out[j - 1] = t; }
    return n;
}

U32 desktop_windows(Window** out) { return by_id(out); }

// ---- composing -----------------------------------------------------------------

// Window w drawn on view v, whose (0, 0) is the screen's (rx, ry): its shadow, its frame (frame.c), the
// title, the buttons, the contents and the grip.
static U0 draw_window(Surface* v, const Window* w, I32 rx, I32 ry) {
    I32 X = w->x - rx, Y = w->y - ry, W = (I32)w->w, H = (I32)w->h;
    if (X - FRAME_SHADOW >= v->w || Y - FRAME_SHADOW >= v->h || X + W + FRAME_SHADOW <= 0 || Y + H + FRAME_SHADOW <= 0) return;
    Bool focused = w->id == g.focus;
    wframe_shadow(v, X, Y, W, H);
    wframe_body(v, X, Y, W, H, focused);
    U32 kind[3];
    I32 cx[3];
    U32 n = title_buttons(w, kind, cx);
    // The title: as many whole characters as fit, ending 4 pixels before the first button's hit box.
    I32 limit = n ? cx[0] - WIN_BTN_HIT / 2 - 4 : W - WIN_TITLE_X;
    const char* t = w->title;
    I32 tx = X + WIN_TITLE_X, ty = Y + WIN_BORDER + (WIN_TITLE_H - FONT_HEIGHT) / 2;
    for (I32 c = (limit - WIN_TITLE_X) / FONT_WIDTH; c > 0 && *t; c--, tx += FONT_WIDTH)
        surf_glyph(v, tx, ty, font_utf8_next(&t), focused ? WIN_TITLE_TEXT : WIN_TITLE_OFF_TEXT, 0, FALSE);
    for (U32 k = 0; k < n; k++) {                   // round buttons, each with a small dark glyph
        I32 bx = X + cx[k], by = Y + BTN_CY;
        surf_circle(v, bx, by, WIN_BTN_R, kind[k] == BTN_MIN ? WIN_MIN_RGB : kind[k] == BTN_MAX ? WIN_MAX_RGB : WIN_CLOSE_RGB);
        if (kind[k] == BTN_MIN) {                   // a bar
            surf_fill(v, bx - 3, by - 1, 6, 2, WIN_GLYPH_RGB);
        } else if (kind[k] == BTN_MAX) {            // a square outline
            surf_fill(v, bx - 3, by - 3, 6, 1, WIN_GLYPH_RGB);
            surf_fill(v, bx - 3, by + 2, 6, 1, WIN_GLYPH_RGB);
            surf_fill(v, bx - 3, by - 2, 1, 4, WIN_GLYPH_RGB);
            surf_fill(v, bx + 2, by - 2, 1, 4, WIN_GLYPH_RGB);
        } else {                                    // an X
            for (I32 i = 0; i < 6; i++) {
                surf_fill(v, bx - 3 + i, by - 3 + i, 1, 1, WIN_GLYPH_RGB);
                surf_fill(v, bx + 2 - i, by - 3 + i, 1, 1, WIN_GLYPH_RGB);
            }
        }
    }
    wframe_contents(v, X, Y, W, H, &w->content);
    if (w->resizable) {                             // the grip: three diagonals near the contents' corner
        I32 gx = X + W - WIN_BORDER - 1 - WIN_GRIP_INSET, gy = Y + H - WIN_BORDER - 1 - WIN_GRIP_INSET;
        for (I32 d = 3; d < WIN_GRIP; d += 4)
            for (I32 i = 0; i <= d; i++) surf_fill(v, gx - i, gy - (d - i), 1, 1, WIN_BORDER_RGB);
    }
}

// The wallpaper for the current mode: a THEME_DEEP to THEME_CARD gradient, three rings round the centre
// and the watermark centred 40 pixels below it (its 16 pixel box 8 above that line).
#define WALL_RING_RGB 0x14243B
#define WALL_TEXT     "YesOS Desktop"
static U0 build_wallpaper(U0) {
    DisplayState* d = display_state();
    if (!d->ready) return;
    if (s_wall.px && s_wall.w == (I32)d->width && s_wall.h == (I32)d->height) return;   // built once per mode
    if (s_wall.px) Free(s_wall.px);
    s_wall = (Surface){ NULL, 0, 0, 0, NULL, NULL };
    U32* px = (U32*)Malloc((size_t)d->width * d->height * 4);
    if (!px) {
        kprintf("desktop: no memory for the wallpaper, flat background\n");
        return;
    }
    s_wall = (Surface){ px, (I32)d->width, (I32)d->height, d->width, NULL, NULL };
    I32 cx = (I32)d->width / 2, cy = (I32)d->height / 2;
    surf_gradient_v(&s_wall, 0, 0, s_wall.w, s_wall.h, THEME_DEEP, THEME_CARD);
    surf_ring(&s_wall, cx, cy, 160, WALL_RING_RGB, 255);
    surf_ring(&s_wall, cx, cy, 320, WALL_RING_RGB, 255);
    surf_ring(&s_wall, cx, cy, 480, WALL_RING_RGB, 255);
    surf_text(&s_wall, cx - (I32)StrLen(WALL_TEXT) * FONT_WIDTH / 2, cy + 40 - FONT_HEIGHT / 2, WALL_TEXT, THEME_BORDER);
}

// Panel p on view v, whose (0, 0) is the screen's (rx, ry): its contents copied, the corners (if rounded)
// blended through the frame's corner masks, so what is under them shows.
static U0 draw_panel(Surface* v, const Window* p, I32 rx, I32 ry) {
    I32 X = p->x - rx, Y = p->y - ry, W = (I32)p->w, H = (I32)p->h;
    if (!p->placed || X >= v->w || Y >= v->h || X + W <= 0 || Y + H <= 0) return;
    const U8* cm = wframe_corners();
    if (!p->rounded || W < 2 * FRAME_RADIUS || H < 2 * FRAME_RADIUS) { surf_blit(v, X, Y, &p->content); return; }
    I32 r = FRAME_RADIUS;
    Surface mid = surf_view(&p->content, 0, r, W, H - 2 * r);   // full rows
    surf_blit(v, X, Y + r, &mid);
    Surface top = surf_view(&p->content, r, 0, W - 2 * r, r), bot = surf_view(&p->content, r, H - r, W - 2 * r, r);
    surf_blit(v, X + r, Y, &top);
    surf_blit(v, X + r, Y + H - r, &bot);
    Surface c0 = surf_view(&p->content, 0, 0, r, r), c1 = surf_view(&p->content, W - r, 0, r, r);
    Surface c2 = surf_view(&p->content, 0, H - r, r, r), c3 = surf_view(&p->content, W - r, H - r, r, r);
    surf_blit_masked(v, X, Y, &c0, cm, (U32)r);
    surf_blit_masked(v, X + W - r, Y, &c1, cm + r * r, (U32)r);
    surf_blit_masked(v, X, Y + H - r, &c2, cm + 2 * r * r, (U32)r);
    surf_blit_masked(v, X + W - r, Y + H - r, &c3, cm + 3 * r * r, (U32)r);
}

// Put the screen rectangle (x, y, w, h) together again from the windows.
static U0 compose(I32 x, I32 y, I32 w, I32 h) {
    DisplayState* d = display_state();
    if (!g.on || !d->ready) return;
    Surface v = surf_view(display_surface(), x, y, w, h);
    if (!v.px) return;
    if (x < 0) x = 0;                               // the view's (0, 0) on the screen
    if (y < 0) y = 0;
    display_begin();
    if (s_wall.px && s_wall.w == (I32)d->width && s_wall.h == (I32)d->height) {
        Surface wv = surf_view(&s_wall, x, y, v.w, v.h);
        surf_blit(&v, 0, 0, &wv);
    } else {
        surf_fill(&v, 0, 0, v.w, v.h, THEME_DEEP);
    }
    for (U32 k = 0; k < PANEL_MAX; k++) if (s_panel[k].used && !s_panel[k].above) draw_panel(&v, &s_panel[k], x, y);
    for (U32 i = 0; i < s_nz; i++) if (!s_win[s_z[i]].minimized) draw_window(&v, &s_win[s_z[i]], x, y);
    for (U32 k = 0; k < PANEL_MAX; k++) if (s_panel[k].used && s_panel[k].above) draw_panel(&v, &s_panel[k], x, y);
    display_end();
    g.composed_px += (U64)v.w * v.h;
}

// A window's place, size, order or focus changed: its rectangle and the shadow round it (compose clips
// to the screen). A change of its contents only (content_damage, desktop_show) composes just them.
static U0 compose_frame(I32 x, I32 y, I32 w, I32 h) {
    compose(x - FRAME_SHADOW, y - FRAME_SHADOW, w + 2 * FRAME_SHADOW, h + 2 * FRAME_SHADOW);
}
static U0 compose_window(const Window* w) { compose_frame(w->x, w->y, (I32)w->w, (I32)w->h); }
static U0 compose_title(const Window* w) { compose(w->x, w->y, (I32)w->w, WIN_BORDER + WIN_TITLE_H); }
// Where a window's contents start, from its top-left corner: below the frame, or at once for a panel.
static I32 content_dx(const Window* w) { return w->panel ? 0 : WIN_BORDER; }
static I32 content_dy(const Window* w) { return w->panel ? 0 : WIN_BORDER + WIN_TITLE_H; }

// A window's contents changed: show that part, under whatever covers it (nothing while it is minimised:
// restoring it composes it whole).
static U0 content_damage(Surface* s, I32 x, I32 y, I32 w, I32 h) {
    const Window* win = (const Window*)s->owner;
    if (win->minimized) return;
    compose(win->x + content_dx(win) + x, win->y + content_dy(win) + y, w, h);
}

static U0 changed(U0) { if (desktop_on_windows) desktop_on_windows(); }

static Bool alloc_content(Window* w) {
    U32* px = (U32*)Malloc((size_t)w->cols * FONT_WIDTH * w->rows * FONT_HEIGHT * 4);
    if (!px) return FALSE;
    if (w->content.px) Free(w->content.px);
    w->content = (Surface){ px, (I32)(w->cols * FONT_WIDTH), (I32)(w->rows * FONT_HEIGHT),
                            w->cols * FONT_WIDTH, content_damage, w };
    return TRUE;
}

// ---- windows ---------------------------------------------------------------------

// Give w cols x rows characters (no limits applied here) and, if place, the position (px, py); the program
// redraws through on_resize. FALSE, nothing changed, if the new contents cannot be allocated.
static Bool apply_size(Window* w, U32 cols, U32 rows, Bool place, I32 px, I32 py) {
    I32 ox = w->x, oy = w->y, ow = (I32)w->w, oh = (I32)w->h;
    if (cols != w->cols || rows != w->rows) {
        U32 nw = cols * FONT_WIDTH, nh = rows * FONT_HEIGHT;
        U32* px_ = (U32*)Malloc((size_t)nw * nh * 4);
        if (!px_) return FALSE;
        ym_fill32(px_, w->paper, (U64)nw * nh);
        Surface old = w->content;
        w->content.px = px_;
        w->content.w = (I32)nw;
        w->content.h = (I32)nh;
        w->content.pitch = nw;
        set_size(w, cols, rows);
        SurfaceDamageFn dmg = w->content.damage;    // the program redraws; composed once below
        w->content.damage = NULL;
        if (place) { w->x = px; w->y = py; }
        clamp(w, &w->x, &w->y);
        if (w->on_resize) {
            w->on_resize(w, &old);
        } else {                                    // keep the old pixels, top-left
            U32 kw = (U32)old.w < nw ? (U32)old.w : nw, kh = (U32)old.h < nh ? (U32)old.h : nh;
            for (U32 y = 0; y < kh; y++) ym_memcpy(px_ + (U64)y * nw, old.px + (U64)y * old.pitch, (U64)kw * 4);
        }
        w->content.damage = dmg;
        Free(old.px);
        if (w->id == 0) {
            g.con_cols = cols;
            g.con_rows = rows;
        }
        g.resizes++;
    } else if (place) {
        w->x = px;
        w->y = py;
        clamp(w, &w->x, &w->y);
    }
    display_begin();
    I32 x0 = ox < w->x ? ox : w->x, y0 = oy < w->y ? oy : w->y;
    I32 x1 = ox + ow > w->x + (I32)w->w ? ox + ow : w->x + (I32)w->w;
    I32 y1 = oy + oh > w->y + (I32)w->h ? oy + oh : w->y + (I32)w->h;
    compose_frame(x0, y0, x1 - x0, y1 - y0);
    display_end();
    return TRUE;
}

Bool desktop_resize(U32 id, U32 cols, U32 rows) {
    Window* w = desktop_window(id);
    if (!w || !w->resizable || !g.on) return FALSE;
    if (cols < WIN_MIN_COLS) cols = WIN_MIN_COLS;
    if (rows < WIN_MIN_ROWS) rows = WIN_MIN_ROWS;
    if (w->maximized) {                             // judge it by its true size: no margin below the maximum
        U32 mc, mr;
        max_size(&mc, &mr);
        if (cols > mc) cols = mc;
        if (rows > mr) rows = mr;
    } else {
        fit(&cols, &rows);
    }
    if (cols == w->cols && rows == w->rows) return TRUE;
    if (!apply_size(w, cols, rows, FALSE, 0, 0)) return FALSE;
    w->maximized = FALSE;                           // no longer the size it was maximised to
    return TRUE;
}

// Toggle: fill the work area from its top-left corner, remembering where the window was; again, back
// to that place and size. FALSE if it cannot resize or the memory is not there: nothing changes then.
Bool desktop_maximize(U32 id) {
    Window* w = desktop_window(id);
    if (!w || !w->resizable || !g.on) return FALSE;
    if (w->maximized) {
        U32 cols = w->rcols, rows = w->rrows;
        U32 mc, mr;                                 // as it was, but no larger than the screen now allows
        max_size(&mc, &mr);
        if (cols > mc) cols = mc;
        if (rows > mr) rows = mr;
        if (cols < WIN_MIN_COLS) cols = WIN_MIN_COLS;
        if (rows < WIN_MIN_ROWS) rows = WIN_MIN_ROWS;
        if (!apply_size(w, cols, rows, TRUE, w->rx, w->ry)) return FALSE;
        w->maximized = FALSE;
        return TRUE;
    }
    U32 cols, rows;
    max_size(&cols, &rows);
    I32 sx = w->x, sy = w->y;
    U32 sc = w->cols, sr = w->rows;
    if (!apply_size(w, cols, rows, TRUE, 0, top_y())) return FALSE;
    w->rx = sx;
    w->ry = sy;
    w->rcols = sc;
    w->rrows = sr;
    w->maximized = TRUE;
    return TRUE;
}

static U0 console_resize(Window* w, const Surface* old) {
    terminal_resize(old, &w->content, w->cols, w->rows);   // keeps the text that fits, the cursor's row last
}

U0 desktop_show(Window* w) {
    if (w && w->used && !w->minimized) compose(w->x + content_dx(w), w->y + content_dy(w), w->content.w, w->content.h);
}

U0 desktop_show_rect(Window* w, I32 x, I32 y, I32 rw, I32 rh) {
    if (!w || !w->used || w->minimized) return;
    if (x < 0) { rw += x; x = 0; }
    if (y < 0) { rh += y; y = 0; }
    if (x + rw > w->content.w) rw = w->content.w - x;
    if (y + rh > w->content.h) rh = w->content.h - y;
    if (rw <= 0 || rh <= 0) return;
    compose(w->x + content_dx(w) + x, w->y + content_dy(w) + y, rw, rh);
}

U0 desktop_set_title(Window* w, const char* title) {
    StrNCpy(w->title, title, WIN_TITLE_MAX);
    w->title[WIN_TITLE_MAX - 1] = '\0';
    if (!w->used || w->panel) return;
    compose_title(w);
}

U0 desktop_set_tag(Window* w, const char* tag) {
    StrNCpy(w->tag, tag, WIN_TAG_MAX);
    w->tag[WIN_TAG_MAX - 1] = '\0';
    if (w->used && !w->panel) changed();
}

Bool desktop_key(U32 key) {
    if (!g.on) return FALSE;
    Window* w = desktop_window(g.focus);
    return w && w->on_key && w->on_key(w, key);
}

U0 desktop_front(U32 id) {
    Window* w = desktop_window(id);
    if (!w) return;
    w->minimized = FALSE;
    U32 k = (U32)(w - s_win), at = 0;
    while (s_z[at] != k) at++;
    for (; at + 1 < s_nz; at++) s_z[at] = s_z[at + 1];
    s_z[s_nz - 1] = k;
    Window* old = desktop_window(g.focus);
    g.focus = id;
    display_begin();
    if (old && old != w) compose_window(old);       // its border and title change colour
    compose_window(w);
    display_end();
}

Bool desktop_minimize(U32 id) {
    Window* w = desktop_window(id);
    if (!w || !g.on) return FALSE;
    if (w->minimized) return TRUE;
    w->minimized = TRUE;
    if ((g.dragging || g.resizing) && g.drag_id == id) g.dragging = g.resizing = FALSE;
    display_begin();
    if (g.focus == id) {                            // the focus goes to the window now on top
        Window* t = top_shown();
        g.focus = t ? t->id : 0;
        if (t) compose_window(t);
    }
    compose_window(w);
    display_end();
    return TRUE;
}

Bool desktop_restore(U32 id) {
    Window* w = desktop_window(id);
    if (!w || !g.on) return FALSE;
    desktop_front(id);
    return TRUE;
}

U0 desktop_move(U32 id, I32 x, I32 y) {
    Window* w = desktop_window(id);
    if (!w) return;
    clamp(w, &x, &y);
    if (x == w->x && y == w->y) return;
    I32 ox = w->x, oy = w->y;
    w->x = x;
    w->y = y;
    w->maximized = FALSE;                           // moved off where it filled the screen
    g.moves++;
    display_begin();                                // one pointer lift for both parts
    compose_frame(ox, oy, (I32)w->w, (I32)w->h);
    compose_window(w);
    display_end();
}

Window* desktop_new_window(U32 cols, U32 rows, const char* title) {
    if (!g.on) return NULL;
    Window* w = NULL;
    for (U32 i = 0; i < WIN_MAX && !w; i++) if (!s_win[i].used) w = &s_win[i];
    if (!w) return NULL;
    MemSet(w, 0, sizeof(*w));
    fit(&cols, &rows);
    set_size(w, cols, rows);
    if (!alloc_content(w)) return NULL;
    w->used = TRUE;
    w->id = g.next_id++;
    w->closable = TRUE;
    w->resizable = TRUE;
    w->paper = WIN_PAPER;
    StrNCpy(w->title, title, WIN_TITLE_MAX);
    w->title[WIN_TITLE_MAX - 1] = '\0';
    U32 k = g.created++ % 8;                        // cascade
    w->x = 120 + 32 * (I32)k;
    w->y = 80 + 32 * (I32)k;                         // below the top margin: clamp() keeps it there
    clamp(w, &w->x, &w->y);
    SurfaceDamageFn dmg = w->content.damage;        // fill without composing piece by piece
    w->content.damage = NULL;
    surf_fill(&w->content, 0, 0, w->content.w, w->content.h, WIN_PAPER);
    w->content.damage = dmg;
    s_z[s_nz++] = (U32)(w - s_win);
    g.count++;
    desktop_front(w->id);
    changed();
    return w;
}

Bool desktop_close(U32 id) {
    Window* w = desktop_window(id);
    if (!w || !w->closable) return FALSE;
    U32 k = (U32)(w - s_win), at = 0;
    while (s_z[at] != k) at++;
    for (; at + 1 < s_nz; at++) s_z[at] = s_z[at + 1];
    s_nz--;
    g.count--;
    if ((g.dragging || g.resizing) && g.drag_id == id) g.dragging = g.resizing = FALSE;
    I32 ox = w->x, oy = w->y, ow = (I32)w->w, oh = (I32)w->h;
    if (w->on_close) w->on_close(w);
    Free(w->content.px);
    MemSet(w, 0, sizeof(*w));
    display_begin();
    if (g.focus == id) {
        Window* t = top_shown();
        g.focus = t ? t->id : 0;
        if (t) compose_window(t);
    }
    compose_frame(ox, oy, ow, oh);
    display_end();
    changed();
    return TRUE;
}

// The console's window: as large as wanted and as fits the mode, then
// everything clamped and the whole screen composed.
static U0 layout(U0) {
    DisplayState* d = display_state();
    Window* con = desktop_window(0);
    if (!d->ready || !con) return;
    U32 cols = g.con_cols, rows = g.con_rows;
    if (con->maximized) { max_size(&cols, &rows); con->x = 0; con->y = top_y(); }   // still maximised, for this mode
    else fit(&cols, &rows);
    if (cols != con->cols || rows != con->rows || !con->content.px) {
        set_size(con, cols, rows);
        alloc_content(con);
    }
    for (U32 i = 0; i < WIN_MAX; i++) if (s_win[i].used) {
        Window* w = &s_win[i];
        U32 mc, mr;
        max_size(&mc, &mr);
        if (w->maximized && w->id != 0) {           // still maximised: the new screen's size (the console is done above)
            if (apply_size(w, mc, mr, TRUE, 0, top_y())) continue;
            w->maximized = FALSE;                   // no memory for it: stays as it is, no longer maximised
        }
        clamp(w, &w->x, &w->y);
    }
    g.dragging = g.resizing = FALSE;
    build_wallpaper();
    if (desktop_on_mode) desktop_on_mode();         // the panels, placed again for this mode
    display_begin();
    terminal_set_area(&con->content, 0, 0, con->cols, con->rows, TRUE);
    compose(0, 0, (I32)d->width, (I32)d->height);
    display_end();
}

U0 desktop_enable(Bool on) {
    if (on && !display_state()->ready) return;
    g.on = on;
    g.dragging = g.resizing = FALSE;
    terminal_set_layout(on ? layout : NULL);
}

U0 desktop_init(U0) {
    MemSet(&g, 0, sizeof(g));
    MemSet(s_win, 0, sizeof(s_win));
    Window* con = &s_win[0];
    con->used = TRUE;
    con->id = 0;
    con->x = WIN_X0;
    con->y = WIN_Y0;
    StrNCpy(con->title, WIN_TITLE, WIN_TITLE_MAX);
    con->resizable = TRUE;
    con->paper = TERMINAL_BG;
    con->on_resize = console_resize;
    s_z[0] = 0;
    s_nz = 1;
    g.count = 1;
    g.next_id = 1;
    g.focus = 0;
    g.con_cols = WIN_COLS;
    g.con_rows = WIN_ROWS;
    if (!wframe_init()) kprintf("desktop: no memory for the window frames: square corners, no shadows\n");
    desktop_enable(TRUE);
}

// ---- pointer ---------------------------------------------------------------------

static Window* window_at(I32 x, I32 y) {
    for (U32 i = s_nz; i-- > 0;) {
        Window* w = &s_win[s_z[i]];
        if (w->minimized) continue;
        if (x >= w->x && y >= w->y && x < w->x + (I32)w->w && y < w->y + (I32)w->h) return w;
    }
    return NULL;
}

// The panel above (or below) the windows whose rectangle holds (x, y), the last placed first.
static Window* panel_at(I32 x, I32 y, Bool above) {
    for (U32 k = PANEL_MAX; k-- > 0;) {
        Window* p = &s_panel[k];
        if (!p->used || !p->placed || p->above != above) continue;
        if (x >= p->x && y >= p->y && x < p->x + (I32)p->w && y < p->y + (I32)p->h) return p;
    }
    return NULL;
}

// ---- panels ----------------------------------------------------------------------------

Window* desktop_panel(U32 k) { return k < PANEL_MAX && s_panel[k].used ? &s_panel[k] : NULL; }

Window* desktop_new_panel(Bool above, U32 tint, U8 tint_alpha, Bool rounded) {
    for (U32 k = 0; k < PANEL_MAX; k++) {
        Window* p = &s_panel[k];
        if (p->used) continue;
        MemSet(p, 0, sizeof(*p));
        p->used = TRUE;
        p->panel = TRUE;
        p->above = above;
        p->rounded = rounded;
        p->tint = tint;
        p->tint_alpha = tint_alpha;
        p->id = 0xFFFFFF00u + k;                    // never a window's id
        p->paper = tint;
        return p;
    }
    return NULL;
}

// The ground: the wallpaper under the rectangle (flat THEME_DEEP without one) with the tint blended once.
static U0 build_ground(Window* p) {
    DisplayState* d = display_state();
    Surface* gs = &p->ground;
    if (s_wall.px && s_wall.w == (I32)d->width && s_wall.h == (I32)d->height) {
        surf_fill(gs, 0, 0, gs->w, gs->h, THEME_DEEP);   // any part off the screen
        Surface wv = surf_view(&s_wall, p->x, p->y, gs->w, gs->h);
        surf_blit(gs, p->x < 0 ? -p->x : 0, p->y < 0 ? -p->y : 0, &wv);
    } else {
        surf_fill(gs, 0, 0, gs->w, gs->h, THEME_DEEP);
    }
    surf_tint(gs, 0, 0, gs->w, gs->h, p->tint, p->tint_alpha);
}

Bool desktop_panel_place(Window* p, I32 x, I32 y, U32 w, U32 h) {
    if (!p || !p->panel || !p->used || w == 0 || h == 0) return FALSE;
    I32 ox = p->x, oy = p->y, ow = (I32)p->w, oh = (I32)p->h;
    Bool was = p->placed;
    if (!was || p->w != w || p->h != h) {
        U32* a = (U32*)Malloc((size_t)w * h * 4);
        U32* b = a ? (U32*)Malloc((size_t)w * h * 4) : NULL;
        if (!b) { if (a) Free(a); return FALSE; }
        if (p->ground.px) Free(p->ground.px);
        if (p->content.px) Free(p->content.px);
        p->ground = (Surface){ a, (I32)w, (I32)h, w, NULL, NULL };
        p->content = (Surface){ b, (I32)w, (I32)h, w, content_damage, p };
    }
    p->x = x;
    p->y = y;
    p->w = w;
    p->h = h;
    p->cols = w / FONT_WIDTH;
    p->rows = h / FONT_HEIGHT;
    p->placed = TRUE;
    build_ground(p);
    SurfaceDamageFn dmg = p->content.damage;
    p->content.damage = NULL;
    surf_blit(&p->content, 0, 0, &p->ground);
    p->content.damage = dmg;
    display_begin();
    if (was) compose(ox, oy, ow, oh);
    compose(x, y, (I32)w, (I32)h);
    display_end();
    return TRUE;
}

U0 desktop_panel_hide(Window* p) {
    if (!p || !p->panel || !p->used || !p->placed) return;
    p->placed = FALSE;                              // its surfaces stay, freed when it is placed again
    display_begin();
    compose(p->x, p->y, (I32)p->w, (I32)p->h);
    display_end();
}

U0 desktop_pointer(I32 x, I32 y, U32 buttons) {
    Bool left = (buttons & 1) != 0, was = (s_last_buttons & 1) != 0;
    s_last_buttons = buttons;
    if (!g.on) return;
    if (left && !was) {
        Window* p = panel_at(x, y, TRUE);           // above the windows: first
        Window* w = p ? NULL : window_at(x, y);
        if (!p && !w) p = panel_at(x, y, FALSE);
        if (p) {                                    // its program's click; no focus changes
            if (p->on_click) p->on_click(p, x - p->x, y - p->y, FALSE);
            return;
        }
        if (!w) return;
        if (w != top() || g.focus != w->id) desktop_front(w->id);
        I32 rx = x - w->x, ry = y - w->y, b = button_at(w, rx, ry);
        if (b == BTN_CLOSE) {
            desktop_close(w->id);
        } else if (b == BTN_MIN) {
            desktop_minimize(w->id);
        } else if (b == BTN_MAX) {
            desktop_maximize(w->id);
        } else if (w->resizable && rx >= (I32)w->w - WIN_BORDER - WIN_GRIP && rx < (I32)w->w - WIN_BORDER &&
                   ry >= (I32)w->h - WIN_BORDER - WIN_GRIP && ry < (I32)w->h - WIN_BORDER) {
            // The grip: the pointer's offset from the bottom-right corner is kept.
            g.resizing = TRUE;
            g.drag_id = w->id;
            g.grab_dx = (I32)w->w - rx;
            g.grab_dy = (I32)w->h - ry;
        } else if (rx >= WIN_BORDER && rx < (I32)w->w - WIN_BORDER &&
                   ry >= WIN_BORDER && ry < WIN_BORDER + WIN_TITLE_H) {
            g.dragging = TRUE;
            g.drag_id = w->id;
            g.grab_dx = rx;
            g.grab_dy = ry;
            g.drags++;
        } else if (rx >= WIN_BORDER && rx < (I32)w->w - WIN_BORDER &&
                   ry >= WIN_BORDER + WIN_TITLE_H && ry < (I32)w->h - WIN_BORDER) {
            // In the contents: the program's click; a second press soon
            // after, close by, in the same window, is a double click.
            I32 cx = rx - WIN_BORDER, cy = ry - WIN_BORDER - WIN_TITLE_H;
            U64 now = timer_get_uptime_ms();
            Bool dbl = s_click_id == w->id && now - s_click_ms <= DOUBLE_CLICK_MS &&
                       cx - s_click_x <= 4 && s_click_x - cx <= 4 && cy - s_click_y <= 4 && s_click_y - cy <= 4;
            s_click_id = dbl ? 0xFFFFFFFF : w->id;
            s_click_x = cx;
            s_click_y = cy;
            s_click_ms = now;
            if (w->on_click) w->on_click(w, cx, cy, dbl);
        }
    } else if (!left) {
        g.dragging = g.resizing = FALSE;
    } else if (g.resizing) {
        Window* w = desktop_window(g.drag_id);
        if (w) {
            I32 ow = x + g.grab_dx - w->x, oh = y + g.grab_dy - w->y;   // outer size wanted
            I32 c = (ow - 2 * WIN_BORDER + FONT_WIDTH / 2) / FONT_WIDTH;
            I32 r = (oh - 2 * WIN_BORDER - WIN_TITLE_H + FONT_HEIGHT / 2) / FONT_HEIGHT;
            desktop_resize(w->id, c > 0 ? (U32)c : 1, r > 0 ? (U32)r : 1);
        }
    } else if (g.dragging) {
        desktop_move(g.drag_id, x - g.grab_dx, y - g.grab_dy);   // clears maximized only if it really moves
    }
}

// The wheel turned over (x, y): the window under the pointer, if it has a program for it; nothing over
// a panel above the windows (the top bar, the dock), which hides what is under it.
U0 desktop_wheel(I32 x, I32 y, I32 steps) {
    if (!g.on || steps == 0 || panel_at(x, y, TRUE)) return;
    Window* w = window_at(x, y);
    if (w && w->on_wheel) w->on_wheel(w, steps);
}

// ---- console: `desktop`, `window` -----------------------------------------------------

static const char* next_word(const char* p) {
    while (*p && *p != ' ') p++;
    while (*p == ' ') p++;
    return p;
}

static U32 parse_hex(const char* p) {
    U32 v = 0;
    for (; *p; p++) {
        U8 c = (U8)*p, d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else break;
        v = (v << 4) | d;
    }
    return v & 0xFFFFFF;
}

static U0 list_windows(U0) {
    for (U32 i = s_nz; i-- > 0;) {
        const Window* w = &s_win[s_z[i]];
        kprintf("  %u: \"%s\" at %d,%d, %ux%u pixels, %ux%u characters%s%s%s", (U64)w->id, w->title,
                (I64)w->x, (I64)w->y, (U64)w->w, (U64)w->h, (U64)w->cols, (U64)w->rows,
                w->id == g.focus ? ", focused" : "", i == s_nz - 1 ? ", top" : "", w->minimized ? ", minimized" : "");
        if (w->maximized) kprintf(", maximized");
        kprintf("\n");
    }
}

static Window* window_arg(const char* p) {
    Window* w = desktop_window((U32)shell_parse_uint(p));
    if (!w) kprintf("window: no window %u\n", shell_parse_uint(p));
    return w;
}

static Bool window_run(const char* cmd) {
    if (!g.on) {
        kprintf("window: the desktop is off\n");
        return TRUE;
    }
    if (StrCmp(cmd, "window") == 0 || StrCmp(cmd, "window list") == 0) {
        kprintf("Windows: %u open, top first\n", (U64)g.count);
        list_windows();
    } else if (shell_is_prefix("window new ", cmd)) {
        const char* p = cmd + 11;
        U32 cols = (U32)shell_parse_uint(p);
        p = next_word(p);
        U32 rows = (U32)shell_parse_uint(p);
        p = next_word(p);
        Window* w = desktop_new_window(cols, rows, *p ? p : "Window");
        if (w) kprintf("[WINDOW] %u \"%s\" at %d,%d, %ux%u characters\n", (U64)w->id, w->title,
                       (I64)w->x, (I64)w->y, (U64)w->cols, (U64)w->rows);
        else kprintf("window: cannot open another window (at most %u, or out of memory)\n", (U64)WIN_MAX);
    } else if (shell_is_prefix("window text ", cmd)) {
        // window text <id> <col> <row> <rrggbb> <text>
        const char* p = cmd + 12;
        Window* w = window_arg(p);
        if (!w) return TRUE;
        p = next_word(p);
        I32 col = (I32)shell_parse_uint(p);
        p = next_word(p);
        I32 row = (I32)shell_parse_uint(p);
        p = next_word(p);
        U32 fg = parse_hex(p);
        p = next_word(p);
        if (w->id == 0) kprintf("window: the console's window holds the console\n");
        else surf_text(&w->content, col * FONT_WIDTH, row * FONT_HEIGHT, p, fg);
    } else if (shell_is_prefix("window front ", cmd)) {
        Window* w = window_arg(cmd + 13);
        if (w) desktop_front(w->id);
    } else if (shell_is_prefix("window move ", cmd)) {
        const char* p = cmd + 12;
        Window* w = window_arg(p);
        if (!w) return TRUE;
        p = next_word(p);
        I32 x = (I32)shell_parse_uint(p);
        I32 y = (I32)shell_parse_uint(next_word(p));
        desktop_move(w->id, x, y);
        kprintf("[WINDOW] %u at %d,%d\n", (U64)w->id, (I64)w->x, (I64)w->y);
    } else if (shell_is_prefix("window min ", cmd)) {
        Window* w = window_arg(cmd + 11);
        if (w && desktop_minimize(w->id)) kprintf("[WINDOW] %u minimized\n", (U64)w->id);
    } else if (shell_is_prefix("window maximize ", cmd)) {
        Window* w = window_arg(cmd + 16);
        if (!w) return TRUE;
        if (!w->resizable) kprintf("window: window %u cannot be resized\n", (U64)w->id);
        else if (!desktop_maximize(w->id)) kprintf("window: no memory to resize window %u\n", (U64)w->id);
        else if (w->maximized) kprintf("[WINDOW] %u maximized, %ux%u characters at %d,%d\n", (U64)w->id, (U64)w->cols, (U64)w->rows, (I64)w->x, (I64)w->y);
        else kprintf("[WINDOW] %u restored to %ux%u characters at %d,%d\n", (U64)w->id, (U64)w->cols, (U64)w->rows, (I64)w->x, (I64)w->y);
    } else if (shell_is_prefix("window restore ", cmd)) {
        Window* w = window_arg(cmd + 15);
        if (w && desktop_restore(w->id)) kprintf("[WINDOW] %u restored\n", (U64)w->id);
    } else if (shell_is_prefix("window size ", cmd)) {
        const char* p = cmd + 12;
        Window* w = window_arg(p);
        if (!w) return TRUE;
        p = next_word(p);
        U32 cols = (U32)shell_parse_uint(p);
        U32 rows = (U32)shell_parse_uint(next_word(p));
        if (!desktop_resize(w->id, cols, rows)) kprintf("window: window %u cannot be resized\n", (U64)w->id);
        else kprintf("[WINDOW] %u is %ux%u characters\n", (U64)w->id, (U64)w->cols, (U64)w->rows);
    } else if (shell_is_prefix("window close ", cmd)) {
        U32 id = (U32)shell_parse_uint(cmd + 13);
        if (id == 0) kprintf("window: the console's window cannot be closed (desktop off hides the desktop)\n");
        else if (!desktop_close(id)) kprintf("window: no window %u\n", (U64)id);
        else kprintf("[WINDOW] %u closed\n", (U64)id);
    } else {
        kprintf("usage: window [list] | window new <cols> <rows> <title> | window text <id> <col> <row> <rrggbb> <text>\n"
                "       window front <id> | window move <id> <x> <y> | window size <id> <cols> <rows> | window close <id>\n"
                "       window min <id> | window restore <id> | window maximize <id>\n");
    }
    return TRUE;
}

static inline U64 instret(U0) { U64 v; __asm__ __volatile__("csrr %0, minstret" : "=r"(v)); return v; }

// Retired instructions of 16 compositions of the whole screen and of 16
// scrolls of the console window's contents by 0 lines (every row copied onto
// itself, the contents unchanged). Only meaningful under QEMU -icount with one
// hart (-smp 1), or on a board: without -icount QEMU's minstret follows the
// clock, and with several harts it counts the instructions of all of them.
static U0 desktop_bench(U0) {
    DisplayState* d = display_state();
    Window* con = desktop_window(0);
    if (!g.on || !d->ready || !con) { kprintf("desktop bench: the desktop is off\n"); return; }
    U64 t0 = instret();
    for (U32 i = 0; i < 16; i++) compose(0, 0, (I32)d->width, (I32)d->height);
    U64 tc = (instret() - t0) / 16;
    SurfaceDamageFn dmg = con->content.damage;
    con->content.damage = 0;                        // the copies only, no composing
    t0 = instret();
    for (U32 i = 0; i < 16; i++) surf_scroll(&con->content, 0, 0, con->content.w, con->content.h, 0, 0);
    U64 ts = (instret() - t0) / 16;
    con->content.damage = dmg;
    // An idle poll: dd_poll's pass over the open documents (every live element
    // read again) with nothing changing. 16 passes with no 100 ms limit. /MUSIC
    // is read first, so its 2 s rescan cannot fall inside them: never counted.
    svc_files_music_scan();
    // The widgets (a clock, the harts' gauges) change with time, not with the documents: their repaints,
    // if a second turns during the passes, are reported apart and not counted as the idle cost's.
    U64 r0 = dd_repaints + dd_panel_repaints, p0 = g.composed_px, wr0 = dd_widget_repaints, wp0 = dd_widget_px;
    t0 = instret();
    for (U32 i = 0; i < 16; i++) dd_poll_now();
    U64 ti = (instret() - t0) / 16;
    U64 wrep = dd_widget_repaints - wr0, wpx = dd_widget_px - wp0;
    U64 rep = dd_repaints + dd_panel_repaints - r0, pxc = g.composed_px - p0 - wpx;
    // One drag step: the console window moved 16 pixels (right, or left when that would leave the screen)
    // and put back, as a drag does it: desktop_move composes the old and the new rectangle (and their
    // shadows). Only the move is counted; the way back is not.
    I32 ox = con->x, oy = con->y;
    I32 stp = ox + 16 + (I32)con->w <= (I32)d->width ? 16 : -16;
    Bool wasmax = con->maximized;
    U64 mv0 = g.moves;
    U64 dpx0 = g.composed_px, dt0 = instret();
    desktop_move(0, ox + stp, oy);
    U64 dti = instret() - dt0, dpx = g.composed_px - dpx0;
    Bool moved = con->x != ox;
    desktop_move(0, ox, oy);
    con->maximized = wasmax;
    g.moves = mv0;                                  // the bench is not a user's move
    // One studio frame: the source read, the FFT, the elements moved on and repainted (only when one is on
    // screen and its sound plays; the composing of their boxes is counted in).
    U64 vp0 = g.composed_px, vt0 = instret();
    Bool viz = dd_viz_now();
    U64 vti = instret() - vt0, vpx = g.composed_px - vp0;
    U64 px = (U64)d->width * d->height, cpx = (U64)con->content.w * con->content.h;
    kprintf("desktop bench: compose %ux%u: %u instructions (%u.%02u per pixel)\n", (U64)d->width, (U64)d->height,
            tc, tc / px, tc * 100 / px % 100);
    kprintf("desktop bench: scroll the console contents %ux%u: %u instructions (%u.%02u per pixel)\n",
            (U64)con->content.w, (U64)con->content.h, ts, ts / cpx, ts * 100 / cpx % 100);
    kprintf("desktop bench: idle poll of the open documents: %u instructions per pass (%u per second at 10 passes per second), "
            "%u element repaints and %u pixels composed in 16 passes (widgets apart: %u repaints, %u pixels)\n", ti, ti * 10,
            rep, pxc, wrep, wpx);
    if (moved) kprintf("desktop bench: one drag step: %u instructions, %u pixels\n", dti, dpx);
    else kprintf("desktop bench: one drag step: not measured (the console window cannot move)\n");
    if (viz) kprintf("desktop bench: one visualizer frame: %u instructions, %u pixels\n", vti, vpx);
    else kprintf("desktop bench: one visualizer frame: not measured (no SPECTRUM or SCOPE on screen with its sound playing)\n");
    kprintf("desktop bench: retired instructions (minstret): meaningful only under QEMU -icount -smp 1, or on a board\n");
}

static Bool desktop_run(const char* cmd) {
    if (shell_is_prefix("window", cmd) && (cmd[6] == ' ' || cmd[6] == '\0')) return window_run(cmd);
    if (StrCmp(cmd, "desktop") == 0 || StrCmp(cmd, "desktop status") == 0) {
        Window* con = desktop_window(0);
        if (!g.on) kprintf("Desktop: off (the console takes the whole screen)\n");
        else kprintf("Desktop: on, console window at %d,%d, %ux%u pixels, %ux%u characters; "
                     "%u moves, %u drags; %u window(s), focus %u\n", (I64)con->x, (I64)con->y,
                     (U64)con->w, (U64)con->h, (U64)con->cols, (U64)con->rows, g.moves, g.drags,
                     (U64)g.count, (U64)g.focus);
    } else if (StrCmp(cmd, "desktop on") == 0) {
        if (!display_state()->ready) kprintf("desktop: no usable display\n");
        desktop_enable(TRUE);
    } else if (StrCmp(cmd, "desktop off") == 0) {
        desktop_enable(FALSE);
    } else if (shell_is_prefix("desktop move ", cmd)) {
        const char* p = cmd + 13;
        I32 x = (I32)shell_parse_uint(p);
        I32 y = (I32)shell_parse_uint(next_word(p));
        if (!g.on) kprintf("desktop: off\n");
        else {
            desktop_move(0, x, y);
            kprintf("[DESKTOP] window at %d,%d\n", (I64)desktop_window(0)->x, (I64)desktop_window(0)->y);
        }
    } else if (StrCmp(cmd, "desktop heap") == 0) {
        MemStats ms = mem_get_stats();
        kprintf("desktop heap: %u bytes used, %u allocations, %u windows\n", ms.heap_used, ms.num_allocations, (U64)g.count);
    } else if (StrCmp(cmd, "desktop bench") == 0) {
        desktop_bench();
    } else if (shell_is_prefix("desktop", cmd) && (cmd[7] == ' ' || cmd[7] == '\0')) {
        kprintf("usage: desktop [status] | desktop on | desktop off | desktop move <x> <y> | desktop bench | desktop heap\n");
    } else {
        return FALSE;
    }
    return TRUE;
}

static U0 desktop_help(U0) {
    kprintf("  Desktop (windows: drag by the title bar, close with the red button, a press brings to the front)\n");
    kprintf("    desktop [status]   desktop on   desktop off   desktop move <x> <y>   desktop bench   desktop heap\n");
    kprintf("    window [list]   window new <cols> <rows> <title>   window text <id> <col> <row> <rrggbb> <text>\n");
    kprintf("    window front <id>   window move <id> <x> <y>   window size <id> <cols> <rows>   window close <id>\n");
    kprintf("    window min <id>   window restore <id>   window maximize <id>   (or the dock along the bottom)\n");
}

static const ShellExtension s_desktop_shell = { desktop_run, desktop_help, NULL, NULL };

U0 desktop_shell_register(U0) {
    shell_register(&s_desktop_shell);
}
