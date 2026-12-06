// ============================================================================
// YesOS Desktop - applications (see launcher.h): the folders of /APPS, the
// start menu made from them and the actions it runs. Everything read from the
// disk is untrusted: names are checked before a path is built from them, the
// first line of APP.DD is read by hand with every copy bounded, and what goes
// into the menu document has no character that is markup.
// ============================================================================

#include "launcher.h"
#include "apps.h"
#include "desktop.h"
#include "files.h"
#include "font.h"
#include "kprintf.h"
#include "memory.h"
#include "redsea_eml.h"
#include "shell.h"
#include "svc.h"
#include "vfs.h"

#define SCAN_MAX      128                 // entries of /APPS looked at
#define LINE_MAX_BYTES 1024               // bytes of APP.DD read for the first line
#define MENU_SRC_MAX  8192
#define MENU_ROW_H    20                  // a button's height: one row of the menu
#define NO_WINDOW     0xFFFFFFFFu

typedef struct {
    char name[LAUNCHER_NAME_MAX];          // the folder
    char label[DD_TITLE_MAX];              // shown in the menu
    U32  sprite;                           // DD_SP_*
} App;

U0 (*launcher_on_scan)(U0);

static App      s_app[LAUNCHER_MAX];
static U32      s_napps;
static VFSEntry s_ent[SCAN_MAX];           // /APPS
static VFSEntry s_sub[VFS_MAX_DIR_ENTRIES]; // one app's folder
static U32      s_sub_n;                    // entries in s_sub
static U8       s_idx[SCAN_MAX];
static char     s_src[MENU_SRC_MAX];

static U32      s_menu_id = NO_WINDOW;
static Bool   (*s_menu_orig_key)(Window* w, U32 key);

// ---- names and the first line -----------------------------------------------------------

static Bool safe_name(const char* n) {
    size_t len = StrLen(n);
    if (len < 1 || len >= LAUNCHER_NAME_MAX || n[0] == '.' || !dd_plain_name(n)) return FALSE;
    for (const char* p = n; *p; p++) {
        char c = *p;
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.'))
            return FALSE;
    }
    return TRUE;
}

// A name for the console: control characters and bytes over 126 as '?'.
static const char* shown(const char* n) {
    static char buf[VFS_MAX_FILENAME];
    U32 k = 0;
    for (; n[k] && k < sizeof(buf) - 1; k++) buf[k] = (n[k] < 32 || n[k] > 126) ? '?' : n[k];
    buf[k] = '\0';
    return buf;
}

// One title character for the menu document: anything that could be markup, or is not printable ASCII, is '?'.
static char label_char(U8 c) {
    return (c < 32 || c > 126 || c == '$' || c == '"') ? '?' : (char)c;
}

// The first line of APP.DD (d, n bytes) must be one APP tag, by the grammar dd_parse uses
// (dd_app_line). The title is made safe for the menu document; a missing sprite is 0.
static Bool parse_app_line(const U8* d, size_t n, char* label, U32* sprite) {
    if (n < 2 || d[0] != '$' || d[1] != '$') return FALSE;
    size_t i = 2;
    while (i + 1 < n && !(d[i] == '$' && d[i + 1] == '$')) {
        if (d[i] == '\n') return FALSE;                     // the tag must end on the first line
        i++;
    }
    if (i + 1 >= n || i - 2 > DD_TAG_MAX) return FALSE;
    char title[DD_TITLE_MAX];
    I32 sp = 0;
    if (!dd_app_line((const char*)d + 2, i - 2, title, sizeof(title), &sp)) return FALSE;
    U32 k = 0;
    for (; title[k]; k++) label[k] = label_char((U8)title[k]);
    label[k] = '\0';
    *sprite = (U32)sp;
    return TRUE;
}

static const char* sprite_name(U32 id) {
    switch (id) {
    case DD_SP_TORUS:    return "torus";
    case DD_SP_TERMINAL: return "terminal";
    case DD_SP_FILES:    return "files";
    case DD_SP_AUDIO:    return "audio";
    case DD_SP_SYSTEM:   return "system";
    case DD_SP_CLOCK:    return "clock";
    case DD_SP_LOGO:     return "logo";
    case DD_SP_COUNTER:  return "counter";
    case DD_SP_INFO:     return "info";
    default:             return "generic";                 // the default for anything else
    }
}

U32 launcher_sprite_id(U32 n) {
    switch (n) {
    case DD_SP_TORUS: case DD_SP_TERMINAL: case DD_SP_FILES: case DD_SP_AUDIO:
    case DD_SP_SYSTEM: case DD_SP_CLOCK: case DD_SP_LOGO: case DD_SP_GENERIC:
    case DD_SP_COUNTER: case DD_SP_INFO: return n;
    default: return DD_SP_GENERIC;
    }
}

U32         launcher_count(U0) { return s_napps; }
const char* launcher_app_name(U32 i) { return i < s_napps ? s_app[i].name : ""; }
U32         launcher_app_sprite(U32 i) { return i < s_napps ? launcher_sprite_id(s_app[i].sprite) : DD_SP_GENERIC; }

// Is /APPS/name an app? TRUE with the path of its APP.DD, its label and sprite; else FALSE with the reason.
static Bool check_app(const char* name, char* path, char* label, U32* sprite, char* why, U32 why_max) {
    if (!safe_name(name)) { ksnprintf(why, why_max, "unsafe name"); return FALSE; }
    ksnprintf(path, VFS_MAX_PATH, LAUNCHER_APPS_DIR "/%s", name);
    U32 got = vfs_list_dir(path, s_sub, VFS_MAX_DIR_ENTRIES);
    s_sub_n = got;
    const VFSEntry* f = NULL;
    for (U32 i = 0; i < got && !f; i++)
        if (s_sub[i].type == VFS_TYPE_FILE && StrICmp(s_sub[i].name, "APP.DD") == 0) f = &s_sub[i];
    if (!f) { ksnprintf(why, why_max, "no APP.DD"); return FALSE; }
    if (f->size > DD_MAX_SOURCE) {
        ksnprintf(why, why_max, "APP.DD is too large (%u bytes, the limit is %u)", (U64)f->size, (U64)DD_MAX_SOURCE);
        return FALSE;
    }
    ksnprintf(path, VFS_MAX_PATH, LAUNCHER_APPS_DIR "/%s/%s", name, f->name);
    size_t size = 0;
    U8* data = files_read(path, &size);
    if (!data) { ksnprintf(why, why_max, "APP.DD cannot be read"); return FALSE; }
    Bool ok = parse_app_line(data, size < LINE_MAX_BYTES ? size : LINE_MAX_BYTES, label, sprite);
    Free(data);
    if (!ok) { ksnprintf(why, why_max, "no valid APP line in APP.DD"); return FALSE; }
    if (!label[0]) StrNCpy(label, name, DD_TITLE_MAX);     // an empty title: the folder's name
    label[DD_TITLE_MAX - 1] = '\0';
    return TRUE;
}

// ---- scan -----------------------------------------------------------------------------------

U32 launcher_scan(U0) {
    s_napps = 0;
    if (!vfs_is_dir(LAUNCHER_APPS_DIR)) return 0;
    U32 got = vfs_list_dir(LAUNCHER_APPS_DIR, s_ent, SCAN_MAX);
    if (got == SCAN_MAX)
        kprintf("[LAUNCHER] %s has %u entries or more: the rest are not looked at\n", LAUNCHER_APPS_DIR, (U64)SCAN_MAX);
    for (U32 i = 0; i < got; i++) {                        // by name, byte order (insertion sort)
        U32 j = i;
        for (; j > 0 && StrCmp(s_ent[s_idx[j - 1]].name, s_ent[i].name) > 0; j--) s_idx[j] = s_idx[j - 1];
        s_idx[j] = (U8)i;
    }
    U32 left_out = 0;
    for (U32 k = 0; k < got; k++) {
        const VFSEntry* e = &s_ent[s_idx[k]];
        char label[DD_TITLE_MAX], why[96], path[VFS_MAX_PATH];
        U32 sprite = 0;
        if (e->type != VFS_TYPE_DIR && e->type != VFS_TYPE_APP_BUNDLE) {
            size_t nl = StrLen(e->name);
            if (nl > 3 && StrICmp(e->name + nl - 3, ".HQ") == 0) continue;   // HolyQ programs live here too (the RamFS has HELLO.HQ)
            kprintf("[LAUNCHER] skipped %s: not a folder\n", shown(e->name));
            continue;
        }
        if (!check_app(e->name, path, label, &sprite, why, sizeof(why))) {
            kprintf("[LAUNCHER] skipped %s: %s\n", shown(e->name), why);
            continue;
        }
        if (s_napps == LAUNCHER_MAX) { left_out++; continue; }
        App* a = &s_app[s_napps++];
        StrNCpy(a->name, e->name, sizeof(a->name));
        a->name[sizeof(a->name) - 1] = '\0';
        StrNCpy(a->label, label, sizeof(a->label));
        a->label[sizeof(a->label) - 1] = '\0';
        a->sprite = sprite;
    }
    if (left_out)
        kprintf("[LAUNCHER] %u app(s) left out: only the first %u by name are listed\n", (U64)left_out, (U64)LAUNCHER_MAX);
    if (launcher_on_scan) launcher_on_scan();
    return s_napps;
}

// ---- run ------------------------------------------------------------------------------------

static Window* run_app(const char* name, char* why, U32 why_max) {
    char label[DD_TITLE_MAX], path[VFS_MAX_PATH];
    U32 sprite = 0;
    why[0] = '\0';
    if (!desktop_state()->on) ksnprintf(why, why_max, "the desktop is off");
    else if (!safe_name(name)) ksnprintf(why, why_max, "not a valid app name");
    else if (desktop_state()->count >= WIN_MAX) ksnprintf(why, why_max, "no room: all %u windows are in use", (U64)WIN_MAX);
    else if (check_app(name, path, label, &sprite, why, why_max)) {
        // MAIN.HQ next to APP.DD is the app's logic: it needs a cell. Start it first, so a busy cell
        // is said before anything opens; a plain document app needs none.
        I32 cell = -1;
        const VFSEntry* main_hq = NULL;
        for (U32 i = 0; i < s_sub_n && !main_hq; i++)   // check_app listed the folder in s_sub
            if (s_sub[i].type == VFS_TYPE_FILE && StrICmp(s_sub[i].name, "MAIN.HQ") == 0) main_hq = &s_sub[i];
        if (main_hq) {
            char main_path[VFS_MAX_PATH];
            ksnprintf(main_path, sizeof(main_path), LAUNCHER_APPS_DIR "/%s/%s", name, main_hq->name);
            cell = apps_cell_start(main_path, name, why, why_max);
            if (cell < 0) {
                kprintf("[LAUNCHER] cannot run %s: %s\n", shown(name), why);
                return NULL;
            }
        }
        Window* w = dd_open(path, why, why_max);           // its folder is the base of its open: links
        if (w) {
            desktop_set_tag(w, name);                      // its dock icon
            if (cell >= 0) apps_bind_doc(cell, w, name);
            return w;
        }
        apps_cell_abandon(cell);                           // the document did not open: no half-started app
    }
    kprintf("[LAUNCHER] cannot run %s: %s\n", shown(name), why);
    return NULL;
}

Bool launcher_run(const char* name, char* why, U32 why_max) {
    char local[96];
    if (!why || !why_max) { why = local; why_max = sizeof(local); }
    return run_app(name, why, why_max) != NULL;
}

// ---- the menu -------------------------------------------------------------------------------

static Bool menu_key(Window* w, U32 key);

// The menu's window, or NULL if it is not open (it may have been closed by its box).
static Window* menu_window(U0) {
    Window* w = desktop_window(s_menu_id);
    return w && w->on_key == menu_key ? w : NULL;
}

static U0 close_menu(U0) {
    Window* w = menu_window();
    if (w) desktop_close(w->id);
    s_menu_id = NO_WINDOW;
}

static Bool menu_key(Window* w, U32 key) {
    if (key == WKEY_ESCAPE) { close_menu(); return TRUE; }
    return s_menu_orig_key ? s_menu_orig_key(w, key) : TRUE;
}

typedef struct { U32 len; } Out;

static U0 put(Out* o, const char* s) {
    for (; *s; s++) {
        if (o->len + 1 >= MENU_SRC_MAX) return;
        s_src[o->len++] = *s;
    }
    s_src[o->len] = '\0';
}

// One row: the sprite and a button. label and action hold no '$' and no '"'.
static U0 put_row(Out* o, const char* sprite, const char* label, const char* action) {
    char line[256];
    ksnprintf(line, sizeof(line), "$$SP,\"%s\",16,16$$$$BT,\"%s\",\"%s\"$$\n", sprite, label, action);
    put(o, line);
}

typedef struct { const char* label; const char* sprite; const char* action; } Builtin;
static const Builtin s_builtin[] = {
    { "Console", "terminal", "sys.console" },
    { "Files",   "files",    "sys.files" },
};
#define N_BUILTIN (sizeof(s_builtin) / sizeof(s_builtin[0]))

// The menu document from the last scan; returns the number of rows and the widest label in *wide.
static U32 build_menu(U32* wide) {
    Out o = { 0 };
    char action[DD_ACTION_MAX];
    s_src[0] = '\0';
    put(&o, "$$APP,\"Applications\",1$$");
    U32 w = 0;
    for (U32 i = 0; i < N_BUILTIN; i++) {
        put_row(&o, s_builtin[i].sprite, s_builtin[i].label, s_builtin[i].action);
        if (StrLen(s_builtin[i].label) > w) w = (U32)StrLen(s_builtin[i].label);
    }
    for (U32 i = 0; i < s_napps; i++) {
        ksnprintf(action, sizeof(action), "app:%s", s_app[i].name);
        put_row(&o, sprite_name(s_app[i].sprite), s_app[i].label, action);
        if (StrLen(s_app[i].label) > w) w = (U32)StrLen(s_app[i].label);
    }
    *wide = w;
    return (U32)N_BUILTIN + s_napps;
}

U0 launcher_menu(U0) {
    close_menu();
    launcher_scan();
    if (!desktop_state()->on) { kprintf("[LAUNCHER] menu not opened: the desktop is off\n"); return; }
    if (desktop_state()->count >= WIN_MAX) {
        kprintf("[LAUNCHER] menu not opened: all %u windows are in use\n", (U64)WIN_MAX);
        return;
    }
    U32 wide = 0, rows = build_menu(&wide);
    Window* w = dd_open_source(s_src, StrLen(s_src), NULL, "Applications");
    if (!w) { kprintf("[LAUNCHER] menu not opened: out of memory\n"); return; }
    s_menu_id = w->id;
    desktop_set_tag(w, ":menu");                            // no dock icon
    s_menu_orig_key = w->on_key;
    w->on_key = menu_key;
    // Room for every row (the sprite's three cells, the button's label and two more, a spare) and the
    // status line; desktop_resize keeps it on the screen, and the document scrolls if it is longer.
    desktop_resize(w->id, 3 + wide + 2 + 1, (rows * MENU_ROW_H + FONT_HEIGHT - 1) / FONT_HEIGHT + 1);
    desktop_move(w->id, 0, 0);                              // clamped: just below the top bar, at the left
}

// The YesOS button: opens the menu; closes it only if it is the focused window (so in front and shown);
// a menu minimised, covered or not focused is brought to the front instead.
static U0 on_start(U0) {
    Window* m = menu_window();
    if (!m) launcher_menu();
    else if (desktop_state()->focus == m->id && !m->minimized) close_menu();
    else desktop_front(m->id);
}

// ---- seed -----------------------------------------------------------------------------------

// Is there an APPS folder (or a file in it) on the RedSea volume? Not vfs_is_dir: the core's RAM file
// system keeps a volatile APPS/HELLO.HQ, so /APPS always exists to the VFS.
static Bool apps_on_disk(U0) {
    if (!redsea_eml_is_mounted()) return FALSE;
    const RedSeaVolume* v = redsea_eml_get_volume();
    if (!v) return FALSE;
    for (U32 i = 0; i < v->entry_count; i++) {
        const RedSeaFileEntry* fe = &v->entries[i];
        if (!(fe->flags & REDSEA_FLAG_USED)) continue;
        if (StrICmp(fe->name, "APPS") == 0 || StrNICmp(fe->name, "APPS/", 5) == 0) return TRUE;
    }
    return FALSE;
}

U0 launcher_seed(U0) {
    if (apps_on_disk()) return;
    U32 wrote = 0;
    for (U32 i = 0; i < launcher_default_count; i++) {
        char path[VFS_MAX_PATH];
        const LauncherDefault* d = &launcher_defaults[i];
        ksnprintf(path, sizeof(path), LAUNCHER_APPS_DIR "/%s/%s", d->folder, d->file);
        if (!vfs_write_file(path, d->text, StrLen(d->text))) {
            kprintf("[LAUNCHER] cannot write %s (no disk?)\n", path);
            return;
        }
        wrote++;
    }
    if (wrote) kprintf("[LAUNCHER] wrote %u default file(s) to %s\n", (U64)wrote, LAUNCHER_APPS_DIR);
}

// ---- actions (service table) ------------------------------------------------------------------

#define MENU_WHY_COLS 64                                     // wide enough for a reason in the status line

static U0 act_app(const char* arg) {
    char why[96];
    Bool from_menu = menu_window() != NULL;
    close_menu();                                            // the menu goes first, its window is free again
    if (launcher_run(arg, why, sizeof(why)) || !from_menu) return;   // says why on the console if it cannot
    launcher_menu();                                         // a choice in the menu opened nothing: it comes back with the reason
    Window* w = menu_window();
    if (!w) return;
    if (w->cols < MENU_WHY_COLS) {
        desktop_resize(w->id, MENU_WHY_COLS, w->rows);
        desktop_move(w->id, 0, 0);
    }
    dd_set_status(w, why);
}

static U0 act_console(const char* arg) {
    (U0)arg;
    close_menu();
    desktop_front(0);
}

static U0 act_files(const char* arg) {
    (U0)arg;
    close_menu();
    if (!files_open("/")) kprintf("[LAUNCHER] cannot open the file browser: no room for a window\n");
}

static const SvcItem s_items[] = {
    { "app:", NULL, NULL, act_app },                         // app:NAME
    { "sys.console", NULL, NULL, act_console },
    { "sys.files", NULL, NULL, act_files },
};

// ---- console: `apps` -------------------------------------------------------------------------

static Bool apps_cmd(const char* cmd) {
    if (StrCmp(cmd, "apps") != 0 && !shell_is_prefix("apps ", cmd)) return FALSE;
    const char* p = cmd[4] ? cmd + 5 : "";
    while (*p == ' ') p++;
    if (!*p) {
        U32 n = launcher_scan();
        for (U32 i = 0; i < n; i++) kprintf("  %s  \"%s\"\n", s_app[i].name, s_app[i].label);
        kprintf("%u app(s) in %s (at most %u)\n", (U64)n, LAUNCHER_APPS_DIR, (U64)LAUNCHER_MAX);
    } else if (StrCmp(p, "menu") == 0) {
        launcher_menu();
    } else if (shell_is_prefix("run ", p)) {
        p += 4;
        while (*p == ' ') p++;
        char why[96];
        Window* w = *p ? run_app(p, why, sizeof(why)) : NULL;
        if (w) kprintf("[LAUNCHER] %s in window %u\n", shown(p), (U64)w->id);
        else if (!*p) kprintf("usage: apps run <name>\n");
    } else {
        kprintf("usage: apps | apps run <name> | apps menu\n");
    }
    return TRUE;
}

static U0 apps_help(U0) {
    kprintf("  Applications (folders in /APPS with an APP.DD; the YesOS button opens the menu)\n");
    kprintf("    apps   apps run <name>   apps menu\n");
}

static const ShellExtension s_apps_shell = { apps_cmd, apps_help, NULL, NULL };

U0 launcher_init(U0) {
    svc_register(s_items, sizeof(s_items) / sizeof(s_items[0]));
    shell_register(&s_apps_shell);
    desktop_on_start = on_start;
}
