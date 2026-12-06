// ============================================================================
// YesOS Desktop - services (see svc.h): the table documents bind to by name,
// and the `shell.*` test values set by `doc set`. A table is registered once
// (32 items in all); nothing here can change or delete anything on disk.
//
// The shell service exists so tests and users can drive live elements:
//   shell.<name>   a value set by `doc set <name> <value>` (16 of them)
//   shell.items    a list of "Row 0" .. "Row N-1", N = shell.rows (10 if unset, at most 100)
//   shell.pick     an action: stores its argument in shell.picked
// ============================================================================

#include "svc.h"
#include "kprintf.h"
#include "memory.h"
#include "shell.h"

static const SvcItem* s_item[SVC_MAX_ITEMS];
static U32            s_count;

Bool svc_register(const SvcItem* table, U32 count) {
    if (!table || !count) {
        kprintf("[SVC] register: nothing to register\n");
        return FALSE;
    }
    if (count > SVC_MAX_ITEMS - s_count) {
        kprintf("[SVC] register: %u items do not fit (%u of %u used)\n", (U64)count, (U64)s_count, (U64)SVC_MAX_ITEMS);
        return FALSE;
    }
    for (U32 i = 0; i < count; i++)
        if (!table[i].name || !table[i].name[0]) {
            kprintf("[SVC] register: item %u has no name\n", (U64)i);
            return FALSE;
        }
    for (U32 i = 0; i < count; i++) s_item[s_count++] = &table[i];
    return TRUE;
}

static const SvcSource* s_src[SVC_MAX_SOURCES];
static U32              s_nsrc;

Bool svc_source_register(const SvcSource* src) {
    if (!src || !src->name || !src->name[0] || !src->peek || s_nsrc >= SVC_MAX_SOURCES) {
        kprintf("[SVC] source: not registered (%s)\n", src && src->name ? src->name : "no name");
        return FALSE;
    }
    s_src[s_nsrc++] = src;
    return TRUE;
}

const SvcSource* svc_source_find(const char* name) {
    if (!name) return NULL;
    for (U32 i = 0; i < s_nsrc; i++)
        if (StrCmp(s_src[i]->name, name) == 0) return s_src[i];
    return NULL;
}

// ---- shell values --------------------------------------------------------------------

#define SHELL_PREFIX "shell."
#define SLOT_NAME_MAX (sizeof(SHELL_PREFIX) + SVC_SHELL_NAME)

typedef struct {
    Bool    used;
    char    name[SLOT_NAME_MAX];                 // "shell.<name>"
    char    val[SVC_SHELL_VALUE + 1];
    SvcItem item;
} Slot;

static Slot s_slot[SVC_SHELL_SLOTS];

static U0 slot_get(U32 n, char* out, U32 max) {
    StrNCpy(out, s_slot[n].val, max);
    out[max - 1] = '\0';
}

#define SLOT_FN(n) static U0 slot_value_##n(char* out, U32 max) { slot_get(n, out, max); }
SLOT_FN(0) SLOT_FN(1) SLOT_FN(2) SLOT_FN(3) SLOT_FN(4) SLOT_FN(5) SLOT_FN(6) SLOT_FN(7)
SLOT_FN(8) SLOT_FN(9) SLOT_FN(10) SLOT_FN(11) SLOT_FN(12) SLOT_FN(13) SLOT_FN(14) SLOT_FN(15)

static U0 (*const s_slot_fn[SVC_SHELL_SLOTS])(char*, U32) = {
    slot_value_0, slot_value_1, slot_value_2, slot_value_3, slot_value_4, slot_value_5, slot_value_6, slot_value_7,
    slot_value_8, slot_value_9, slot_value_10, slot_value_11, slot_value_12, slot_value_13, slot_value_14, slot_value_15,
};

static Slot* slot_named(const char* full) {
    for (U32 i = 0; i < SVC_SHELL_SLOTS; i++)
        if (s_slot[i].used && StrCmp(s_slot[i].name, full) == 0) return &s_slot[i];
    return NULL;
}

// Sets shell.<name> (name without the prefix) to value. FALSE: no free slot.
static Bool slot_set(const char* name, const char* value) {
    char full[SLOT_NAME_MAX];
    ksnprintf(full, sizeof(full), SHELL_PREFIX "%s", name);
    Slot* s = slot_named(full);
    if (!s) {
        for (U32 i = 0; i < SVC_SHELL_SLOTS && !s; i++) if (!s_slot[i].used) s = &s_slot[i];
        if (!s) return FALSE;
        U32 n = (U32)(s - s_slot);
        s->used = TRUE;
        StrNCpy(s->name, full, sizeof(s->name));
        s->name[sizeof(s->name) - 1] = '\0';
        s->item.name = s->name;
        s->item.value = s_slot_fn[n];
        s->item.list = NULL;
        s->item.act = NULL;
    }
    StrNCpy(s->val, value, sizeof(s->val));
    s->val[sizeof(s->val) - 1] = '\0';
    return TRUE;
}

// ---- lookup and actions ----------------------------------------------------------------

const SvcItem* svc_find(const char* name) {
    if (!name) return NULL;
    for (U32 i = 0; i < s_count; i++) if (StrCmp(s_item[i]->name, name) == 0) return s_item[i];
    Slot* s = slot_named(name);
    if (s) return &s->item;
    for (U32 i = 0; i < s_count; i++) {                    // a prefix item: its name ends with ':'
        size_t l = StrLen(s_item[i]->name);
        if (l > 1 && s_item[i]->name[l - 1] == ':' && StrNCmp(name, s_item[i]->name, l) == 0) return s_item[i];
    }
    return NULL;
}

Bool svc_act(const char* action, const char* arg) {
    const SvcItem* it = svc_find(action);
    if (!it || !it->act) return FALSE;
    size_t l = StrLen(it->name);
    if (l > 1 && it->name[l - 1] == ':') arg = action + l;   // what follows the prefix is the argument
    it->act(arg ? arg : "");
    return TRUE;
}

// ---- the shell service -----------------------------------------------------------------------

static U32 shell_rows(U0) {
    const Slot* s = slot_named(SHELL_PREFIX "rows");
    if (!s) return 10;
    U32 n = 0;
    for (const char* p = s->val; *p >= '0' && *p <= '9' && n < 1000; p++) n = n * 10 + (U32)(*p - '0');
    return n > 100 ? 100 : n;
}

static U32 shell_items(U32 row, char* out, U32 max) {
    out[0] = '\0';
    if (row >= shell_rows()) return 0;
    ksnprintf(out, max, "Row %u", (U64)row);
    return 1;
}

static U0 shell_pick(const char* arg) {
    slot_set("picked", arg);
}

static const SvcItem s_shell[] = {
    { "shell.items", NULL, shell_items, NULL },
    { "shell.pick", NULL, NULL, shell_pick },
};

// ---- console: `svc` -----------------------------------------------------------------------

static Bool svc_run(const char* cmd) {
    if (StrCmp(cmd, "svc") != 0 && !shell_is_prefix("svc ", cmd)) return FALSE;
    const char* p = cmd[3] ? cmd + 4 : "";
    U32 vl = 0;
    while (p[vl] && p[vl] != ' ') vl++;
    const char* name = p + vl;
    while (*name == ' ') name++;
    U32 nl = 0;
    while (name[nl] && name[nl] != ' ') nl++;
    const char* arg = name + nl;
    while (*arg == ' ') arg++;
    char nm[64];
    if (nl >= sizeof(nm)) nl = 0;
    for (U32 i = 0; i < nl; i++) nm[i] = name[i];
    nm[nl] = '\0';
    Bool get = vl == 3 && StrNCmp(p, "get", 3) == 0, list = vl == 4 && StrNCmp(p, "list", 4) == 0;
    Bool act = vl == 3 && StrNCmp(p, "act", 3) == 0;
    if (!nl || !(get || list || act)) {
        kprintf("usage: svc get <name> | svc list <name> | svc act <name> [arg]\n");
        return TRUE;
    }
    const SvcItem* it = svc_find(nm);
    char buf[160];
    if (!it) kprintf("svc: %s: no such service\n", nm);
    else if (get) {
        if (!it->value) kprintf("svc: %s: no value\n", nm);
        else { buf[0] = '\0'; it->value(buf, sizeof(buf)); kprintf("[SVC] %s = \"%s\"\n", nm, buf); }
    } else if (list) {
        if (!it->list) kprintf("svc: %s: no list\n", nm);
        else {
            U32 r = 0;
            while (r < 200 && it->list(r, buf, sizeof(buf))) { kprintf("[SVC] %s[%u] = \"%s\"\n", nm, (U64)r, buf); r++; }
            kprintf("[SVC] %s: %u row(s)\n", nm, (U64)r);
        }
    } else {
        if (svc_act(nm, arg)) kprintf("[SVC] %s done\n", nm);
        else kprintf("svc: %s: no such action\n", nm);
    }
    return TRUE;
}

static U0 svc_help(U0) {
    kprintf("  Services (the names documents bind to)\n");
    kprintf("    svc get <name>   svc list <name>   svc act <name> [arg]\n");
}

static const ShellExtension s_svc_shell = { svc_run, svc_help, NULL, NULL };

U0 svc_init(U0) {
    svc_register(s_shell, sizeof(s_shell) / sizeof(s_shell[0]));
    shell_register(&s_svc_shell);
}

U0 svc_doc_set(const char* args) {
    while (*args == ' ') args++;
    const char* n = args;
    U32 nl = 0;
    while (args[nl] && args[nl] != ' ') nl++;
    if (!nl) { kprintf("usage: doc set <name> <value>\n"); return; }
    const char* v = args + nl;
    while (*v == ' ') v++;
    if (nl > SVC_SHELL_NAME) { kprintf("doc set: name too long (at most %u characters)\n", (U64)SVC_SHELL_NAME); return; }
    if (StrLen(v) > SVC_SHELL_VALUE) { kprintf("doc set: value too long (at most %u characters)\n", (U64)SVC_SHELL_VALUE); return; }
    char name[SVC_SHELL_NAME + 1];
    for (U32 i = 0; i < nl; i++) name[i] = n[i];
    name[nl] = '\0';
    if (!slot_set(name, v)) { kprintf("doc set: all %u shell values are in use\n", (U64)SVC_SHELL_SLOTS); return; }
    kprintf("[DOC] shell.%s = \"%s\"\n", name, v);
}
