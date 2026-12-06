// ============================================================================
// YesOS Desktop - DolDoc parser (see doldoc.h). .DD text with $$TAG$$ markup
// to a bounded list of entries. The source is untrusted and may hold any
// bytes: every read is checked against the length, every copy against its
// buffer, and a bad tag becomes a visible DD_ERROR entry. No layout and no
// drawing here, and nothing but Malloc, Free, MemCpy and StrCmp from the core
// (the host test supplies them).
// ============================================================================

#include "doldoc.h"
#include "studio.h"
#include "memory.h"
#include "theme.h"

// Colours: the lab's names on the one palette (theme.h). Every one is read on THEME_CARD,
// the paper of a window, with a contrast of at least 4.5. The palette has ten colours, so
// some names share one: BLUE and CYAN the accent, RED and MAGENTA the ruby, YELLOW and GOLD
// the amber.
#define DD_C_DEFAULT  THEME_TEXT
#define DD_C_LINK     THEME_ACCENT
#define DD_C_BTN_FG   THEME_TEXT   // a button: text on the raised ground
#define DD_C_BTN_BG   THEME_RAISED
#define DD_C_RED      THEME_RUBY
#define DD_C_GREEN    THEME_EMERALD
#define DD_C_BLUE     THEME_ACCENT
#define DD_C_YELLOW   THEME_AMBER
#define DD_C_CYAN     THEME_ACCENT
#define DD_C_MAGENTA  THEME_RUBY
#define DD_C_WHITE    THEME_TEXT
#define DD_C_GOLD     THEME_AMBER
#define DD_C_EMERALD  THEME_EMERALD

#define DD_SP_DEFAULT   24         // sprite size when the tag gives none
#define DD_SP_MAX       4096       // largest sprite side, BAR width
#define DD_ROWS_MAX     1024       // largest LIST row count
#define DD_NAME_MAX     16         // longest tag name we know, with its NUL
#define DD_SHOWN        20         // tag characters echoed in an error entry
#define DD_FIRST_CAP    16

typedef struct {
    Dd*        d;
    const char* s;                 // the source
    size_t     n, i;
    U32        cap;                // entries allocated
    Bool       oom, full;          // out of memory; the entry limit was reached
    U32        fg;                 // current text colour
    char       tb[DD_TEXT_MAX + 1];// text being collected
    U32        tl;
    U32        nlive;              // VAL, BAR and LIST entries so far
    U32        nviz;               // SPECTRUM and SCOPE entries so far
} Parser;

typedef struct { const char* p; const char* e; } Cur;   // cursor inside one tag

static U0 entry_init(DdEntry* e, DdKind kind, U32 fg, U32 bg) {
    e->kind = kind;
    e->text[0] = 0;
    e->action[0] = 0;
    e->fg = fg;
    e->bg = bg;
    e->num = 0;
    e->checked = FALSE;
    e->collapsed = FALSE;
    e->numeric = FALSE;
    e->x = e->y = e->w = e->h = 0;
    e->seg0 = e->segn = 0;
    e->live = 0;
    e->aw = e->ah = 0;
    e->xy = FALSE;
}

// Only printable ASCII reaches the document; a tab is a space, a carriage
// return is dropped by the caller, anything else shows as '?'.
static char clean(char c) {
    if (c == '\t') return ' ';
    if (c < 32 || c > 126) return '?';
    return c;
}

static U0 set_text(DdEntry* e, const char* msg) {
    U32 i = 0;
    while (msg[i] && i < DD_TEXT_MAX) { e->text[i] = msg[i]; i++; }
    e->text[i] = 0;
}

// Next entry, or NULL when the document is full or memory ran out. The
// DD_MAX_ENTRIES-th slot is taken by the ERROR entry that says the rest was cut.
static DdEntry* add(Parser* p, DdKind kind, U32 fg, U32 bg) {
    Dd* d = p->d;
    if (p->full || p->oom) return NULL;
    if (d->count >= p->cap) {
        U32 ncap = p->cap ? p->cap * 2 : DD_FIRST_CAP;
        if (ncap > DD_MAX_ENTRIES) ncap = DD_MAX_ENTRIES;
        DdEntry* ne = (DdEntry*)Malloc((size_t)ncap * sizeof(DdEntry));
        if (!ne) { p->oom = TRUE; return NULL; }
        if (d->count) MemCpy(ne, d->e, (size_t)d->count * sizeof(DdEntry));
        if (d->e) Free(d->e);
        d->e = ne;
        p->cap = ncap;
    }
    DdEntry* e = &d->e[d->count++];
    if (d->count == DD_MAX_ENTRIES) {          // last slot: say it, stop
        entry_init(e, DD_ERROR, DD_C_RED, 0);
        set_text(e, "[document too long, rest not shown]");
        p->full = TRUE;
        return NULL;
    }
    entry_init(e, kind, fg, bg);
    return e;
}

static U0 flush_text(Parser* p) {
    if (!p->tl) return;
    DdEntry* e = add(p, DD_TEXT, p->fg, 0);
    if (e) {
        for (U32 i = 0; i < p->tl; i++) e->text[i] = p->tb[i];
        e->text[p->tl] = 0;
    }
    p->tl = 0;
}

static U0 error_msg(Parser* p, const char* msg) {
    DdEntry* e = add(p, DD_ERROR, DD_C_RED, 0);
    if (e) set_text(e, msg);
}

// Room for one more VAL, BAR or LIST; past DD_MAX_LIVE the element is a visible error instead.
static Bool live_slot(Parser* p) {
    if (p->nlive >= DD_MAX_LIVE) { error_msg(p, "[too many live elements]"); return FALSE; }
    p->nlive++;
    return TRUE;
}

// "[bad tag: " + the start of the tag + "]"
// A studio element: a live element, and at most DD_MAX_VIZ of them.
static Bool viz_slot(Parser* p) {
    if (p->nviz >= DD_MAX_VIZ) { error_msg(p, "[too many studio elements]"); return FALSE; }
    if (!live_slot(p)) return FALSE;
    p->nviz++;
    return TRUE;
}

static U0 error_tag(Parser* p, const char* t, size_t len) {
    DdEntry* e = add(p, DD_ERROR, DD_C_RED, 0);
    if (!e) return;
    const char* pre = "[bad tag: ";
    U32 k = 0;
    while (pre[k]) { e->text[k] = pre[k]; k++; }
    for (size_t i = 0; i < len && i < DD_SHOWN; i++) e->text[k++] = clean(t[i]);
    if (len > DD_SHOWN) { e->text[k++] = '.'; e->text[k++] = '.'; }
    e->text[k++] = ']';
    e->text[k] = 0;
}

// ---- argument syntax: ,"string" ,number ----------------------------------

static Bool at_end(Cur* c) { return c->p == c->e; }

static Bool comma(Cur* c) {
    if (c->p < c->e && *c->p == ',') { c->p++; return TRUE; }
    return FALSE;
}

// "text" into out (room for max characters and a NUL); no escapes, so a
// string cannot contain a quote. Fails when unterminated or too long.
static Bool str_arg(Cur* c, char* out, U32 max) {
    if (c->p >= c->e || *c->p != '"') return FALSE;
    c->p++;
    U32 n = 0;
    while (c->p < c->e && *c->p != '"') {
        if (n >= max) return FALSE;
        out[n++] = clean(*c->p++);
    }
    if (c->p >= c->e) return FALSE;
    c->p++;
    out[n] = 0;
    return TRUE;
}

// Decimal digits only, 0..hi.
static Bool num_arg(Cur* c, I32* v, I32 hi) {
    if (c->p >= c->e || *c->p < '0' || *c->p > '9') return FALSE;
    I64 x = 0;
    while (c->p < c->e && *c->p >= '0' && *c->p <= '9') {
        x = x * 10 + (*c->p++ - '0');
        if (x > hi) return FALSE;
    }
    *v = (I32)x;
    return TRUE;
}

// ---- tags ------------------------------------------------------------------

typedef struct { const char* name; U32 color; } ColorTag;
static const ColorTag colors[] = {
    {"RED", DD_C_RED}, {"GREEN", DD_C_GREEN}, {"BLUE", DD_C_BLUE}, {"YELLOW", DD_C_YELLOW},
    {"CYAN", DD_C_CYAN}, {"MAGENTA", DD_C_MAGENTA}, {"WHITE", DD_C_WHITE},
    {"GOLD", DD_C_GOLD}, {"EMERALD", DD_C_EMERALD},
};

// The names SP knows, and the sprite each draws.
static U32 sprite_id(const char* name) {
    if (StrCmp(name, "counter") == 0)  return DD_SP_COUNTER;
    if (StrCmp(name, "torus") == 0)    return DD_SP_TORUS;
    if (StrCmp(name, "terminal") == 0) return DD_SP_TERMINAL;
    if (StrCmp(name, "files") == 0)    return DD_SP_FILES;
    if (StrCmp(name, "audio") == 0)    return DD_SP_AUDIO;
    if (StrCmp(name, "system") == 0)   return DD_SP_SYSTEM;
    if (StrCmp(name, "clock") == 0)    return DD_SP_CLOCK;
    if (StrCmp(name, "logo") == 0)     return DD_SP_LOGO;
    if (StrCmp(name, "generic") == 0)  return DD_SP_GENERIC;
    if (StrCmp(name, "info") == 0)     return DD_SP_INFO;
    return DD_SP_NONE;
}

// The one grammar of the APP tag, shared with the launcher: `APP,"Title"` or
// `APP,"Title",sprite` (t, len: the tag without its $$). Title: at most
// title_max - 1 characters, no quote, shown cleaned (printable ASCII); sprite:
// decimal digits, 0..DD_NUM_MAX, 0 if absent. Nothing may follow.
Bool dd_app_line(const char* t, size_t len, char* title, U32 title_max, I32* sprite) {
    static const char head[] = "APP,";
    if (len < 4 || title_max < 2) return FALSE;
    for (U32 i = 0; i < 4; i++) if (t[i] != head[i]) return FALSE;
    Cur c = { t + 4, t + len };
    I32 n = 0;
    if (!str_arg(&c, title, title_max - 1)) return FALSE;
    if (!at_end(&c) && (!comma(&c) || !num_arg(&c, &n, DD_NUM_MAX) || !at_end(&c))) return FALSE;
    *sprite = n;
    return TRUE;
}

// Handles one tag (t, len, no $$). FALSE: the tag is malformed.
static Bool do_tag(Parser* p, const char* t, size_t len) {
    char name[DD_NAME_MAX];
    Cur c = { t, t + len };
    U32 k = 0;
    while (c.p < c.e && *c.p != ',') {
        if (k >= DD_NAME_MAX - 1) return FALSE;
        name[k++] = *c.p++;
    }
    name[k] = 0;
    if (!k) return FALSE;
    flush_text(p);                              // text before the tag keeps its colour

    if (at_end(&c) && StrCmp(name, "CLOCK") == 0) {   // CLOCK: the default size
        if (!live_slot(p)) return TRUE;
        DdEntry* ce = add(p, DD_CLOCK, p->fg, 0);
        if (ce) { set_text(ce, DD_CLOCK_SOURCE); ce->num = DD_CLOCK_DEFAULT; }
        return TRUE;
    }
    if (at_end(&c)) {                           // tags without arguments: colours
        for (U32 i = 0; i < sizeof(colors) / sizeof(colors[0]); i++)
            if (StrCmp(name, colors[i].name) == 0) { p->fg = colors[i].color; return TRUE; }
        return FALSE;
    }
    comma(&c);                                  // the loop above stopped on it

    char s1[DD_TEXT_MAX + 1], s2[DD_ACTION_MAX];
    I32 n1 = 0, n2 = 0;
    DdEntry* e;

    if (StrCmp(name, "JU") == 0) {
        if (c.e - c.p != 1 || (*c.p != '0' && *c.p != '1')) return FALSE;
        p->d->justify = *c.p == '1';
        return TRUE;
    }
    if (StrCmp(name, "BT") == 0 || StrCmp(name, "LK") == 0) {
        Bool button = name[0] == 'B';
        if (!str_arg(&c, s1, DD_TEXT_MAX) || !comma(&c)) return FALSE;
        Bool numeric = button && c.p < c.e && *c.p >= '0' && *c.p <= '9';   // BT,"label",n: an event for the cell
        if (numeric) {
            if (!num_arg(&c, &n2, DD_ACTION_NUM_MAX) || !at_end(&c)) return FALSE;
            s2[0] = 0;
        } else if (!str_arg(&c, s2, DD_ACTION_MAX - 1) || !at_end(&c)) {
            return FALSE;
        }
        e = add(p, button ? DD_BUTTON : DD_LINK, button ? DD_C_BTN_FG : DD_C_LINK, button ? DD_C_BTN_BG : 0);
        if (e) {
            set_text(e, s1);
            for (U32 i = 0; (e->action[i] = s2[i]) != 0; i++) {}
            e->numeric = numeric;
            e->num = numeric ? n2 : 0;
        }
        return TRUE;
    }
    if (StrCmp(name, "CB") == 0) {
        Bool on = FALSE;
        if (!str_arg(&c, s1, DD_TEXT_MAX) || !comma(&c) || !num_arg(&c, &n1, DD_NUM_MAX)) return FALSE;
        if (!at_end(&c)) {
            if (!comma(&c) || c.e - c.p != 1 || (*c.p != '0' && *c.p != '1')) return FALSE;
            on = *c.p == '1';
        }
        e = add(p, DD_CHECK, p->fg, 0);
        if (e) { set_text(e, s1); e->num = n1; e->checked = on; }
        return TRUE;
    }
    if (StrCmp(name, "TR") == 0) {
        if (!str_arg(&c, s1, DD_TEXT_MAX) || !at_end(&c)) return FALSE;
        e = add(p, DD_TREE, p->fg, 0);
        if (e) set_text(e, s1);
        return TRUE;
    }
    if (StrCmp(name, "SP") == 0) {
        n1 = n2 = DD_SP_DEFAULT;
        if (!str_arg(&c, s1, DD_TEXT_MAX)) return FALSE;
        s2[0] = 0;
        if (!at_end(&c)) {
            if (!comma(&c) || !num_arg(&c, &n1, DD_SP_MAX) || n1 < 1) return FALSE;
            if (!at_end(&c) && (!comma(&c) || !num_arg(&c, &n2, DD_SP_MAX) || n2 < 1)) return FALSE;
            if (!at_end(&c) && (!comma(&c) || !str_arg(&c, s2, DD_ACTION_MAX - 1) || !s2[0])) return FALSE;   // SP,"name",w,h,"action"
            if (!at_end(&c)) return FALSE;
        }
        U32 id = sprite_id(s1);
        if (!id) return FALSE;
        e = add(p, DD_SPRITE, p->fg, 0);
        if (e) {
            set_text(e, s1); e->num = (I32)id; e->w = n1; e->h = n2;
            for (U32 i = 0; (e->action[i] = s2[i]) != 0; i++) {}
        }
        return TRUE;
    }
    if (StrCmp(name, "APP") == 0) {
        if (!dd_app_line(t, len, s1, DD_TITLE_MAX, &n1)) return FALSE;
        for (U32 i = 0; (p->d->title[i] = s1[i]) != 0; i++) {}
        p->d->sprite = (U32)n1;
        return TRUE;
    }
    if (StrCmp(name, "VAL") == 0) {
        n1 = DD_VAL_DEFAULT;
        s2[0] = 0;
        if (!str_arg(&c, s1, DD_TEXT_MAX)) return FALSE;
        if (!at_end(&c) && (!comma(&c) || !num_arg(&c, &n1, DD_TEXT_MAX) || n1 < 1)) return FALSE;
        if (!at_end(&c) && (!comma(&c) || !str_arg(&c, s2, DD_ACTION_MAX - 1) || !s2[0])) return FALSE;   // VAL,"name",n,"action": a badge
        if (!at_end(&c)) return FALSE;
        if (!live_slot(p)) return TRUE;
        e = add(p, DD_VALUE, p->fg, 0);
        if (e) {
            set_text(e, s1); e->num = n1;
            for (U32 i = 0; (e->action[i] = s2[i]) != 0; i++) {}
        }
        return TRUE;
    }
    if (StrCmp(name, "CLOCK") == 0) {
        if (!num_arg(&c, &n1, DD_CLOCK_MAX) || n1 < DD_WIDGET_MIN || !at_end(&c)) return FALSE;
        if (!live_slot(p)) return TRUE;
        e = add(p, DD_CLOCK, p->fg, 0);
        if (e) { set_text(e, DD_CLOCK_SOURCE); e->num = n1; }
        return TRUE;
    }
    if (StrCmp(name, "GAUGE") == 0) {
        s2[0] = 0;
        if (!str_arg(&c, s1, DD_TEXT_MAX) || !comma(&c) || !num_arg(&c, &n1, DD_GAUGE_MAX) || n1 < DD_WIDGET_MIN) return FALSE;
        if (!at_end(&c) && (!comma(&c) || !str_arg(&c, s2, DD_GAUGE_LABEL))) return FALSE;
        if (!at_end(&c)) return FALSE;
        if (!live_slot(p)) return TRUE;
        e = add(p, DD_GAUGE, p->fg, 0);
        if (e) {
            set_text(e, s1); e->num = n1;
            for (U32 i = 0; (e->action[i] = s2[i]) != 0; i++) {}
        }
        return TRUE;
    }
    if (StrCmp(name, "SPECTRUM") == 0) {
        n2 = DD_SPECTRUM_H;
        if (!str_arg(&c, s1, DD_TEXT_MAX) || !comma(&c) || !num_arg(&c, &n1, STUDIO_BANDS_MAX) || n1 < STUDIO_BANDS_MIN) return FALSE;
        if (!at_end(&c) && (!comma(&c) || !num_arg(&c, &n2, DD_VIZ_MAX) || n2 < DD_SPECTRUM_H_MIN)) return FALSE;
        if (!at_end(&c)) return FALSE;
        if (!viz_slot(p)) return TRUE;
        e = add(p, DD_SPECTRUM, p->fg, 0);
        if (e) { set_text(e, s1); e->num = n1; e->ah = n2; }
        return TRUE;
    }
    if (StrCmp(name, "SCOPE") == 0) {
        n1 = 0; n2 = DD_SCOPE_H;
        Bool xy = FALSE;
        if (!str_arg(&c, s1, DD_TEXT_MAX)) return FALSE;
        if (!at_end(&c)) {
            if (!comma(&c) || !num_arg(&c, &n1, DD_SCOPE_W_MAX) || (n1 && n1 < DD_SCOPE_MIN)) return FALSE;
            if (!comma(&c) || !num_arg(&c, &n2, DD_VIZ_MAX) || n2 < DD_SCOPE_MIN) return FALSE;
            if (!at_end(&c)) {
                if (!comma(&c) || !str_arg(&c, s2, 7) || !at_end(&c)) return FALSE;
                if (StrCmp(s2, "xy") == 0) xy = TRUE;
                else if (StrCmp(s2, "wave") != 0) return FALSE;
            }
        }
        if (!viz_slot(p)) return TRUE;
        e = add(p, DD_SCOPE, p->fg, 0);
        if (e) { set_text(e, s1); e->aw = n1; e->ah = n2; e->xy = xy; }
        return TRUE;
    }
    if (StrCmp(name, "BAR") == 0 || StrCmp(name, "LIST") == 0) {
        Bool bar = name[0] == 'B';
        if (!str_arg(&c, s1, DD_TEXT_MAX) || !comma(&c) || !num_arg(&c, &n1, bar ? DD_SP_MAX : DD_ROWS_MAX)
            || n1 < 1 || !at_end(&c)) return FALSE;
        if (!live_slot(p)) return TRUE;
        e = add(p, bar ? DD_BAR : DD_LIST, p->fg, 0);
        if (e) { set_text(e, s1); e->num = n1; }
        return TRUE;
    }
    return FALSE;
}

// $$ at s[i]: find the closing $$, handle the tag, move i past it.
static U0 tag_at(Parser* p) {
    size_t start = p->i + 2, j = start;
    while (j + 1 < p->n && !(p->s[j] == '$' && p->s[j + 1] == '$')) j++;
    if (j + 1 >= p->n) {                        // no closing $$: the rest is the tag
        flush_text(p);
        error_msg(p, "[unterminated tag]");
        p->i = p->n;
        return;
    }
    size_t len = j - start;
    p->i = j + 2;
    if (len > DD_TAG_MAX) { flush_text(p); error_msg(p, "[tag too long]"); return; }
    if (!do_tag(p, p->s + start, len)) { flush_text(p); error_tag(p, p->s + start, len); }
}

Dd* dd_parse(const char* src, size_t len) {
    if (len > DD_MAX_SOURCE) return NULL;
    Dd* d = (Dd*)Malloc(sizeof(Dd));
    if (!d) return NULL;
    d->count = 0;
    d->e = NULL;
    d->justify = FALSE;
    d->title[0] = 0;
    d->sprite = 0;
    d->height = 0;
    d->segs = NULL;
    d->nsegs = d->capsegs = 0;
    d->live = NULL;
    d->nlive = 0;
    d->ground = NULL;
    d->gx = d->gy = 0;

    Parser* p = (Parser*)Malloc(sizeof(Parser));
    if (!p) { Free(d); return NULL; }
    p->d = d; p->s = src; p->n = src ? len : 0; p->i = 0; p->nlive = 0; p->nviz = 0;
    p->cap = 0; p->oom = FALSE; p->full = FALSE;
    p->fg = DD_C_DEFAULT; p->tl = 0;

    while (p->i < p->n && !p->full && !p->oom) {
        char c = p->s[p->i];
        if (c == '$' && p->i + 1 < p->n && p->s[p->i + 1] == '$') {
            tag_at(p);
        } else if (c == '\n') {
            flush_text(p);
            add(p, DD_NEWLINE, p->fg, 0);
            p->i++;
        } else {
            if (c != '\r') {
                p->tb[p->tl++] = clean(c);
                if (p->tl == DD_TEXT_MAX) flush_text(p);
            }
            p->i++;
        }
    }
    flush_text(p);

    Bool oom = p->oom;
    Free(p);
    if (oom) { dd_free(d); return NULL; }
    return d;
}

U0 dd_free(Dd* d) {
    if (!d) return;
    if (d->e) Free(d->e);
    if (d->segs) Free(d->segs);
    if (d->live) {
        for (U32 i = 0; i < d->nlive; i++) if (d->live[i].viz) Free(d->live[i].viz);
        Free(d->live);
    }
    Free(d);
}
