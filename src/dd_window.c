// ============================================================================
// YesOS Desktop - DolDoc documents in windows (see doldoc.h). A document is
// read, parsed and laid out for the window's width; the window shows it
// scrolled, with a status line in its last row. Clicks and keys act on the
// document; `open:NAME` loads another document of the same folder in the
// same window.
// ============================================================================

#include "doldoc.h"
#include "files.h"
#include "kprintf.h"
#include "memory.h"
#include "shell.h"
#include "vfs.h"
#include "font.h"

#define DD_STATUS_BG    0xD8D4C8
#define DD_STATUS_TEXT  0x404040
#define DD_LINE_STEP    18             // one Up or Down: a text line
#define DD_WHEEL_STEP   (3 * DD_LINE_STEP)   // one wheel notch: three lines

typedef struct {
    Dd*   d;
    char  dir[VFS_MAX_PATH];           // folder of the document; "" when there is none
    char  label[VFS_MAX_PATH];         // shown in the status line: the path, or the title given
    I32   scroll;                      // pixels the document is scrolled up
    char  msg[96];                     // status line; empty: the label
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

static I32 view_h(const Window* w) { return (I32)(w->rows - 1) * FONT_HEIGHT; }

static I32 max_scroll(const Window* w, const Dd* d) {
    I32 m = d->height - view_h(w);
    return m > 0 ? m : 0;
}

static U0 draw(Window* w) {
    DdWin* dw = (DdWin*)w->data;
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
    dd_layout(dw->d, w->content.w);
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

// ---- actions ----------------------------------------------------------------------------

static Bool plain_name(const char* n) {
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
    if (!dw->dir[0] || !plain_name(name)) { refuse(w, name); return; }
    char path[VFS_MAX_PATH], why[64];
    if (StrCmp(dw->dir, "/") == 0) ksnprintf(path, sizeof(path), "/%s", name);
    else ksnprintf(path, sizeof(path), "%s/%s", dw->dir, name);
    Dd* d = load_file(path, why, sizeof(why));
    if (!d) {
        ksnprintf(dw->msg, sizeof(dw->msg), "%s: %s", name, why);
        draw(w);
        return;
    }
    dd_free(dw->d);
    dw->d = d;
    dw->scroll = 0;
    dw->msg[0] = '\0';
    copy(dw->label, sizeof(dw->label), path);
    relayout(w);
    title_of(w);
    draw(w);
}

static U0 run_action(Window* w, const char* action) {
    if (has_prefix(action, "open:")) open_name(w, action + 5);
    else kprintf("[DOC] action not available yet: %s\n", action);
}

// ---- window program ---------------------------------------------------------------------

static Bool doc_key(Window* w, U32 key);

static U0 doc_click(Window* w, I32 x, I32 y, Bool dbl) {
    (U0)dbl;
    DdWin* dw = (DdWin*)w->data;
    if (y < 0 || y >= view_h(w)) return;
    DdEntry* e = dd_hit(dw->d, x, y + dw->scroll);
    if (!e) return;
    if (e->kind == DD_BUTTON || e->kind == DD_LINK) {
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
    case WKEY_UP:       top -= DD_LINE_STEP; break;
    case WKEY_DOWN:     top += DD_LINE_STEP; break;
    case WKEY_PAGEUP:   top -= view_h(w); break;
    case WKEY_PAGEDOWN: top += view_h(w); break;
    case WKEY_HOME:     top = 0; break;
    case WKEY_END:      top = max_scroll(w, dw->d); break;
    default: return TRUE;
    }
    scroll_to(w, top);
    return TRUE;
}

static U0 doc_resized(Window* w, const Surface* old) {
    (U0)old;
    relayout(w);
    draw(w);
}

static U0 doc_close(Window* w) {
    DdWin* dw = (DdWin*)w->data;
    if (!dw) return;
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
    dw->d = d;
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
        if (!w) { kprintf("doc: no document open\n"); return TRUE; }
        DdWin* dw = (DdWin*)w->data;
        kprintf("Doc %u: %s, %u entries, scroll %d, status \"%s\"\n", (U64)w->id, dw->label, (U64)dw->d->count,
                (I64)dw->scroll, dw->msg);
        return TRUE;
    }
    if (StrCmp(cmd, "doc") == 0 || shell_is_prefix("doc ", cmd)) {
        const char* p = cmd[3] ? cmd + 4 : "";
        if (!has_prefix(p, "open") || (p[4] && p[4] != ' ')) { kprintf("usage: doc open <file.DD> | doc status\n"); return TRUE; }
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
    kprintf("    doc open <file.DD>   doc status\n");
}

static const ShellExtension s_doc_shell = { doc_run, doc_help, NULL, NULL };

U0 dd_shell_register(U0) {
    shell_register(&s_doc_shell);
}
