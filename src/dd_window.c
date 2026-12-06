// ============================================================================
// YesOS Desktop - DolDoc documents in windows (see doldoc.h). A document is
// read, parsed and laid out for the window's width; the window shows it
// scrolled, with a status line in its last row. Clicks and keys act on the
// document; `open:NAME` loads another document of the same folder in the
// same window.
// ============================================================================

#include "doldoc.h"
#include "theme.h"
#include "apps.h"
#include "files.h"
#include "kprintf.h"
#include "memory.h"
#include "shell.h"
#include "vfs.h"
#include "font.h"
#include "timer.h"
#include "studio.h"

#define DD_STATUS_BG    THEME_DEEP
#define DD_STATUS_TEXT  THEME_TEXT
#define DD_LINE_STEP    18             // one Up or Down: a text line
#define DD_WHEEL_STEP   (3 * DD_LINE_STEP)   // one wheel notch: three lines

#define DD_POLL_MS      100            // 10 Hz
#define DD_LIST_ROW_H   18

U64 dd_repaints;
U64 dd_repaint_px;                     // pixels those repaints showed (each its element's visible box)
U64 dd_panel_repaints;                 // the same for the panels' documents, counted apart
U64 dd_panel_px;
U64 dd_widget_repaints;                // CLOCK and GAUGE, counted apart from both
U64 dd_widget_px;
U64 dd_viz_repaints;                   // SPECTRUM and SCOPE, counted apart from all of those
U64 dd_viz_px;
U64 dd_viz_frames;
U64 dd_viz_skipped;
static U32 s_viz_docs;                 // documents with a SPECTRUM or SCOPE
static U64 s_next_viz;                 // uptime (ms) of the next studio frame
static U32 s_bound;                    // documents (windows and panels) with at least one live element
static U32 s_bound_panels;             // the panels among them
static U64 s_next_poll;                // uptime (ms) of the next poll

#define CELL_VALS  16                  // values a document's cell can set
#define CELL_NAME  64                  // longest name 63, with the NUL
#define CELL_VAL   64                  // longest value 63

typedef struct {
    char name[CELL_NAME];
    char val[CELL_VAL];
} CellVal;

typedef struct {
    Dd*   d;
    char  dir[VFS_MAX_PATH];           // folder of the document; "" when there is none
    char  label[VFS_MAX_PATH];         // shown in the status line: the path, or the title given
    I32   scroll;                      // pixels the document is scrolled up
    char  msg[96];                     // status line; empty: the label
    I32   cell;                        // the cell that runs this document's logic, -1 if none
    U32   gen;                         // which job of that cell (cell_app_generation when it was bound)
    CellVal cv[CELL_VALS];             // the values that cell set (doc_set); bound names look here first
    U32   ncv;
    Bool  cv_full;                     // the overflow was reported
    Bool  panel;                       // a panel's document: no status line, no scrolling, on the panel's ground
    I32   padx, pady;                  // panel: where the document starts in the contents
    U0  (*overlay)(Window* w);         // panel: drawn over the document after a full paint (may be NULL)
    U0  (*on_live)(Window* w);         // panel: after a live element was repainted (may be NULL)
} DdWin;

static U0 copy(char* out, U32 max, const char* in) {
    StrNCpy(out, in, max);
    out[max - 1] = '\0';
}

static const char* base_name(const char* path) {
    const char* n = path;
    for (const char* q = path; *q; q++) if (*q == '/' && q[1]) n = q + 1;
    return n;
}

static Bool has_prefix(const char* s, const char* p) {
    while (*p) if (*s++ != *p++) return FALSE;
    return TRUE;
}

static I32 view_h(const Window* w) {
    const DdWin* dw = (const DdWin*)w->data;
    if (dw && dw->panel) return w->content.h - 2 * dw->pady;
    return (I32)(w->rows - 1) * FONT_HEIGHT;
}

// Where the document's view starts in the contents: (0, 0), or a panel's padding.
static I32 org_x(const Window* w) { const DdWin* dw = (const DdWin*)w->data; return dw && dw->panel ? dw->padx : 0; }
static I32 org_y(const Window* w) { const DdWin* dw = (const DdWin*)w->data; return dw && dw->panel ? dw->pady : 0; }

static I32 max_scroll(const Window* w, const Dd* d) {
    I32 m = d->height - view_h(w);
    return m > 0 ? m : 0;
}

static U0 draw_panel_doc(Window* w) {
    DdWin* dw = (DdWin*)w->data;
    if (!w->placed) return;
    SurfaceDamageFn saved = w->content.damage;
    w->content.damage = NULL;
    surf_blit(&w->content, 0, 0, &w->ground);
    dw->d->ground = &w->ground;
    dw->d->gx = dw->padx;
    dw->d->gy = dw->pady;
    Surface v = surf_view(&w->content, dw->padx, dw->pady, w->content.w - 2 * dw->padx, view_h(w));
    dd_paint(dw->d, &v, 0);
    if (dw->overlay) dw->overlay(w);
    w->content.damage = saved;
    desktop_show(w);
}

static U0 draw(Window* w) {
    DdWin* dw = (DdWin*)w->data;
    if (dw->panel) { draw_panel_doc(w); return; }
    SurfaceDamageFn saved = w->content.damage;
    w->content.damage = NULL;
    surf_fill(&w->content, 0, 0, w->content.w, w->content.h, WIN_PAPER);
    Surface v = surf_view(&w->content, 0, 0, w->content.w, view_h(w));
    dd_paint(dw->d, &v, dw->scroll);
    I32 y = view_h(w);
    surf_fill(&w->content, 0, y, w->content.w, FONT_HEIGHT, DD_STATUS_BG);
    const char* t = dw->msg[0] ? dw->msg : dw->label;
    I32 x = FONT_WIDTH;
    for (U32 n = 0; *t && n < w->cols - 2; n++, x += FONT_WIDTH)
        surf_glyph(&w->content, x, y, font_utf8_next(&t), DD_STATUS_TEXT, 0, FALSE);
    w->content.damage = saved;
    desktop_show(w);
}

static U0 relayout(Window* w) {
    DdWin* dw = (DdWin*)w->data;
    dd_layout(dw->d, w->content.w - 2 * org_x(w));
    I32 m = max_scroll(w, dw->d);
    if (dw->scroll > m) dw->scroll = m;
}

static U0 title_of(Window* w) {
    DdWin* dw = (DdWin*)w->data;
    desktop_set_title(w, dw->d->title[0] ? dw->d->title : base_name(dw->label));
}

// The file at path, parsed. NULL with why set.
static Dd* load_file(const char* path, char* why, U32 why_max) {
    size_t size = 0;
    U8* data = files_read(path, &size);
    if (!data) { ksnprintf(why, why_max, "no such file"); return NULL; }
    if (size > DD_MAX_SOURCE) {
        ksnprintf(why, why_max, "too large (%u bytes, the limit is %u)", (U64)size, (U64)DD_MAX_SOURCE);
        Free(data);
        return NULL;
    }
    Dd* d = dd_parse((const char*)data, size);
    Free(data);
    if (!d) ksnprintf(why, why_max, "out of memory");
    return d;
}

// ---- live elements ----------------------------------------------------------------------

static U32 hash_mix(U32 h, U32 v) { return (h ^ v) * 16777619u; }

// The rows of a LIST that can be on screen, as one number: all of them if they fit in the window,
// else the rows from the top of the view for one view's height. A poll costs that, not e->num.
static U32 list_sig(const Window* w, const DdWin* dw, const DdEntry* e, const DdLive* L) {
    char row[DD_TEXT_MAX + 1];
    U32 h = 2166136261u;
    I32 first = 0, rows = e->num, fit = view_h(w) / DD_LIST_ROW_H + 2;         // partial rows at both edges
    if (rows > fit) {
        if (dw->scroll > e->y) first = (dw->scroll - e->y) / DD_LIST_ROW_H;
        if (first > rows) first = rows;
        rows -= first;
        if (rows > fit) rows = fit;
    }
    for (I32 r = 0; r < rows; r++) {
        U32 n = dd_list_row(L, (U32)(L->top + first + r), row);
        h = hash_mix(h, n ? 1u : 0u);
        if (!n) break;
        for (const char* c = row; *c; c++) h = hash_mix(h, (U32)(U8)*c);
        h = hash_mix(h, 256u);
    }
    return h;
}

static const CellVal* cell_val(const DdWin* dw, const char* name) {
    for (U32 i = 0; i < dw->ncv; i++)
        if (StrCmp(dw->cv[i].name, name) == 0) return &dw->cv[i];
    return NULL;
}

// Reads the value again: the document's cell's first (VAL and BAR), then the service.
// TRUE if what the element shows has changed.
static Bool is_viz(DdKind k) { return k == DD_SPECTRUM || k == DD_SCOPE; }

static Bool refresh(const Window* w, const DdWin* dw, const DdEntry* e, DdLive* L) {
    Bool changed = FALSE;
    if (is_viz(e->kind)) {                                 // the studio's frames move it; here only the source is found
        if (L->src) return FALSE;
        L->src = svc_source_find(e->text);
        return L->src != NULL;
    }
    char buf[DD_TEXT_MAX + 1];
    const CellVal* cv = e->kind == DD_LIST ? NULL : cell_val(dw, e->text);
    if (cv) {
        if (!L->cell) { L->cell = TRUE; changed = TRUE; }
        copy(buf, sizeof(buf), cv->val);                   // plain text: never parsed, never an action
    } else {
        L->cell = FALSE;
        if (!L->item) {                                    // a service that appears later is picked up
            L->item = svc_find(e->text);
            if (!L->item) return FALSE;
            changed = TRUE;
        }
        if (e->kind == DD_LIST) {
            dd_list_row(L, 0, buf);                        // a service may renew its listing at row 0 (files.music)
            if (L->sel >= 0 && !dd_list_row(L, (U32)L->sel, buf)) { L->sel = -1; changed = TRUE; }
            while (L->top > 0 && !dd_list_row(L, (U32)(L->top + e->num - 1), buf)) {   // a shorter list: no empty rows at the end
                L->top--;
                changed = TRUE;
            }
            U32 sig = list_sig(w, dw, e, L);
            if (sig != L->sig) { L->sig = sig; changed = TRUE; }
            return changed;
        }
        buf[0] = '\0';
        if (L->item->value) L->item->value(buf, sizeof(buf));
        buf[sizeof(buf) - 1] = '\0';
    }
    if (e->kind == DD_BAR) {
        I32 level = dd_bar_value(buf);
        if (level != L->level) { L->level = level; changed = TRUE; }
        return changed;
    }
    U32 cap = e->kind == DD_VALUE && e->num > 0 && e->num < DD_TEXT_MAX ? (U32)e->num : DD_TEXT_MAX;
    buf[cap] = '\0';                                       // a longer value is cut to the box
    if (StrCmp(buf, L->text) != 0) { copy(L->text, sizeof(L->text), buf); changed = TRUE; }
    return changed;
}

// Gives every VAL, BAR and LIST of d its DdLive (out of memory: none, and they paint nothing).
static Bool is_live(DdKind k) {
    return k == DD_VALUE || k == DD_BAR || k == DD_LIST || k == DD_CLOCK || k == DD_GAUGE || is_viz(k);
}

static Bool has_viz(const Dd* d) {
    for (U32 i = 0; d && i < d->nlive; i++) if (is_viz(d->e[d->live[i].entry].kind)) return TRUE;
    return FALSE;
}

static U0 bind(const Window* w, const DdWin* dw, Dd* d) {
    U32 n = 0;
    for (U32 i = 0; i < d->count; i++)
        if (is_live(d->e[i].kind)) n++;
    if (!n) return;
    d->live = (DdLive*)Malloc((size_t)n * sizeof(DdLive));
    if (!d->live) return;
    MemSet(d->live, 0, (size_t)n * sizeof(DdLive));
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if (!is_live(e->kind)) continue;
        DdLive* L = &d->live[d->nlive];
        L->entry = i;
        L->sel = -1;
        L->level = -1;
        L->sig = 0;
        e->live = ++d->nlive;
        if (is_viz(e->kind)) {
            L->viz = (DdViz*)Malloc(sizeof(DdViz));       // out of memory: the element draws nothing
            if (L->viz) MemSet(L->viz, 0, sizeof(DdViz));
        }
        refresh(w, dw, e, L);
    }
}

// The window takes d in place of the one it has (freed), live elements bound.
static U0 adopt(const Window* w, DdWin* dw, Dd* d) {
    if (dw->d && dw->d->nlive) { s_bound--; if (dw->panel) s_bound_panels--; }
    if (has_viz(dw->d)) s_viz_docs--;
    dd_free(dw->d);
    dw->d = d;
    dw->scroll = 0;
    bind(w, dw, d);
    if (d->nlive) { s_bound++; if (dw->panel) s_bound_panels++; }
    if (has_viz(d)) s_viz_docs++;
}

// Paints one live element again over its visible part and shows just that part.
static U0 repaint_live(Window* w, DdLive* L) {
    DdWin* dw = (DdWin*)w->data;
    const DdEntry* e = &dw->d->e[L->entry];
    if (e->w <= 0 || e->h <= 0) return;                    // inside a folded tree
    if (dw->panel && !w->placed) return;
    I32 ox = org_x(w), oy = org_y(w);
    Surface area = surf_view(&w->content, ox, oy, w->content.w - 2 * ox, view_h(w));   // the document's view
    Surface v = surf_view(&area, e->x, e->y - dw->scroll, e->w, e->h);
    I32 vh = area.h;
    if (!v.px) return;
    I32 x0 = e->x < 0 ? 0 : e->x, y0 = e->y - dw->scroll < 0 ? 0 : e->y - dw->scroll;
    if (y0 >= vh) return;
    if (y0 + v.h > vh) v = surf_view(&area, x0, y0, v.w, vh - y0);   // not into the status line
    dd_paint_at(dw->d, L->entry, &v, x0, y0 + dw->scroll);
    desktop_show_rect(w, ox + x0, oy + y0, v.w, v.h);
    if (is_viz(e->kind)) { dd_viz_repaints++; dd_viz_px += (U64)v.w * (U64)v.h; }
    else if (e->kind == DD_CLOCK || e->kind == DD_GAUGE) { dd_widget_repaints++; dd_widget_px += (U64)v.w * (U64)v.h; }
    else if (dw->panel) { dd_panel_repaints++; dd_panel_px += (U64)v.w * (U64)v.h; }
    else { dd_repaints++; dd_repaint_px += (U64)v.w * (U64)v.h; }
    if (dw->on_live) dw->on_live(w);
}

static DdLive* first_list(Dd* d) {
    for (U32 i = 0; i < d->nlive; i++)
        if (d->e[d->live[i].entry].kind == DD_LIST && d->live[i].item) return &d->live[i];
    return NULL;
}

// Selects row `sel` of L (which exists) and keeps it in the rows shown.
static U0 list_select(Window* w, DdLive* L, I32 sel) {
    DdWin* dw = (DdWin*)w->data;
    I32 rows = dw->d->e[L->entry].num;
    L->sel = sel;
    if (sel < L->top) L->top = sel;
    if (sel >= L->top + rows) L->top = sel - rows + 1;
    L->sig = list_sig(w, dw, &dw->d->e[L->entry], L);
    repaint_live(w, L);
}

// Up (-1) or Down (+1) in the first list; selection starts at the first row.
static Bool list_step(Window* w, I32 dir) {
    DdWin* dw = (DdWin*)w->data;
    DdLive* L = first_list(dw->d);
    if (!L) return FALSE;
    char row[DD_TEXT_MAX + 1];
    I32 want = L->sel < 0 ? 0 : L->sel + dir;
    if (want >= 0 && dd_list_row(L, (U32)want, row) && want != L->sel) list_select(w, L, want);
    return TRUE;
}

// Click at document point (x, y) on a list row: selects it. TRUE if a list was hit.
static Bool list_click(Window* w, I32 x, I32 y) {
    DdWin* dw = (DdWin*)w->data;
    for (U32 i = 0; i < dw->d->nlive; i++) {
        DdLive* L = &dw->d->live[i];
        const DdEntry* e = &dw->d->e[L->entry];
        if (e->kind != DD_LIST || !L->item || e->w <= 0 || x < e->x || x >= e->x + e->w || y < e->y || y >= e->y + e->h)
            continue;
        I32 row = L->top + (y - e->y) / DD_LIST_ROW_H;
        char text[DD_TEXT_MAX + 1];
        if (dd_list_row(L, (U32)row, text) && row != L->sel) list_select(w, L, row);
        return TRUE;
    }
    return FALSE;
}

// ---- actions ----------------------------------------------------------------------------

// A file name that stays in the folder it is looked up in: not empty, no '/', no "..".
Bool dd_plain_name(const char* n) {
    if (!*n) return FALSE;
    for (const char* p = n; *p; p++) {
        if (*p == '/') return FALSE;
        if (p[0] == '.' && p[1] == '.') return FALSE;
    }
    return TRUE;
}

static U0 refuse(Window* w, const char* target) {
    DdWin* dw = (DdWin*)w->data;
    ksnprintf(dw->msg, sizeof(dw->msg), "open refused: %s", *target ? target : "(no file name)");
    kprintf("[DOC] open refused: %s\n", *target ? target : "(no file name)");
    draw(w);
}

static U0 open_name(Window* w, const char* name) {
    DdWin* dw = (DdWin*)w->data;
    if (!dw->dir[0] || !dd_plain_name(name)) { refuse(w, name); return; }
    char path[VFS_MAX_PATH], why[64];
    if (StrCmp(dw->dir, "/") == 0) ksnprintf(path, sizeof(path), "/%s", name);
    else ksnprintf(path, sizeof(path), "%s/%s", dw->dir, name);
    Dd* d = load_file(path, why, sizeof(why));
    if (!d) {
        ksnprintf(dw->msg, sizeof(dw->msg), "%s: %s", name, why);
        draw(w);
        return;
    }
    adopt(w, dw, d);
    dw->msg[0] = '\0';
    copy(dw->label, sizeof(dw->label), path);
    relayout(w);
    title_of(w);
    draw(w);
}

// `open:NAME` loads a document; anything else is a service action, `name` or
// `name arg`. With no argument of its own it gets the selected row of the
// document's list (decimal), or "" if there is none. The shell's own actions
// (dock.*, topbar.*) run only from a panel's document, never from a file.
static U0 run_action(Window* w, const char* action) {
    if (has_prefix(action, "open:")) { open_name(w, action + 5); return; }
    char name[DD_ACTION_MAX], arg[DD_ACTION_MAX];
    if (dd_split_action(action, name, sizeof(name), arg, sizeof(arg))) {
        if (!((DdWin*)w->data)->panel && (has_prefix(name, "dock.") || has_prefix(name, "topbar."))) {
            kprintf("[DOC] action refused: %s belongs to the shell's panels\n", name);   // not from a file on disk
            return;
        }
        DdLive* L = first_list(((DdWin*)w->data)->d);
        if (!arg[0] && L && L->sel >= 0) ksnprintf(arg, sizeof(arg), "%u", (U64)L->sel);
        if (svc_act(name, arg)) return;
    }
    kprintf("[DOC] action not available yet: %s\n", action);
}

static Bool doc_key(Window* w, U32 key);

// BT,"label",n: event n for the document's cell, or a message if it has none running.
static U0 run_number(Window* w, U32 n) {
    DdWin* dw = (DdWin*)w->data;
    I32 r = apps_doc_action(dw->cell, dw->gen, n);
    if (r == APPS_ACTION_SENT) {
        if (dw->msg[0]) { dw->msg[0] = '\0'; draw(w); }   // an old message no longer holds
        return;
    }
    ksnprintf(dw->msg, sizeof(dw->msg), r == APPS_ACTION_FULL ? "the app is busy: button %u dropped" : "no app is running for button %u", (U64)n);
    draw(w);
}

// ---- the cell of a document ----------------------------------------------------------------

static U0 doc_close(Window* w);

Bool dd_is_doc(const Window* w) {
    return w && w->on_close == doc_close && w->data;      // the Start menu is one too (it replaces on_key)
}

U0 dd_set_status(Window* w, const char* msg) {
    if (!dd_is_doc(w)) return;
    copy(((DdWin*)w->data)->msg, sizeof(((DdWin*)w->data)->msg), msg);
    draw(w);
}

U0 dd_cell_attach(Window* w, U32 cell, U32 gen) {
    DdWin* dw = (DdWin*)w->data;
    dw->cell = (I32)cell;
    dw->gen = gen;
}

// doc_set: stores name = value, nothing else; the poll shows it (at most every 100 ms). FALSE: refused.
Bool dd_cell_set(Window* w, U32 cell, U32 gen, const char* name, const char* value) {
    if (!dd_is_doc(w)) return FALSE;
    DdWin* dw = (DdWin*)w->data;
    if (dw->cell != (I32)cell || dw->gen != gen) return FALSE;
    CellVal* c = (CellVal*)cell_val(dw, name);
    if (!c) {
        if (dw->ncv >= CELL_VALS) {
            if (!dw->cv_full) {
                dw->cv_full = TRUE;
                kprintf("[DOC] window %u: the app's %u values are all in use; new names are refused\n", (U64)w->id,
                        (U64)CELL_VALS);
            }
            return FALSE;
        }
        c = &dw->cv[dw->ncv++];
        copy(c->name, sizeof(c->name), name);
    }
    copy(c->val, sizeof(c->val), value);
    return TRUE;
}

// The app ended on its own (or was stopped): the values stay as they are.
U0 dd_cell_ended(Window* w, const char* how) {
    if (!dd_is_doc(w)) return;
    DdWin* dw = (DdWin*)w->data;
    ksnprintf(dw->msg, sizeof(dw->msg), "app %s: values frozen", how);
    draw(w);
}

// ---- window program ---------------------------------------------------------------------


static U0 doc_click(Window* w, I32 x, I32 y, Bool dbl) {
    (U0)dbl;
    DdWin* dw = (DdWin*)w->data;
    if (!dw) return;
    x -= org_x(w);
    y -= org_y(w);
    if (y < 0 || y >= view_h(w)) return;
    if (list_click(w, x, y + dw->scroll)) return;
    DdEntry* e = dd_hit(dw->d, x, y + dw->scroll);
    if (!e) return;
    if (e->kind == DD_BUTTON && e->numeric) {
        run_number(w, (U32)e->num);
        return;
    }
    if (e->kind == DD_BUTTON || e->kind == DD_LINK || e->kind == DD_SPRITE || e->kind == DD_VALUE) {   // dd_hit: these have an action
        char action[DD_ACTION_MAX];                        // the entry is freed if the action loads a document
        copy(action, sizeof(action), e->action);
        run_action(w, action);
        return;
    }
    dw->msg[0] = '\0';
    if (dd_toggle(dw->d, e)) relayout(w);
    draw(w);
}

// Scrolled to top (clamped). A step smaller than the view moves the pixels
// that stay and paints only the rows that come into view.
static U0 scroll_to(Window* w, I32 top) {
    DdWin* dw = (DdWin*)w->data;
    I32 m = max_scroll(w, dw->d);
    if (top < 0) top = 0;
    if (top > m) top = m;
    I32 delta = top - dw->scroll, vh = view_h(w);
    if (delta == 0) return;
    dw->scroll = top;
    if (delta >= vh || -delta >= vh) { draw(w); return; }
    SurfaceDamageFn saved = w->content.damage;
    w->content.damage = NULL;
    Surface v = surf_view(&w->content, 0, 0, w->content.w, vh);
    surf_scroll(&v, 0, 0, v.w, v.h, delta, WIN_PAPER);
    I32 y0 = delta > 0 ? vh - delta : 0, n = delta > 0 ? delta : -delta;
    Surface band = surf_view(&v, 0, y0, v.w, n);           // the exposed rows, already paper
    dd_paint(dw->d, &band, dw->scroll + y0);
    w->content.damage = saved;
    desktop_show(w);
}

static U0 doc_wheel(Window* w, I32 steps) {
    DdWin* dw = (DdWin*)w->data;
    scroll_to(w, dw->scroll - steps * DD_WHEEL_STEP);
}

static Bool doc_key(Window* w, U32 key) {
    DdWin* dw = (DdWin*)w->data;
    I32 top = dw->scroll;
    switch (key) {
    case WKEY_UP:       if (list_step(w, -1)) return TRUE; top -= DD_LINE_STEP; break;
    case WKEY_DOWN:     if (list_step(w, 1)) return TRUE; top += DD_LINE_STEP; break;
    case WKEY_ENTER: {                                 // the first button's action, on the selected row
        DdLive* L = first_list(dw->d);
        if (!L || L->sel < 0) return TRUE;
        for (U32 i = 0; i < dw->d->count; i++) {
            if (dw->d->e[i].kind != DD_BUTTON) continue;
            if (dw->d->e[i].numeric) { run_number(w, (U32)dw->d->e[i].num); break; }
            char action[DD_ACTION_MAX];
            copy(action, sizeof(action), dw->d->e[i].action);
            run_action(w, action);
            break;
        }
        return TRUE;
    }
    case WKEY_PAGEUP:   top -= view_h(w); break;
    case WKEY_PAGEDOWN: top += view_h(w); break;
    case WKEY_HOME:     top = 0; break;
    case WKEY_END:      top = max_scroll(w, dw->d); break;
    default: return TRUE;
    }
    scroll_to(w, top);
    return TRUE;
}

// One pass over every open, visible document: each live element is read
// again and repainted only if what it shows changed.
U0 dd_poll_now(U0) {
    DesktopState* ds = desktop_state();
    if (!s_bound || !ds->on) return;
    for (U32 id = 0; id < ds->next_id; id++) {             // by id each time: nothing is held across a repaint
        Window* w = desktop_window(id);
        if (!w || w->minimized || w->on_key != doc_key) continue;
        DdWin* dw = (DdWin*)w->data;
        for (U32 i = 0; dw && i < dw->d->nlive; i++) {
            DdLive* L = &dw->d->live[i];
            if (refresh(w, dw, &dw->d->e[L->entry], L)) repaint_live(w, L);
        }
    }
    for (U32 k = 0; k < PANEL_MAX; k++) {                  // the panels' documents, always shown
        Window* p = desktop_panel(k);
        if (!p || p->on_click != doc_click || !p->data) continue;
        DdWin* dw = (DdWin*)p->data;
        for (U32 i = 0; i < dw->d->nlive; i++) {
            DdLive* L = &dw->d->live[i];
            if (refresh(p, dw, &dw->d->e[L->entry], L)) repaint_live(p, L);
        }
    }
}

// ---- the studio's frames ------------------------------------------------------------------

static I16 s_peek[2 * STUDIO_FFT_N];   // the frames of this studio frame
static U64 s_power[STUDIO_FFT_N / 2];  // and their spectrum, once a frame

// Is the element on screen: its window not minimised and the element inside the document's view.
static Bool viz_shown(const Window* w, const DdWin* dw, const DdEntry* e) {
    if (w->minimized || e->w <= 0 || e->h <= 0) return FALSE;
    return e->y + e->h > dw->scroll && e->y < dw->scroll + view_h(w);
}

// One studio frame for every SPECTRUM and SCOPE on screen: their source read once (and the FFT run once, if a
// SPECTRUM is among them), each element moved on and repainted over its own box. A source that is not playing
// turns an element back to its idle picture once. A source that asks for the time back skips the frame for all.
// TRUE if a frame was analysed.
Bool dd_viz_now(U0) {
    DesktopState* ds = desktop_state();
    if (!s_viz_docs || !ds->on) return FALSE;
    const SvcSource* got = NULL;                           // the source read this frame, and what it gave
    I32 n = 0;
    U32 rate = 0;
    Bool fft = FALSE, analysed = FALSE;
    for (U32 id = 0; id < ds->next_id; id++) {
        Window* w = desktop_window(id);
        if (!w || w->on_key != doc_key || !w->data) continue;
        DdWin* dw = (DdWin*)w->data;
        for (U32 i = 0; i < dw->d->nlive; i++) {
            DdLive* L = &dw->d->live[i];
            const DdEntry* e = &dw->d->e[L->entry];
            if (!is_viz(e->kind) || !L->src || !L->viz || !viz_shown(w, dw, e)) continue;
            if (L->src != got) {                           // (one source in practice: audio.peek)
                got = L->src;
                rate = 0;
                n = got->peek(s_peek, STUDIO_FFT_N, &rate);
                fft = FALSE;
                if (n < 0) { dd_viz_skipped++; return FALSE; }   // the audio first: no frame now
            }
            DdViz* v = L->viz;
            if (n <= 0) {                                  // not playing: the idle picture, once
                if (!v->active) continue;
                MemSet(v, 0, sizeof(DdViz));
                repaint_live(w, L);
                continue;
            }
            v->active = TRUE;
            if (e->kind == DD_SPECTRUM) {
                I16 now[STUDIO_BANDS_MAX];
                if (!fft) { studio_power(s_peek, (U32)n, s_power); fft = TRUE; }
                studio_bands(s_power, rate, (U32)e->num, now);
                dd_spectrum_step(v->level, v->peak, v->hold, now, (U32)e->num);
            } else {
                v->frames = dd_scope_take(s_peek, (U32)n, v->samples);
            }
            analysed = TRUE;
            repaint_live(w, L);
        }
    }
    if (analysed) dd_viz_frames++;
    return analysed;
}

U0 dd_poll(U0) {
    if (!s_bound) return;                                  // nothing live anywhere: one compare
    U64 now = timer_get_uptime_ms();
    if (s_viz_docs && now >= s_next_viz) {                 // at most DD_VIZ_MS apart; late frames are not made up
        s_next_viz = now + DD_VIZ_MS;
        dd_viz_now();
    }
    if (now < s_next_poll) return;
    s_next_poll = now + DD_POLL_MS;
    dd_poll_now();
}

static U0 doc_resized(Window* w, const Surface* old) {
    (U0)old;
    relayout(w);
    draw(w);
}

static U0 doc_close(Window* w) {
    DdWin* dw = (DdWin*)w->data;
    if (!dw) return;
    if (dw->d && dw->d->nlive) { s_bound--; if (dw->panel) s_bound_panels--; }
    if (has_viz(dw->d)) s_viz_docs--;
    if (dw->cell >= 0) apps_doc_closed(w->id, (U32)dw->cell, dw->gen);   // stops its cell
    dd_free(dw->d);
    Free(dw);
    w->data = NULL;
}

// Takes d (freed on failure).
static Window* make_window(Dd* d, const char* dir, const char* label, const char* title) {
    DdWin* dw = (DdWin*)Malloc(sizeof(DdWin));
    Window* w = dw ? desktop_new_window(VIEW_COLS, VIEW_ROWS, title) : NULL;
    if (!w) {
        if (dw) Free(dw);
        dd_free(d);
        return NULL;
    }
    MemSet(dw, 0, sizeof(*dw));
    dw->cell = -1;
    adopt(w, dw, d);
    if (dir) copy(dw->dir, sizeof(dw->dir), dir);
    copy(dw->label, sizeof(dw->label), label);
    w->data = dw;
    w->on_key = doc_key;
    w->on_click = doc_click;
    w->on_wheel = doc_wheel;
    w->on_close = doc_close;
    w->on_resize = doc_resized;
    relayout(w);
    title_of(w);
    draw(w);
    return w;
}

// ---- panels ------------------------------------------------------------------------------

Bool dd_panel_set(Window* p, const char* src, size_t len, I32 padx, I32 pady, U0 (*overlay)(Window* w),
                  U0 (*on_live)(Window* w)) {
    if (!p || !p->panel) return FALSE;
    Dd* d = dd_parse(src, len);
    if (!d) return FALSE;
    DdWin* dw = (DdWin*)p->data;
    if (!dw) {
        dw = (DdWin*)Malloc(sizeof(DdWin));
        if (!dw) { dd_free(d); return FALSE; }
        MemSet(dw, 0, sizeof(*dw));
        dw->cell = -1;
        dw->panel = TRUE;
        p->data = dw;
        p->on_click = doc_click;
    }
    dw->padx = padx;
    dw->pady = pady;
    dw->overlay = overlay;
    dw->on_live = on_live;
    adopt(p, dw, d);
    return TRUE;
}

U0 dd_panel_measure(Window* p, I32 width, I32* w, I32* h) {
    *w = *h = 0;
    DdWin* dw = p ? (DdWin*)p->data : NULL;
    if (!dw || !dw->panel) return;
    dd_layout(dw->d, width);
    for (U32 i = 0; i < dw->d->count; i++) {
        const DdEntry* e = &dw->d->e[i];
        if (e->x + e->w > *w) *w = e->x + e->w;
        if (e->y + e->h > *h) *h = e->y + e->h;
    }
}

U0 dd_panel_draw(Window* p) {
    DdWin* dw = p ? (DdWin*)p->data : NULL;
    if (!dw || !dw->panel || !p->placed) return;
    relayout(p);
    draw(p);
}

Dd* dd_panel_doc(Window* p) {
    DdWin* dw = p ? (DdWin*)p->data : NULL;
    return dw && dw->panel ? dw->d : NULL;
}

Window* dd_open(const char* path, char* why, U32 why_max) {
    char canon[VFS_MAX_PATH];
    if (!vfs_resolve_path(path, canon, sizeof(canon))) copy(canon, sizeof(canon), path);
    Dd* d = load_file(canon, why, why_max);
    if (!d) return NULL;
    char dir[VFS_MAX_PATH];
    copy(dir, sizeof(dir), canon);
    U32 n = (U32)StrLen(dir);
    while (n > 0 && dir[n - 1] != '/') n--;
    if (n <= 1) copy(dir, sizeof(dir), "/");               // the root, or no '/' at all
    else dir[n - 1] = '\0';                                // the folder
    Window* w = make_window(d, dir, canon, base_name(canon));
    if (!w) ksnprintf(why, why_max, "no room for another window");
    return w;
}

Window* dd_open_source(const char* src, size_t len, const char* base_dir, const char* title) {
    Dd* d = dd_parse(src, len);
    if (!d) return NULL;
    return make_window(d, base_dir, title, title);
}

// ---- console: `doc` ---------------------------------------------------------------------

static Window* newest_doc(U0) {
    DesktopState* ds = desktop_state();
    Window* f = desktop_window(ds->focus);
    if (f && f->on_key == doc_key) return f;
    for (U32 id = ds->next_id; id-- > 0;) {
        Window* w = desktop_window(id);
        if (w && w->on_key == doc_key) return w;
    }
    return NULL;
}

static Bool doc_run(const char* cmd) {
    if (StrCmp(cmd, "doc status") == 0) {
        Window* w = newest_doc();
        if (!w) kprintf("doc: no document open\n");
        else {
            DdWin* dw = (DdWin*)w->data;
            kprintf("Doc %u: %s, %u entries, scroll %d, status \"%s\"\n", (U64)w->id, dw->label, (U64)dw->d->count,
                    (I64)dw->scroll, dw->msg);
        }
        kprintf("Live: %u bound document(s), %u element repaints, %u pixels composed, %u pixels repainted; "
                "panels: %u bound, %u element repaints, %u pixels repainted; widgets: %u element repaints, %u pixels repainted\n",
                (U64)(s_bound - s_bound_panels), dd_repaints, desktop_state()->composed_px, dd_repaint_px, (U64)s_bound_panels,
                dd_panel_repaints, dd_panel_px, dd_widget_repaints, dd_widget_px);
        kprintf("Studio: %u document(s), %u frames analysed, %u skipped, %u element repaints, %u pixels repainted\n",
                (U64)s_viz_docs, dd_viz_frames, dd_viz_skipped, dd_viz_repaints, dd_viz_px);
        return TRUE;
    }
    if (StrCmp(cmd, "doc") == 0 || shell_is_prefix("doc ", cmd)) {
        const char* p = cmd[3] ? cmd + 4 : "";
        if (has_prefix(p, "set") && (!p[3] || p[3] == ' ')) { svc_doc_set(p + 3); return TRUE; }
        if (!has_prefix(p, "open") || (p[4] && p[4] != ' ')) { kprintf("usage: doc open <file.DD> | doc status | doc set <name> <value>\n"); return TRUE; }
        p += 4;
        while (*p == ' ') p++;
        if (!*p) { kprintf("usage: doc open <file.DD>\n"); return TRUE; }
        if (!desktop_state()->on) { kprintf("doc: the desktop is off\n"); return TRUE; }
        char why[96];
        Window* w = dd_open(p, why, sizeof(why));
        if (w) kprintf("[DOC] window %u: %s\n", (U64)w->id, ((DdWin*)w->data)->label);
        else kprintf("doc: %s: %s\n", p, why);
        return TRUE;
    }
    return FALSE;
}

static U0 doc_help(U0) {
    kprintf("  DolDoc (documents in windows: arrows, PageUp/PageDown, Home/End scroll; Enter on a .DD\n");
    kprintf("         in the file browser opens one)\n");
    kprintf("    doc open <file.DD>   doc status   doc set <name> <value>  (shell.<name>, for VAL/BAR/LIST)\n");
}

static const ShellExtension s_doc_shell = { doc_run, doc_help, NULL, NULL };

U0 dd_shell_register(U0) {
    shell_register(&s_doc_shell);
}
