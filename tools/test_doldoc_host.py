#!/usr/bin/env python3
"""
DolDoc parser and layout (src/dd_parse.c, src/dd_layout.c), built on the host with AddressSanitizer and
UBSan (both fatal) and a small C driver that supplies Malloc, Free, MemCpy and
StrCmp, counts live allocations and can fail the Nth one. The unit checks run
documents through the driver and read back the entries it prints; the fuzz
phase feeds it random bytes and mutated valid documents (and out-of-memory
injection: every allocation of every document fails in turn) and demands no sanitizer report, no leak and valid entries.
Layout and hit test: known documents, then every fuzz document at 18 widths
(0 and negative included) with the invariants checked in the driver.
Non-zero exit status on failure.
"""
import os
import random
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "core")
DD_MAX_ENTRIES = 4096
DD_MAX_SOURCE = 256 * 1024
KINDS = ["TEXT", "NEWLINE", "BUTTON", "LINK", "CHECK", "TREE", "SPRITE", "VALUE", "BAR", "LIST", "ERROR"]

DRIVER = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* types.h redefines libc's integer typedefs; give its copies other names here */
#define size_t dd_size_t
#define int8_t dd_int8_t
#define uint8_t dd_uint8_t
#define int16_t dd_int16_t
#define uint16_t dd_uint16_t
#define int32_t dd_int32_t
#define uint32_t dd_uint32_t
#define int64_t dd_int64_t
#define uint64_t dd_uint64_t
#define intptr_t dd_intptr_t
#define uintptr_t dd_uintptr_t
#define ptrdiff_t dd_ptrdiff_t
#include "doldoc.h"
#undef size_t
#undef int8_t
#undef uint8_t
#undef int16_t
#undef uint16_t
#undef int32_t
#undef uint32_t
#undef int64_t
#undef uint64_t
#undef intptr_t
#undef uintptr_t
#undef ptrdiff_t

static long live, fail_at, calls;
void* Malloc(size_t n) { if (++calls == fail_at) return NULL; live++; return malloc(n ? n : 1); }
void  Free(void* p) { if (p) { live--; free(p); } }
void* MemCpy(void* d, const void* s, size_t n) { return memmove(d, s, n); }
int   StrCmp(const char* a, const char* b) { return strcmp(a, b); }

static int printable(const char* s, size_t max) {
    size_t n = 0;
    for (; s[n]; n++) if (n >= max || s[n] < 32 || s[n] > 126) return 0;
    return 1;
}

static int check(Dd* d) {
    if (!d) return 1;                              /* NULL: the caller says whether that is allowed */
    if (d->count > DD_MAX_ENTRIES || (d->count && !d->e)) return 0;
    if (!printable(d->title, DD_TITLE_MAX - 1)) return 0;
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if ((unsigned)e->kind > DD_ERROR) return 0;
        if (!printable(e->text, DD_TEXT_MAX) || !printable(e->action, DD_ACTION_MAX - 1)) return 0;
    }
    if (d->count == DD_MAX_ENTRIES && d->e[d->count - 1].kind != DD_ERROR) return 0;
    return 1;
}

static void dump(Dd* d) {
    printf("%u\t%d\t%u\t%s\n", d->count, (int)d->justify, d->sprite, d->title);
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        printf("%d\t%u\t%u\t%d\t%d\t%d\t%d\t%d\t%s\t%s\n", (int)e->kind, e->fg, e->bg, e->num, (int)e->checked,
               (int)e->collapsed, e->w, e->h, e->text, e->action);
    }
}


static int layout_ok(Dd* d, I32 width) {
    I32 eff = width < 8 ? 8 : width;
    dd_layout(d, width);
    if (d->height < 0) return 0;
    Bool folded = FALSE;
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        if (e->kind == DD_TREE) folded = e->collapsed;
        if (e->kind != DD_TREE && folded) {
            if (e->x || e->y) return 0;
            if (e->kind != DD_SPRITE && (e->w || e->h)) return 0;
            continue;
        }
        if (e->x < 0 || e->y < 0 || e->w < 0 || e->h < 0) return 0;
        if ((long long)e->x + e->w > eff && !(e->x == 0 && e->w > eff)) return 0;   /* only a single wide element overflows */
        if ((long long)e->y + e->h > d->height) return 0;
    }
    return 1;
}

static int hits_ok(Dd* d, unsigned* rs) {
    static DdEntry snap[DD_MAX_ENTRIES];
    if (d->count) memcpy(snap, d->e, d->count * sizeof(DdEntry));
    long long maxx = 40, maxy = (long long)d->height + 40;
    for (U32 i = 0; i < d->count; i++) if ((long long)d->e[i].x + d->e[i].w + 40 > maxx) maxx = (long long)d->e[i].x + d->e[i].w + 40;
    for (int k = 0; k < 48; k++) {
        *rs = *rs * 1664525u + 1013904223u; I32 x = (I32)((*rs >> 8) % (unsigned long long)maxx) - 20;
        *rs = *rs * 1664525u + 1013904223u; I32 y = (I32)((*rs >> 8) % (unsigned long long)maxy) - 20;
        DdEntry* h = dd_hit(d, x, y);
        if (h) {
            if (h < d->e || h >= d->e + d->count) return 0;
            if (h->kind != DD_BUTTON && h->kind != DD_LINK && h->kind != DD_CHECK && h->kind != DD_TREE) return 0;
            if (x < h->x || x >= h->x + h->w || y < h->y || y >= h->y + h->h) return 0;
        }
    }
    dd_hit(d, -2147483647 - 1, 2147483647);
    dd_hit(d, 2147483647, -2147483647 - 1);
    if (d->count && memcmp(snap, d->e, d->count * sizeof(DdEntry))) return 0;   /* hit testing must not change anything */
    for (U32 i = 0; i < d->count; i++) {                                          /* a clickable box's middle hits something */
        DdEntry* e = &d->e[i];
        if (e->w > 0 && e->h > 0 && (e->kind == DD_BUTTON || e->kind == DD_LINK || e->kind == DD_CHECK || e->kind == DD_TREE)) {
            DdEntry* h = dd_hit(d, e->x + e->w / 2, e->y + e->h / 2);
            if (!h) return 0;                       /* folded entries have w = 0 and are not asked */
        }
    }
    return 1;
}

static const I32 widths[] = { -2147483647 - 1, -100, -1, 0, 1, 7, 8, 9, 15, 16, 17, 40, 80, 81, 200, 640, 5000, 2147483647 };

static int layouts_ok(Dd* d, long doc) {
    unsigned rs = 12345u + (unsigned)doc;
    for (unsigned wi = 0; wi < sizeof widths / sizeof widths[0]; wi++) {
        if (!layout_ok(d, widths[wi]) || !hits_ok(d, &rs)) { fprintf(stderr, "layout/hit, width %d, doc %ld\n", widths[wi], doc); return 0; }
        for (U32 i = 0; i < d->count; i++) {         /* fold each tree and unfold again */
            if (d->e[i].kind != DD_TREE) continue;
            if (!dd_toggle(d, &d->e[i]) || !layout_ok(d, widths[wi]) || !hits_ok(d, &rs)) { fprintf(stderr, "toggle, width %d, doc %ld\n", widths[wi], doc); return 0; }
            if (!dd_toggle(d, &d->e[i])) return 0;
        }
        layout_ok(d, widths[wi]);
    }
    return 1;
}

static void dump_layout(Dd* d) {
    printf("H\t%d\n", (int)d->height);
    for (U32 i = 0; i < d->count; i++) {
        DdEntry* e = &d->e[i];
        printf("%d\t%d\t%d\t%d\t%d\n", (int)e->kind, e->x, e->y, e->w, e->h);
    }
}

/* lay W op...: parse stdin, lay out at W, run the ops (hit:x:y prints the index or -1,
   tog:i prints the result and lays out again if it says so, stale:i toggles without laying out), print the layout */
static int lay_main(int argc, char** argv) {
    char* buf = malloc(DD_MAX_SOURCE + 64);
    size_t n = fread(buf, 1, DD_MAX_SOURCE + 64, stdin);
    Dd* d = dd_parse(buf, n);
    if (!d) return 3;
    I32 width = atoi(argv[2]);
    dd_layout(d, width);
    for (int a = 3; a < argc; a++) {
        int x, y, i;
        if (sscanf(argv[a], "hit:%d:%d", &x, &y) == 2) {
            DdEntry* h = dd_hit(d, x, y);
            printf("HIT\t%d\n", h ? (int)(h - d->e) : -1);
        } else if (sscanf(argv[a], "tog:%d", &i) == 1 || sscanf(argv[a], "stale:%d", &i) == 1) {
            Bool r = dd_toggle(d, &d->e[i]);
            printf("TOG\t%d\t%d\n", (int)r, (int)d->e[i].checked);
            if (r && argv[a][0] == 't') dd_layout(d, width);   /* stale: leave the old layout in place */
        }
    }
    dump_layout(d);
    dd_free(d);
    free(buf);
    return live == 0 ? 0 : 2;
}

int main(int argc, char** argv) {
    if (argc > 2 && !strcmp(argv[1], "lay")) return lay_main(argc, argv);
    int fuzz = argc > 1 && !strcmp(argv[1], "fuzz");
    if (!fuzz) {                                   /* one document on stdin: print it */
        char* buf = malloc(DD_MAX_SOURCE + 64);
        size_t n = fread(buf, 1, DD_MAX_SOURCE + 64, stdin);
        Dd* d = dd_parse(buf, n);
        if (!d) { printf("NULL\n"); free(buf); return 0; }
        if (!check(d)) { printf("INVALID\n"); return 1; }
        dump(d);
        dd_free(d);
        free(buf);
        return live == 0 ? 0 : 2;
    }
    long docs = 0;                                 /* records: u32 length, bytes */
    for (;;) {
        unsigned int len;
        if (fread(&len, 4, 1, stdin) != 1) break;
        char* buf = malloc(len ? len : 1);
        if (fread(buf, 1, len, stdin) != len) return 3;
        fail_at = 0; calls = 0;                    /* once clean, counting the allocations */
        Dd* d0 = dd_parse(buf, len);
        long total = calls;
        if (!check(d0) || (!d0 && len <= DD_MAX_SOURCE)) { fprintf(stderr, "bad result, doc %ld\n", docs); return 1; }
        if (d0 && !layouts_ok(d0, docs)) return 4;
        dd_free(d0);
        if (live) { fprintf(stderr, "leak %ld, doc %ld\n", live, docs); return 2; }
        for (long fa = 1; fa <= total; fa++) {     /* then fail each allocation in turn */
            fail_at = fa; calls = 0;
            Dd* d = dd_parse(buf, len);
            if (d || !check(d)) { fprintf(stderr, "failed allocation %ld not reported, doc %ld\n", fa, docs); return 1; }
            if (live) { fprintf(stderr, "leak %ld after failed allocation %ld, doc %ld\n", live, fa, docs); return 2; }
        }
        fail_at = 0;
        free(buf);
        docs++;
    }
    printf("FUZZ %ld\n", docs);
    return 0;
}
'''

failures = []


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label)
    if not cond:
        failures.append(label)


def build(d):
    drv = os.path.join(d, "driver.c")
    open(drv, "w").write(DRIVER)
    exe = os.path.join(d, "dd_host")
    subprocess.run(["clang", "-O1", "-g", "-Wall", "-Wextra", "-fno-builtin", "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all", "-I", os.path.join(CORE, "include"), "-I", os.path.join(ROOT, "include"),
                    drv, os.path.join(ROOT, "src", "dd_parse.c"), os.path.join(ROOT, "src", "dd_layout.c"), "-o", exe], check=True)
    return exe


class Entry:
    def __init__(self, f):
        self.kind = KINDS[int(f[0])]
        self.fg, self.bg, self.num = int(f[1]), int(f[2]), int(f[3])
        self.checked, self.collapsed = bool(int(f[4])), bool(int(f[5]))
        self.w, self.h = int(f[6]), int(f[7])
        self.text, self.action = f[8], f[9]


class Doc:
    def __init__(self, count, justify, sprite, title, entries):
        self.count, self.justify, self.sprite, self.title, self.entries = count, justify, sprite, title, entries


def parse(src):
    data = src if isinstance(src, bytes) else src.encode()
    r = subprocess.run([EXE], input=data, capture_output=True)
    out = r.stdout.decode().split("\n")
    if r.returncode != 0 or out[0] in ("NULL", "INVALID"):
        raise RuntimeError(f"driver exit {r.returncode}: {out[0]} {r.stderr.decode()[:300]}")
    h = out[0].split("\t")
    return Doc(int(h[0]), bool(int(h[1])), int(h[2]), h[3] if len(h) > 3 else "",
               [Entry((l.split("\t") + [""])[:10]) for l in out[1:1 + int(h[0])]])


def kinds(src):
    return [e.kind for e in parse(src).entries]


def entry(src):
    return parse(src).entries[0]


class Lay:
    def __init__(self, height, rows, ops):
        self.height, self.rows, self.ops = height, rows, ops


def layout(src, width, *ops):
    """Lay out src at width, run ops ('hit:x:y', 'tog:i'); returns Lay with .rows [(kind,x,y,w,h)], .ops [str]."""
    data = src if isinstance(src, bytes) else src.encode()
    r = subprocess.run([EXE, "lay", str(width), *ops], input=data, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"driver exit {r.returncode}: {r.stderr.decode()[:300]}")
    lines = r.stdout.decode().split("\n")
    got = [l.split("\t") for l in lines if l]
    ops_out = [l[1:] for l in got if l[0] in ("HIT", "TOG")]
    h = [l for l in got if l[0] == "H"][0]
    rows = [(KINDS[int(l[0])],) + tuple(int(v) for v in l[1:]) for l in got if l[0] not in ("H", "HIT", "TOG")]
    return Lay(int(h[1]), rows, ops_out)


def hit(src, width, x, y, *ops):
    """Index of the entry dd_hit finds after ops, or -1."""
    return int(layout(src, width, *ops, f"hit:{x}:{y}").ops[-1][0])


def fuzz(seeds):
    rng = random.Random(20260111)
    valid = [
        '$$APP,"Player",3$$\n$$RED$$Hello $$WHITE$$world\n$$BT,"Go","open:A.DD"$$ $$LK,"x","audio.pause"$$\n',
        '$$TR,"Section"$$\n$$CB,"opt",12,1$$ $$SP,"torus",32,32$$\n$$VAL,"time"$$ $$BAR,"vol",300$$ $$LIST,"files",8$$\n',
        '$$JU,1$$' + 'word ' * 80 + '\n$$GOLD$$$$EMERALD$$$$MAGENTA$$$$CYAN$$$$YELLOW$$$$BLUE$$$$GREEN$$',
    ]
    recs = []
    for i in range(seeds):
        m = i % 4
        if m == 0:
            doc = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 600)))
        elif m == 1:                                   # random bytes biased to the syntax
            alpha = b'$$$"",,0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ\n -'
            doc = bytes(rng.choice(alpha) for _ in range(rng.randrange(0, 400)))
        else:                                          # mutated valid document
            b = bytearray(rng.choice(valid).encode())
            for _ in range(rng.randrange(1, 12)):
                op = rng.randrange(4)
                p = rng.randrange(len(b) + 1)
                if op == 0 and b:
                    b[p % len(b)] = rng.randrange(256)
                elif op == 1:
                    b[p:p] = rng.choice([b"$$", b'"', b",", b"9" * rng.randrange(1, 30), b"A" * rng.randrange(250, 270)])
                elif op == 2 and b:
                    del b[p % len(b):p % len(b) + rng.randrange(1, 20)]
                else:
                    b = b[:p]
            doc = bytes(b)
        recs.append(doc)
    recs.append(b"a\n" * 10000)
    recs.append(b"a\n" * 100)                      # growth 16 -> 32 -> 64 -> 128: each Malloc fails in turn
    recs.append(b"$$" * 5000)
    recs.append(b"$$" + b"A" * 100000)
    recs.append(b"x" * DD_MAX_SOURCE)
    recs.append(b"\x00" * 1000)
    blob = b"".join(len(r).to_bytes(4, "little") + r for r in recs)
    r = subprocess.run([EXE, "fuzz"], input=blob, capture_output=True)
    return r.returncode, r.stdout.decode().strip(), r.stderr.decode()[:600]


def main():
    global EXE
    EXE = build(tempfile.mkdtemp(prefix="yesos_dd_"))
    check(kinds("Hello") == ["TEXT"], "plain text is one TEXT entry")
    check(kinds("") == [], "empty document has no entries")
    d = parse("$$RED$$a$$WHITE$$b")
    check([e.kind for e in d.entries] == ["TEXT", "TEXT"] and d.entries[0].fg != d.entries[1].fg
          and d.entries[0].fg == 0x00FF5555 and d.entries[1].fg == 0x00FFFFFF, "colour tags change fg between texts")
    check(entry("x").fg == 0x00202020, "default text colour is the file browser's dark grey (readable on the paper)")
    check(entry('$$LK,"l","a"$$').fg == 0x001A4FA0 and entry('$$CB,"c",1$$').fg == 0x00202020
          and entry('$$TR,"t"$$').fg == 0x00202020, "link, checkbox and tree default colours are readable on the paper")
    check(entry('$$MAGENTA$$$$CB,"c",1$$').fg == 0x00FF55FF, "checkbox takes the current colour tag")
    e = entry('$$BT,"Go","open:A.DD"$$')
    check((e.kind, e.text, e.action) == ("BUTTON", "Go", "open:A.DD"), "BT: label and action")
    e = entry('$$LK,"Docs","open:B.DD"$$')
    check((e.kind, e.text, e.action) == ("LINK", "Docs", "open:B.DD"), "LK: label and action")
    e = entry('$$CB,"x",12,1$$')
    check(e.kind == "CHECK" and e.num == 12 and e.checked, "CB: multi-digit id and checked state")
    check(entry('$$CB,"x",2147483647$$').num == 2147483647 and not entry('$$CB,"x",3$$').checked, "CB: largest id, default unchecked")
    check(kinds('$$CB,"x",2147483648$$') == ["ERROR"], "CB: id over the limit is an error")
    check(entry('$$TR,"Sec"$$').kind == "TREE" and not entry('$$TR,"Sec"$$').collapsed, "TR: tree header, open")
    e = entry('$$SP,"torus",40,30$$')
    check((e.kind, e.text, e.w, e.h) == ("SPRITE", "torus", 40, 30), "SP: name and size")
    e = entry('$$SP,"cross"$$')
    check((e.w, e.h) == (24, 24), "SP: default size 24x24")
    e = entry('$$VAL,"clock"$$')
    check((e.kind, e.text) == ("VALUE", "clock"), "VAL: name")
    e = entry('$$BAR,"vol",250$$')
    check((e.kind, e.text, e.num) == ("BAR", "vol", 250), "BAR: name and width")
    e = entry('$$LIST,"files",7$$')
    check((e.kind, e.text, e.num) == ("LIST", "files", 7), "LIST: name and rows")
    check(parse("$$JU,1$$x").justify and not parse("$$JU,1$$$$JU,0$$x").justify, "JU toggles justify")
    d = parse('$$APP,"Player",3$$\nx')
    check(d.title == "Player" and d.sprite == 3 and [e.kind for e in d.entries] == ["NEWLINE", "TEXT"],
          "APP: title and sprite, no entry of its own")
    check(parse("a\nb").count == 3 and kinds("a\nb") == ["TEXT", "NEWLINE", "TEXT"], "newline splits text")
    check(kinds("x" * 600) == ["TEXT"] * 3 and [len(e.text) for e in parse("x" * 600).entries] == [256, 256, 88],
          "text over DD_TEXT_MAX splits into several entries")
    check(parse(b"a\tb\x01\xff\x00c\r").entries[0].text == "a b???c", "control and high bytes shown as space or '?'")
    for bad in ("$$NOPE$$", '$$BT,"open', "$$$$", '$$BT,"a"$$', '$$BT,"a","b","c"$$', "$$RED,1$$", "$$JU,2$$",
                '$$CB,"x"$$', '$$BAR,"v",$$', '$$LIST,"v",-1$$', '$$APP,"' + "t" * 40 + '",1$$', "$$red$$"):
        check(kinds(bad) == ["ERROR"], f"malformed tag is a visible error: {bad[:30]!r}")
    check(kinds("$$" + "A" * 300 + "$$") == ["ERROR"], "tag over DD_TAG_MAX is one error")
    long_ok = '$$BT,"' + "A" * 200 + '","' + "B" * 60 + '"$$'     # well formed in every part, 270 characters
    check(len(long_ok) - 4 > 256 and [(e.kind, e.text) for e in parse(long_ok).entries] == [("ERROR", "[tag too long]")],
          "a well-formed tag over DD_TAG_MAX is still refused")
    check(entry('$$BT,"' + "A" * 200 + '","' + "B" * 30 + '"$$').kind == "BUTTON", "a tag just under DD_TAG_MAX is accepted")
    check(kinds("$$" + "A" * 300 + "$$ok") == ["ERROR", "TEXT"], "text after an over-long tag survives")
    check(kinds("a$$RED") == ["TEXT", "ERROR"], "unterminated tag after text")
    d = parse("a\n" * 10000)
    check(d.count == DD_MAX_ENTRIES and d.entries[-1].kind == "ERROR", "entries capped at DD_MAX_ENTRIES, last is ERROR")
    r = subprocess.run([EXE], input=b"x" * (DD_MAX_SOURCE + 1), capture_output=True)
    check(r.stdout.startswith(b"NULL"), "source over DD_MAX_SOURCE returns NULL")
    check(parse(b"x" * DD_MAX_SOURCE).count > 0, "source of exactly DD_MAX_SOURCE parses")
    # layout and hit test
    L = layout("ab\ncd", 80)
    check(L.rows[0][1:3] == (0, 0) and L.rows[2][1:3] == (0, 18), "layout: a newline moves the next line down 18")
    check(L.rows[0][3:] == (16, 16) and L.height == 36, "layout: text is 8 wide per character, 16 high; height 36")
    check(layout("", 80).height == 0, "layout: empty document has height 0")
    L = layout('$$BT,"Go","x"$$', 80)
    check(L.rows[0] == ("BUTTON", 0, 0, 32, 20), "layout: button is (len+2)*8 by 20")
    check(hit('$$BT,"Go","x"$$', 80, 2, 2) == 0 and hit('$$BT,"Go","x"$$', 80, 31, 19) == 0, "hit: inside a button")
    check(hit('$$BT,"Go","x"$$', 80, 32, 2) == -1 and hit('$$BT,"Go","x"$$', 80, 2, 20) == -1
          and hit('$$BT,"Go","x"$$', 80, -1, 2) == -1, "hit: the box is half open, outside is nothing")
    check(hit('$$BT,"Go","x"$$', 80, 79, 40) == -1, "hit: empty space is nothing")
    check(hit("plain text", 80, 2, 2) == -1, "hit: text is not clickable")
    L = layout('$$BT,"a","x"$$$$BT,"b","y"$$', 80)
    check([r[1] for r in L.rows] == [0, 32], "layout: a gap of one cell after a button")
    L = layout('$$BT,"a","x"$$$$BT,"b","y"$$', 50)
    check(L.rows[1][1:3] == (0, 20) and L.height == 40, "layout: the second button wraps, the first line is 20 high")
    words = " ".join(["longerword"] * 30)
    L = layout(words, 80)
    check(all(r[1] + r[3] <= 80 for r in L.rows) and L.rows[0][3] == 80 and L.height > 18,
          "layout: long text stays inside the width (breaks at the width)")
    L = layout("w" * 200, 80)
    check(L.rows[0][1:] == (0, 0, 80, 20 * 18 - 2) and L.height == 360, "layout: a word wider than the window breaks at the width")
    check(layout("w" * 200, 0).rows[0][3] == 8 and layout("w" * 200, -50).rows[0][3] == 8
          and layout("w" * 200, 7).rows[0][3] == 8 and layout("w" * 200, 15).rows[0][3] == 8,
          "layout: width below 8 counts as 8, cells whole")
    L = layout('x$$BT,"a","x"$$', 4)
    check(L.rows[1][1:3] == (0, 18) and L.rows[1][3] == 24, "layout: an over-wide button sits at x 0 and overflows")
    L = layout('$$VAL,"time"$$$$BAR,"v",100$$$$SP,"s",30,40$$$$LIST,"l",3$$$$NOPE$$', 300)
    check(L.rows[0] == ("VALUE", 0, 0, 32, 16) and L.rows[1] == ("BAR", 32, 0, 100, 16)
          and L.rows[2] == ("SPRITE", 140, 0, 30, 40), "layout: VAL, BAR and SP boxes")
    check(L.rows[3] == ("LIST", 0, 40, 300, 54) and L.rows[4][2] == 94, "layout: LIST is full width, rows*18 high, on its own line")
    check(L.rows[4][0] == "ERROR" and L.rows[4][3] > 0 and L.rows[4][4] == 16, "layout: ERROR is text sized")
    check(layout('$$SP,"s"$$', 80).rows[0][3:] == (24, 24), "layout: SP default 24x24")
    tr = '$$TR,"T"$$\n$$BT,"a","x"$$'
    L = layout(tr, 200)
    check(L.rows[0] == ("TREE", 0, 0, 40, 18) and L.rows[2][1:3] == (0, 36), "layout: tree header on its own line")
    pos = (4, 40)
    check(hit(tr, 200, 4, 40) == 2 and hit(tr, 200, 4, 4) == 0, "hit: button and tree header found")
    check(layout(tr, 200, "tog:0").ops[0] == ["1", "0"], "toggle: a tree asks for a new layout")
    check(hit(tr, 200, *pos, "tog:0") == -1, "hit: nothing inside a collapsed tree")
    check(hit(tr, 200, *pos, "stale:0") == -1, "hit: a collapsed tree hides its entries even before the layout runs again")
    check(hit(tr, 200, 4, 4, "tog:0") == 0, "hit: a collapsed tree header is still hit")
    L = layout(tr, 200, "tog:0")
    check(L.rows[2][1:] == (0, 0, 0, 0) and L.rows[1][1:] == (0, 0, 0, 0),
          "layout: entries inside a collapsed tree are zeroed")
    check(L.height == 18, "layout: a collapsed tree shrinks the height")
    check(hit(tr, 200, *pos, "tog:0", "tog:0") == 2, "toggle: opening the tree again restores the hit")
    cb = '$$CB,"opt",1$$'
    L = layout(cb, 200, "tog:0", "hit:2:2")
    check(L.ops == [["0", "1"], ["0"]], "toggle: a checkbox flips, no new layout; it is hit")
    check(layout("abc", 80, "tog:0").ops[0] == ["0", "0"], "toggle: text does nothing")
    check(layout('x$$SP,"s",9,9$$$$TR,"T"$$$$SP,"s",50,60$$', 100, "tog:1").rows[3][3:] == (50, 60),
          "layout: a sprite in a collapsed tree keeps its size")
    L = layout('a $$LK,"l","x"$$', 80)
    check(hit('a $$LK,"l","x"$$', 80, 20, 5) == 1 and L.rows[1][1] == 16, "hit: a link")
    rc, out, err = fuzz(20000)
    check(rc == 0 and out.startswith("FUZZ 20006"), f"fuzz: 20000 random/mutated documents + 6 limit cases, OOM injection, "
          f"no sanitizer report, no leak, layout and hit invariants at 18 widths (exit {rc} {out} {err})")
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
