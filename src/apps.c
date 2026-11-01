// ============================================================================
// YesOS Desktop - apps in windows: a HolyQ program runs in a PMP cell (an
// isolated hart, kernel/cell.c in the core) and its 320x240 canvas is shown
// in a window of its own. The app never touches the screen: at each
// gfx_present the core hands its canvas to frame_hook, which copies it into
// the window's contents. Keys and presses in the focused app window are
// queued for the app, which reads them with input(). Closing the window
// stops the app; when the app ends on its own the window stays, with its
// last frame, until it is closed.
// ============================================================================

#include "apps.h"
#include "cell.h"
#include "desktop.h"
#include "doldoc.h"
#include "files.h"
#include "kprintf.h"
#include "memory.h"
#include "shell.h"
#include "yesmath.h"

typedef struct {
    U32  cell;
    Bool running;
    char name[24];
} AppWin;

static U32 s_win_of_cell[CELL_MAX];         // window id showing each cell's app, 0 if none

// A cell that is the logic of a document (no canvas window). The binding is to one job: gen is
// cell_app_generation when it was made, and nothing is done for it once the cell runs another job.
typedef struct {
    Bool used;
    U32  win;                               // the document window
    U32  gen;
    char name[24];
} DocBind;
static DocBind s_doc[CELL_MAX];

// The document window bound to this cell's current job, or NULL.
static Window* doc_of_cell(U32 cell) {
    if (cell >= CELL_MAX || !s_doc[cell].used) return NULL;
    if (s_doc[cell].gen != cell_app_generation(cell)) return NULL;     // the cell has moved on to another app
    Window* w = desktop_window(s_doc[cell].win);
    return dd_is_doc(w) ? w : NULL;
}

// doc_set from a cell: store only (no repaint: dd_poll does that, 10 times a second at most).
static U0 doc_hook(U32 cell, const char* name, const char* value) {
    Window* w = doc_of_cell(cell);
    if (w) dd_cell_set(w, cell, s_doc[cell].gen, name, value);
}

static Window* window_of_cell(U32 cell) {
    if (cell >= CELL_MAX || !s_win_of_cell[cell]) return NULL;
    return desktop_window(s_win_of_cell[cell]);
}

static U0 frame_hook(U32 cell, const U32* canvas, U32 frame) {
    (U0)frame;
    Window* w = window_of_cell(cell);
    if (!w) return;
    ym_memcpy(w->content.px, canvas, (U64)CELL_CANVAS_W * CELL_CANVAS_H * 4);   // pitch == width
    desktop_show(w);
}

static U0 end_hook(U32 cell, const CellResult* r) {
    const char* how = r->code == CELL_RESULT_OK ? "finished" : r->code == CELL_RESULT_FAULT ? "fault"
                    : r->code == CELL_RESULT_TIMEOUT ? "watchdog" : "stopped";
    Window* doc = doc_of_cell(cell);
    if (doc) {                                  // a document's logic: the window stays, its values freeze
        kprintf("[APP] %s (logic of window %u) %s: its values are frozen\n", s_doc[cell].name, (U64)doc->id, how);
        dd_cell_ended(doc, how);
    }
    Window* w = window_of_cell(cell);
    s_win_of_cell[cell] = 0;
    if (!w) return;                             // closed by the user: already gone, or no canvas window
    AppWin* a = (AppWin*)w->data;
    a->running = FALSE;
    char title[WIN_TITLE_MAX];
    ksnprintf(title, sizeof(title), "%s (%s)", a->name, how);
    desktop_set_title(w, title);
}

static Bool app_key(Window* w, U32 key) {
    AppWin* a = (AppWin*)w->data;
    if (!a->running) return FALSE;
    U32 ev = 0;
    switch (key) {
        case WKEY_ENTER:     ev = 10; break;
        case WKEY_BACKSPACE: ev = 8; break;
        case WKEY_ESCAPE:    ev = 27; break;
        case WKEY_UP:        ev = CELL_IN_UP; break;
        case WKEY_DOWN:      ev = CELL_IN_DOWN; break;
        case WKEY_LEFT:      ev = CELL_IN_LEFT; break;
        case WKEY_RIGHT:     ev = CELL_IN_RIGHT; break;
        default:             ev = key < 0x110000 ? key : 0; break;
    }
    if (!ev) return FALSE;
    cell_app_input(a->cell, ev);                // a full queue drops the event
    return TRUE;
}

static U0 app_click(Window* w, I32 x, I32 y, Bool double_click) {
    (U0)double_click;
    AppWin* a = (AppWin*)w->data;
    if (a->running && x >= 0 && y >= 0 && x < CELL_CANVAS_W && y < CELL_CANVAS_H)
        cell_app_input(a->cell, CELL_IN_PRESS | ((U32)x << 16) | (U32)y);
}

static U0 app_close(Window* w) {
    AppWin* a = (AppWin*)w->data;
    if (a->running) cell_app_stop(a->cell);
    if (a->cell < CELL_MAX && s_win_of_cell[a->cell] == w->id) s_win_of_cell[a->cell] = 0;
    Free(a);
    w->data = NULL;
}

Window* apps_run(const char* path, char* why, U32 why_max) {
    size_t size = 0;
    U8* data = files_read(path, &size);
    if (!data) {
        StrNCpy(why, "no such file", why_max);
        return NULL;
    }
    char* src = (char*)Malloc(size + 1);
    AppWin* a = (AppWin*)Malloc(sizeof(AppWin));
    if (!src || !a) {
        if (src) Free(src);
        if (a) Free(a);
        Free(data);
        StrNCpy(why, "out of memory", why_max);
        return NULL;
    }
    MemCpy(src, data, size);
    src[size] = '\0';
    Free(data);
    const char* base = path;
    for (const char* p = path; *p; p++) if (*p == '/') base = p + 1;
    MemSet(a, 0, sizeof(*a));
    StrNCpy(a->name, base, sizeof(a->name) - 1);

    CellResult r;
    I32 cell = cell_app_start(src, a->name, APPS_TIMEOUT_MS, &r);
    Free(src);
    if (cell < 0) {
        StrNCpy(why, r.reason[0] ? r.reason : "no cell available", why_max);
        Free(a);
        return NULL;
    }
    char title[WIN_TITLE_MAX];
    ksnprintf(title, sizeof(title), "%s - cell %u", a->name, (U32)(CELL_FIRST_HART + cell));
    Window* w = desktop_new_window(CELL_CANVAS_W / 8, CELL_CANVAS_H / 16, title);
    if (!w) {
        cell_app_stop((U32)cell);
        StrNCpy(why, "no room for another window", why_max);
        Free(a);
        return NULL;
    }
    a->cell = (U32)cell;
    a->running = TRUE;
    w->resizable = FALSE;                       // the canvas is fixed: 320 x 240
    ym_fill32(w->content.px, 0x000000, (U64)CELL_CANVAS_W * CELL_CANVAS_H);
    w->data = a;
    w->on_key = app_key;
    w->on_click = app_click;
    w->on_close = app_close;
    s_win_of_cell[cell] = w->id;
    desktop_show(w);
    return w;
}

I32 apps_cell_start(const char* path, const char* name, char* why, U32 why_max) {
    size_t size = 0;
    U8* data = files_read(path, &size);
    if (!data) {
        StrNCpy(why, "MAIN.HQ cannot be read", why_max);
        return -1;
    }
    if (size > APPS_MAIN_MAX) {
        Free(data);
        ksnprintf(why, why_max, "MAIN.HQ is too large (%u bytes, the limit is %u)", (U64)size, (U64)APPS_MAIN_MAX);
        return -1;
    }
    char* src = (char*)Malloc(size + 1);
    if (!src) {
        Free(data);
        StrNCpy(why, "out of memory", why_max);
        return -1;
    }
    MemCpy(src, data, size);
    src[size] = '\0';
    Free(data);
    CellResult r;
    I32 cell = cell_app_start(src, name, APPS_TIMEOUT_MS, &r);
    Free(src);
    if (cell < 0) {
        if (r.code == CELL_RESULT_REJECTED) ksnprintf(why, why_max, "MAIN.HQ did not compile: %s", r.reason[0] ? r.reason : "rejected");
        else ksnprintf(why, why_max, "this app needs a cell and cannot get one: %s", r.reason[0] ? r.reason : "no cell available");
    }
    return cell;
}

U0 apps_bind_doc(I32 cell, Window* doc, const char* name) {
    if (cell < 0 || (U32)cell >= CELL_MAX) return;
    DocBind* b = &s_doc[cell];
    b->used = TRUE;
    b->win = doc->id;
    b->gen = cell_app_generation((U32)cell);
    StrNCpy(b->name, name, sizeof(b->name) - 1);
    b->name[sizeof(b->name) - 1] = '\0';
    dd_cell_attach(doc, (U32)cell, b->gen);
}

U0 apps_cell_abandon(I32 cell) {
    if (cell >= 0) cell_app_stop((U32)cell);
}

I32 apps_doc_action(I32 cell, U32 gen, U32 n) {
    if (cell >= 0 && (U32)cell < CELL_MAX && gen == cell_app_generation((U32)cell) && cell_app_running((U32)cell)) {
        if (cell_app_input((U32)cell, CELL_IN_ACTION | n)) return APPS_ACTION_SENT;
        kprintf("[APP] button %u: the app's queue of events is full; the press is dropped\n", (U64)n);
        return APPS_ACTION_FULL;
    }
    kprintf("[APP] button %u: no app is running for this document\n", (U64)n);
    return APPS_ACTION_NOT_RUNNING;
}

U0 apps_doc_closed(U32 win, U32 cell, U32 gen) {
    if (cell >= CELL_MAX) return;
    if (gen == cell_app_generation(cell)) cell_app_stop(cell);   // only its own job, never a later app's
    if (s_doc[cell].used && s_doc[cell].win == win) s_doc[cell].used = FALSE;
}

static Bool apps_run_cmd(const char* cmd) {
    if (StrCmp(cmd, "app") == 0 || StrCmp(cmd, "app list") == 0) {
        U32 n = 0;
        for (U32 k = 0; k < CELL_MAX; k++) {
            Window* d = cell_app_running(k) ? doc_of_cell(k) : NULL;
            if (d) {
                kprintf("  cell %u: %s, the logic of window %u\n", (U32)(CELL_FIRST_HART + k), s_doc[k].name, d->id);
                n++;
                continue;
            }
            Window* w = window_of_cell(k);
            if (!w) continue;
            AppWin* a = (AppWin*)w->data;
            kprintf("  cell %u: %s in window %u\n", (U32)(CELL_FIRST_HART + k), a->name, w->id);
            n++;
        }
        if (!n) kprintf("No app is running. %u cell(s) available.\n", cell_available_count());
    } else if (shell_is_prefix("app run ", cmd)) {
        const char* p = cmd + 8;
        while (*p == ' ') p++;
        char why[96];
        Window* w = *p ? apps_run(p, why, sizeof(why)) : NULL;
        if (w) kprintf("[APP] %s running in window %u\n", ((AppWin*)w->data)->name, w->id);
        else kprintf("app: %s\n", *p ? why : "usage: app run <file.HQ>");
    } else if (shell_is_prefix("app", cmd) && (cmd[3] == ' ' || cmd[3] == '\0')) {
        kprintf("usage: app [list] | app run <file.HQ>\n");
    } else {
        return FALSE;
    }
    return TRUE;
}

static U0 apps_help(U0) {
    kprintf("  Apps (HolyQ programs in isolated PMP cells, each in its own window)\n");
    kprintf("    app [list]   app run <file.HQ>   (or Enter on a .HQ file in the file browser)\n");
}

static const ShellExtension s_apps_shell = { apps_run_cmd, apps_help, NULL, NULL };

U0 apps_init(U0) {
    cell_set_app_hooks(frame_hook, end_hook);
    cell_set_doc_hook(doc_hook);                // doc_set from a cell: stored per document, see doc_hook
    shell_register(&s_apps_shell);
}
