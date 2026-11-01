#!/usr/bin/env python3
"""
DolDoc parser (src/dd_parse.c), built on the host with AddressSanitizer and
UBSan (both fatal) and a small C driver that supplies Malloc, Free, MemCpy and
StrCmp, counts live allocations and can fail the Nth one. The unit checks run
documents through the driver and read back the entries it prints; the fuzz
phase feeds it random bytes and mutated valid documents (and out-of-memory
injection: every allocation of every document fails in turn) and demands no sanitizer report, no leak and valid entries.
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

int main(int argc, char** argv) {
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
                    drv, os.path.join(ROOT, "src", "dd_parse.c"), "-o", exe], check=True)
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
    rc, out, err = fuzz(20000)
    check(rc == 0 and out.startswith("FUZZ 20006"), f"fuzz: 20000 random/mutated documents + 6 limit cases, OOM injection, "
          f"no sanitizer report, no leak (exit {rc} {out} {err})")
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
