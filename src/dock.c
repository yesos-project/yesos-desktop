// ============================================================================
// YesOS Desktop - the dock (see shellbar.h): a panel whose document is made
// here from the launcher's last scan and the windows open (an icon is a
// sprite with an action), the dots and the separator drawn over it, and the
// actions its icons run.
// ============================================================================

#include "shellbar.h"
#include "doldoc.h"
#include "display.h"
#include "files.h"
#include "kprintf.h"
#include "launcher.h"
#include "memory.h"
#include "shell.h"
#include "svc.h"
#include "frame.h"

#define DOCK_SRC_MAX   (DOCK_MAX * 96)
#define DOCK_STEP      (DOCK_ICON + 8)  // an icon and the layout's gap after a sprite
#define DOCK_SEP_W     8                // the one-space text before the first generic icon

typedef struct {
    char tag[WIN_TAG_MAX];              // the windows it stands for; "" for a generic icon
    U32  win;                           // a generic icon: its window's id
    U32  sprite;                        // DD_SP_*
    Bool run;
} DockEntry;

static Window*   s_panel;
static DockEntry s_ent[DOCK_MAX];
static U32       s_n;
static I32       s_sep = -1;
static char      s_src[DOCK_SRC_MAX];

typedef struct { const char* tag; U32 sprite; } Builtin;
static const Builtin s_builtin[] = { { ":console", DD_SP_TERMINAL }, { ":files", DD_SP_FILES } };
#define N_BUILTIN (sizeof(s_builtin) / sizeof(s_builtin[0]))

// The newest window with this tag: the focused one if it has it, else the one opened last.
static Window* window_of(const char* tag) {
    Window* list[WIN_MAX];
    U32 n = desktop_windows(list);
    Window* f = desktop_window(desktop_state()->focus);
    if (f && StrCmp(f->tag, tag) == 0) return f;
    for (U32 i = n; i-- > 0;) if (StrCmp(list[i]->tag, tag) == 0) return list[i];
    return NULL;
}

static I32 width_of(U32 n, Bool sep) { return 2 * DOCK_PADX + (I32)n * DOCK_STEP - 8 + (sep ? DOCK_SEP_W : 0); }

static Bool add(const char* tag, U32 win, U32 sprite, I32 room, Bool sep) {
    if (s_n >= DOCK_MAX || width_of(s_n + 1, sep) > room) return FALSE;
    DockEntry* e = &s_ent[s_n++];
    StrNCpy(e->tag, tag, WIN_TAG_MAX);
    e->tag[WIN_TAG_MAX - 1] = '\0';
    e->win = win;
    e->sprite = sprite;
    e->run = tag[0] ? window_of(tag) != NULL : TRUE;
    return TRUE;
}

// Has this tag an entry of its own (a built-in or an app of the last scan), shown or not?
static Bool has_entry(const char* tag) {
    for (U32 i = 0; i < N_BUILTIN; i++) if (StrCmp(s_builtin[i].tag, tag) == 0) return TRUE;
    for (U32 i = 0; i < launcher_count(); i++) if (StrCmp(launcher_app_name(i), tag) == 0) return TRUE;
    return FALSE;
}

static Bool generic(const Window* w) { return StrCmp(w->tag, ":menu") != 0 && !has_entry(w->tag); }

static const char* sprite_name(U32 id) {
    switch (id) {
    case DD_SP_TORUS: return "torus";
    case DD_SP_TERMINAL: return "terminal";
    case DD_SP_FILES: return "files";
    case DD_SP_AUDIO: return "audio";
    case DD_SP_SYSTEM: return "system";
    case DD_SP_CLOCK: return "clock";
    case DD_SP_LOGO: return "logo";
    case DD_SP_COUNTER: return "counter";
    case DD_SP_INFO: return "info";
    default: return "generic";
    }
}

// The tag and sprite of launcher entry i: the built-ins, then the apps.
static const char* entry_tag(U32 i) { return i < N_BUILTIN ? s_builtin[i].tag : launcher_app_name(i - N_BUILTIN); }
static U32 entry_sprite(U32 i) { return i < N_BUILTIN ? s_builtin[i].sprite : launcher_app_sprite(i - N_BUILTIN); }

// The entries, in order, as many as fit in room pixels. An entry that stands for an open window (a
// running built-in or app, a generic icon) is never left out to make room: the entries that are not
// running go first, from the end. Only if the windows' own icons do not fit is the last of them cut.
static U0 collect(I32 room) {
    s_n = 0;
    s_sep = -1;
    U32 nent = (U32)N_BUILTIN + launcher_count(), nrun = 0, ngen = 0;
    for (U32 i = 0; i < nent; i++) if (window_of(entry_tag(i))) nrun++;
    Window* list[WIN_MAX];
    U32 n = desktop_windows(list);
    for (U32 i = 0; i < n; i++) if (generic(list[i])) ngen++;
    U32 fit = 0;                                            // icons that fit, the separator counted if any
    while (fit < DOCK_MAX && width_of(fit + 1, ngen > 0) <= room) fit++;
    U32 idle = fit > nrun + ngen ? fit - nrun - ngen : 0;  // room for entries that are not running
    for (U32 i = 0; i < nent; i++) {
        Bool run = window_of(entry_tag(i)) != NULL;
        if (!run) { if (!idle) continue; idle--; }
        add(entry_tag(i), 0, entry_sprite(i), room, FALSE);
    }
    for (U32 i = 0; i < n; i++) {
        if (!generic(list[i])) continue;
        I32 at = (I32)s_n;
        if (s_sep < 0) s_sep = at;
        if (!add("", list[i]->id, DD_SP_GENERIC, room, TRUE)) { if (s_sep == at) s_sep = -1; break; }
    }
}

static U0 build_src(U0) {
    U32 len = 0;
    s_src[0] = '\0';
    for (U32 i = 0; i < s_n; i++) {
        char one[96];
        if ((I32)i == s_sep) {
            s_src[len++] = ' ';                             // room for the separator
            s_src[len] = '\0';
        }
        if (s_ent[i].tag[0])
            ksnprintf(one, sizeof(one), "$$SP,\"%s\",%u,%u,\"dock.open %s\"$$", sprite_name(s_ent[i].sprite),
                      (U64)DOCK_ICON, (U64)DOCK_ICON, s_ent[i].tag);
        else
            ksnprintf(one, sizeof(one), "$$SP,\"generic\",%u,%u,\"dock.win %u\"$$", (U64)DOCK_ICON, (U64)DOCK_ICON,
                      (U64)s_ent[i].win);
        for (const char* c = one; *c && len + 1 < DOCK_SRC_MAX; c++) s_src[len++] = *c;
        s_src[len] = '\0';
    }
}

// The dots under the running icons and the separator before the first generic one.
static U0 overlay(Window* w) {
    Dd* d = dd_panel_doc(w);
    U32 k = 0;
    for (U32 i = 0; d && i < d->count && k < s_n; i++) {
        const DdEntry* e = &d->e[i];
        if (e->kind != DD_SPRITE) continue;
        I32 x = DOCK_PADX + e->x, y = DOCK_PADY + e->y;
        if (s_ent[k].run) surf_circle(&w->content, x + DOCK_ICON / 2, y + DOCK_ICON - 1 + DOCK_DOT_DY, DOCK_DOT_R, THEME_ACCENT);
        if ((I32)k == s_sep) surf_fill(&w->content, x - 8, DOCK_PADY + (DOCK_ICON - DOCK_SEP_H) / 2, 1, DOCK_SEP_H, THEME_BORDER);
        k++;
    }
    topbar_probe.ndock = s_n;
    topbar_probe.sep = s_sep;
    for (U32 i = 0; i < s_n; i++) {
        topbar_probe.sprite[i] = (U8)s_ent[i].sprite;
        topbar_probe.run[i] = s_ent[i].run ? 1 : 0;
    }
    topbar_probe.seq++;
}

// The backdrop plate, drawn once into the ground when the dock is placed (so every repaint copies it): a
// vertical gradient from DOCK_PLATE_TOP to DOCK_PLATE_BOTTOM blended at DOCK_PLATE_ALPHA, a one-pixel
// DOCK_PLATE_EDGE outline that follows the rounded corners (quarter rings of radius FRAME_RADIUS - 1) and a
// highlight along its second row, as the title bars have.
static U0 plate(Surface* g) {
    I32 w = g->w, h = g->h, r = FRAME_RADIUS;
    if (w < 2 * r || h < 2 * r) return;
    for (I32 i = 0; i < h; i++) {
        U32 c = 0;
        for (I32 sh = 0; sh < 24; sh += 8) {
            I32 t = (I32)((DOCK_PLATE_TOP >> sh) & 255), b = (I32)((DOCK_PLATE_BOTTOM >> sh) & 255);
            c |= (U32)(t + (b - t) * i / (h - 1)) << sh;
        }
        surf_tint(g, 0, i, w, 1, c, DOCK_PLATE_ALPHA);
    }
    surf_fill(g, r, 0, w - 2 * r, 1, DOCK_PLATE_EDGE);
    surf_fill(g, r, h - 1, w - 2 * r, 1, DOCK_PLATE_EDGE);
    surf_fill(g, 0, r, 1, h - 2 * r, DOCK_PLATE_EDGE);
    surf_fill(g, w - 1, r, 1, h - 2 * r, DOCK_PLATE_EDGE);
    Surface c0 = surf_view(g, 0, 0, r, r), c1 = surf_view(g, w - r, 0, r, r);
    Surface c2 = surf_view(g, 0, h - r, r, r), c3 = surf_view(g, w - r, h - r, r, r);
    surf_ring(&c0, r - 1, r - 1, r - 1, DOCK_PLATE_EDGE, 255);
    surf_ring(&c1, 0, r - 1, r - 1, DOCK_PLATE_EDGE, 255);
    surf_ring(&c2, r - 1, 0, r - 1, DOCK_PLATE_EDGE, 255);
    surf_ring(&c3, 0, 0, r - 1, DOCK_PLATE_EDGE, 255);
    surf_tint(g, r, 1, w - 2 * r, 1, DOCK_PLATE_HILITE, DOCK_PLATE_HILITE_A);
}

U0 dock_rebuild(U0) {
    DisplayState* d = display_state();
    if (!s_panel || !d->ready || !desktop_state()->on) return;
    I32 room = (I32)d->width - 2 * DOCK_MARGIN;
    collect(room);
    build_src();
    if (!dd_panel_set(s_panel, s_src, StrLen(s_src), DOCK_PADX, DOCK_PADY, overlay, NULL)) {
        kprintf("dock: no memory for the dock\n");
        return;
    }
    I32 cw, ch;
    dd_panel_measure(s_panel, (I32)d->width, &cw, &ch);
    U32 w = (U32)(cw + 2 * DOCK_PADX);
    // desktop_panel_place composes the old place and the new one (with the ground only), dd_panel_draw the icons.
    if (!desktop_panel_place(s_panel, ((I32)d->width - (I32)w) / 2, (I32)d->height - DOCK_STRIP, w, DOCK_H)) return;
    plate(&s_panel->ground);
    dd_panel_draw(s_panel);
}

// ---- actions ----------------------------------------------------------------------------

// dock.open TAG: the newest window of that entry to the front (restored if minimised), or the entry opened.
static U0 act_open(const char* tag) {
    if (tag[0] == '@') {                                    // @N: the first app whose sprite is N
        U32 sp = (U32)shell_parse_uint(tag + 1);
        for (U32 i = 0; i < launcher_count(); i++)
            if (launcher_app_sprite(i) == sp) { act_open(launcher_app_name(i)); return; }
        kprintf("[DOCK] no app has sprite %u\n", (U64)sp);
        return;
    }
    Window* w = window_of(tag);
    if (w) {
        desktop_front(w->id);                               // restores it too if minimised
        return;
    }
    if (StrCmp(tag, ":files") == 0) {
        if (!files_open("/")) kprintf("[DOCK] cannot open the file browser: no room for a window\n");
    } else if (tag[0] && tag[0] != ':') {
        char why[96];
        launcher_run(tag, why, sizeof(why));                // says why on the console if it cannot
    }
}

static U0 act_win(const char* arg) {
    U32 id = (U32)shell_parse_uint(arg);
    Window* w = desktop_window(id);
    if (!w) return;
    desktop_front(id);                                      // restores it too if minimised
}

static const SvcItem s_items[] = {
    { "dock.open", NULL, NULL, act_open },
    { "dock.win",  NULL, NULL, act_win },
};

U0 dock_init(U0) {
    svc_register(s_items, sizeof(s_items) / sizeof(s_items[0]));
    s_panel = desktop_new_panel(TRUE, THEME_CARD, DOCK_ALPHA, TRUE);
    if (!s_panel) { kprintf("dock: no panel slot\n"); return; }
    dock_rebuild();
}
