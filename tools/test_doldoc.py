#!/usr/bin/env python3
"""
DolDoc document windows (Tasks 3 and 4): boots YesOS Desktop with a display, a
virtio keyboard and tablet, puts .DD documents on the RedSea disk and checks
that they open in windows and are painted as the test paints them. This file
holds a model of the layout (src/dd_layout.c) and of the painting
(src/dd_paint.c) written from the rules, not from the C: the document is built
as a list of entries, its source is generated from it, and the screenshot of
the real window must equal the model pixel for pixel.

Checks: `doc open` and Enter on the document in the file browser show the
same picture (text, a button, a link, a checkbox, a sprite placeholder, an
error entry, a text wider than the window, a tree, colour tags); a missing
file gives a clear message and no window; a binary file does not crash and
shows sanitised text and an error marker; a click on a checkbox toggles it;
a click on a tree folds it and unfolds it; `open:OTHER.DD` loads that document
in the window; `open:../X.DD`, `open:/X.DD`, `open:`, `open:A/B.DD` and `open:..` are
refused with a visible message and load nothing; an action not available yet
prints one console line; the keys and the wheel (three lines a notch, as QEMU's
tablet sends it) scroll a long document and stop at both ends, a short one does
not scroll, a window without a wheel handler ignores the wheel; after scrolling
and after dragging the grip a click hits the entry now under the pointer and the
old place hits nothing; closing the window gives its memory back. Non-zero exit status on failure.
"""
import os
import re
import shutil
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core", "tools"))
import test_input as ti  # noqa: E402
import test_window as tw  # noqa: E402
import redsea_injector  # noqa: E402

harness = ti.harness
failures = []
W, H = 1024, 768
COLS, ROWS = 72, 24
VIEW_H = (ROWS - 1) * 16
ST_BG, ST_FG = 0xD8D4C8, 0x404040
DEF, LINKC, ERRC = 0x202020, 0x1A4FA0, 0xB02020
LIGHT, DARK, GRAY, BLACK = 0xFFFFFF, 0x555555, 0xAAAAAA, 0x000000
COLORS = {"RED": 0xFF5555, "MAGENTA": 0xFF55FF}
CW, LINE = 8, 18


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label)
    if not cond:
        failures.append(label)


def compare(got, want, label):
    if got.shape != want.shape:
        check(False, f"{label}: screenshot {got.shape[1]}x{got.shape[0]}, expected {want.shape[1]}x{want.shape[0]}")
        return
    bad = int(np.any(got != want, axis=2).sum())
    check(bad == 0, f"{label}: {bad} pixel(s) differ")


# ---- the model: a document, its layout, its picture ------------------------------------------

class E:
    def __init__(self, kind, text="", fg=DEF, action="", checked=False, w=0, h=0):
        self.kind, self.text, self.fg, self.action, self.checked = kind, text, fg, action, checked
        self.collapsed = False
        self.x = self.y = 0
        self.w, self.h = w, h


class Doc:
    """Builds the source and the entries together."""

    def __init__(self):
        self.src, self.e, self.fg = "", [], DEF

    def color(self, name):
        self.src += f"$${name}$$"
        self.fg = COLORS[name]

    def text(self, t):
        self.src += t
        self.e.append(E("TEXT", t, self.fg))

    def nl(self):
        self.src += "\n"
        self.e.append(E("NEWLINE"))

    def bt(self, label, action):
        self.src += f'$$BT,"{label}","{action}"$$'
        self.e.append(E("BUTTON", label, BLACK, action))

    def lk(self, label, action):
        self.src += f'$$LK,"{label}","{action}"$$'
        self.e.append(E("LINK", label, LINKC, action))

    def cb(self, label, ident, on):
        self.src += f'$$CB,"{label}",{ident},{int(on)}$$'
        self.e.append(E("CHECK", label, self.fg, checked=on))

    def tr(self, title):
        self.src += f'$$TR,"{title}"$$'
        self.e.append(E("TREE", title, self.fg))

    def sp(self, name, w, h):
        self.src += f'$$SP,"{name}",{w},{h}$$'
        self.e.append(E("SPRITE", name, self.fg, w=w, h=h))

    def bad(self, name):
        self.src += f"$${name}$$"
        self.e.append(E("ERROR", f"[bad tag: {name}]", ERRC))


def layout(entries, width):
    """dd_layout from the rules in include/doldoc.h."""
    width = max(width, 8)
    st = {"x": 0, "y": 0, "lh": LINE, "used": False}

    def brk():
        st["y"] += st["lh"]
        st["x"], st["lh"], st["used"] = 0, LINE, False

    folded = False
    for e in entries:
        if e.kind == "TREE":
            folded = e.collapsed
        elif folded:
            e.x = e.y = 0
            if e.kind != "SPRITE":
                e.w = e.h = 0
            continue
        if e.kind == "NEWLINE":
            e.x, e.y, e.w, e.h = min(st["x"], width), st["y"], 0, 16
            brk()
            continue
        n = len(e.text)
        gap, own, wraps = 0, False, False
        if e.kind == "BUTTON":
            w, h, gap = (n + 2) * CW, 20, CW
        elif e.kind == "LINK":
            w, h, gap = n * CW, 16, CW
        elif e.kind == "CHECK":
            w, h, gap = (n + 4) * CW, LINE, CW
        elif e.kind == "TREE":
            w, h, own = (n + 4) * CW, LINE, True
        elif e.kind == "SPRITE":
            w, h, gap = e.w, e.h, CW
        else:
            w, h, wraps = n * CW, 16, True
        if wraps and w > width:
            if st["used"]:
                brk()
            cols = width // CW
            rows = (n + cols - 1) // cols
            e.x, e.y, e.w, e.h = 0, st["y"], cols * CW, rows * LINE - 2
            st["y"] += rows * LINE
            continue
        if st["used"] and (own or st["x"] + w > width):
            brk()
        e.x, e.y, e.w, e.h = st["x"], st["y"], w, h
        st["x"] += w + gap
        st["used"] = True
        st["lh"] = max(st["lh"], h)
        if own:
            brk()
    return st["y"] + (st["lh"] if st["used"] else 0)


def fill(img, x, y, w, h, color):
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, img.shape[1]), min(y + h, img.shape[0])
    if x0 < x1 and y0 < y1:
        img[y0:y1, x0:x1] = ti.rgb(color)


def glyph(img, x, y, ch, color):
    g = ti.glyph(ord(ch))
    for r in range(16):
        for c in range(8):
            py, px = y + r, x + c
            if g[r] & (0x80 >> c) and 0 <= py < img.shape[0] and 0 <= px < img.shape[1]:
                img[py, px] = ti.rgb(color)


def string(img, x, y, t, color):
    for i, ch in enumerate(t):
        glyph(img, x + i * CW, y, ch, color)


def paint(entries, img, scroll):
    folded = False
    for e in entries:
        if e.kind == "TREE":
            folded = e.collapsed
        elif folded:
            continue
        x, y = e.x, e.y - scroll
        if e.kind in ("TEXT", "ERROR"):
            color = ERRC if e.kind == "ERROR" else e.fg
            if len(e.text) * CW > e.w:                      # a block, broken at w / 8 columns
                cols = e.w // CW
                for i, ch in enumerate(e.text):
                    glyph(img, x + (i % cols) * CW, y + (i // cols) * LINE, ch, color)
            else:
                string(img, x, y, e.text, color)
        elif e.kind == "BUTTON":
            fill(img, x, y, e.w, e.h, GRAY)
            fill(img, x, y, e.w, 1, LIGHT)
            fill(img, x, y, 1, e.h, LIGHT)
            fill(img, x, y + e.h - 1, e.w, 1, DARK)
            fill(img, x + e.w - 1, y, 1, e.h, DARK)
            string(img, x + 8, y + 2, e.text, e.fg)
        elif e.kind == "LINK":
            string(img, x, y, e.text, e.fg)
            fill(img, x, y + 15, e.w, 1, e.fg)
        elif e.kind == "CHECK":
            string(img, x, y, ("[X] " if e.checked else "[ ] ") + e.text, e.fg)
        elif e.kind == "TREE":
            string(img, x, y, ("[+] " if e.collapsed else "[-] ") + e.text, e.fg)
        elif e.kind == "SPRITE":
            fill(img, x, y, e.w, 1, e.fg)
            fill(img, x, y + e.h - 1, e.w, 1, e.fg)
            fill(img, x, y, 1, e.h, e.fg)
            fill(img, x + e.w - 1, y, 1, e.h, e.fg)


def picture(entries, scroll, status, cols=COLS, rows=ROWS):
    """The window's contents: paper, the document in all rows but the last, the status line."""
    img = np.zeros((rows * 16, cols * 8, 3), np.uint8)
    img[:] = ti.rgb(tw.PAPER)
    height = layout(entries, cols * 8)
    view_h = (rows - 1) * 16
    paint(entries, img[:view_h], scroll)
    fill(img, 0, view_h, cols * 8, 16, ST_BG)
    string(img, 8, view_h, status[:cols - 2], ST_FG)
    return img, height


# ---- the documents ---------------------------------------------------------------------------

def doc1():
    d = Doc()
    d.text("Welcome to DolDoc")
    d.nl()
    d.bt("Go", "open:OTHER.DD")
    d.lk("Docs", "audio.pause")
    d.nl()
    d.cb("Option one", 1, True)
    d.nl()
    d.sp("box", 40, 20)
    d.text(" after the sprite")
    d.nl()
    d.bad("ZZZ")
    d.nl()
    d.text("".join(str(i % 10) for i in range(150)))
    d.nl()
    d.color("RED")
    d.text("red text")
    d.nl()
    d.color("MAGENTA")
    d.text("magenta text")
    d.nl()
    d.tr("Section")
    d.nl()
    d.text("inside the section")
    d.nl()
    d.text("more inside")
    return d


def other():
    d = Doc()
    d.text("Other document")
    d.nl()
    d.bt("Back", "open:DOC1.DD")
    d.nl()
    d.bt("Up", "open:../X.DD")
    d.bt("Abs", "open:/X.DD")
    d.bt("Empty", "open:")
    d.bt("Sub", "open:A/B.DD")
    d.bt("Gone", "open:GONE.DD")
    d.bt("Dots", "open:..")
    d.nl()
    d.bt("w" * 75, "x")
    return d


def longdoc(n=1200):
    d = Doc()
    for i in range(n):
        d.text(f"Line {i}")
        d.nl()
    return d


def bindoc():
    """BIN.DD is these bytes: control and high bytes show as ?, the cut tag as an error."""
    raw = b"\x7fELF\x00\x01\x02binary\x00\xff\xfe\ndata\x80end$$XY"
    d = Doc()
    d.text("?ELF???binary???")
    d.nl()
    d.text("data?end")
    d.e.append(E("ERROR", "[unterminated tag]", ERRC))
    return d, raw


def clickdoc():
    """A checkbox on line 12 among plain lines: scrolling moves it."""
    d = Doc()
    for i in range(12):
        d.text(f"Line {i}")
        d.nl()
    d.cb("Target", 1, False)
    d.nl()
    for i in range(40):
        d.text(f"Below {i}")
        d.nl()
    return d


def reflowdoc():
    """Text that wraps differently at other widths, then a checkbox below it."""
    d = Doc()
    d.text("".join(str(i % 10) for i in range(150)))
    d.nl()
    d.cb("After", 1, False)
    d.nl()
    for i in range(30):
        d.text(f"Tail {i}")
        d.nl()
    return d


def center(e, win, scroll=0):
    """Screen position of a point inside entry e, the document scrolled by scroll."""
    return win.x + tw.B + e.x + 4, win.y + tw.B + tw.T + e.y - scroll + 4


def heap_kb(vm):
    m = vm.send("mem", 1.5)
    r = re.search(r"Heap memory in use\s*:\s*(\d+) KB", vm.since(m))
    return int(r.group(1)) if r else -1


def windows(vm):
    m = vm.send("window list", 1.5)
    return {int(i): (int(x), int(y)) for i, x, y in re.findall(r"  (\d+): \".*?\" at (\d+),(\d+),", vm.since(m))}


def doc_status(vm):
    m = vm.send("doc status", 1.5)
    r = re.search(r"Doc (\d+): (\S+), (\d+) entries, scroll (-?\d+), status \"(.*)\"", vm.since(m))
    return r.groups() if r else None


def main():
    tmpdir = tempfile.mkdtemp(prefix="yesos_doldoc_")
    disk = os.path.join(tmpdir, "disk.img")
    qmp = os.path.join(tmpdir, "qmp.sock")
    shot = os.path.join(tmpdir, "shot.ppm")
    shutil.copyfile(harness.SRC_DISK, disk)

    d1, o1, lg = doc1(), other(), longdoc()
    bd, braw = bindoc()
    files = {"DOC1.DD": d1.src.encode(), "OTHER.DD": o1.src.encode(), "LONG.DD": lg.src.encode(),
             "BIN.DD": braw, "X.DD": b"Not to be loaded.\n",
             "BIG.DD": b"a" * (256 * 1024 + 1), "CLICK.DD": clickdoc().src.encode(),
             "REFLOW.DD": reflowdoc().src.encode()}
    for name, data in files.items():
        check(redsea_injector.inject_bytes(disk, data, name), f"{name} ({len(data)} bytes) put on the disk")

    vm = ti.InputYesOS(disk, 40000 + os.getpid() % 20000, qmp)
    try:
        check(vm.wait_for("YesOS [", 90), "system boots with display, keyboard and tablet")
        s = tw.Session(vm)
        s.point(1000, 750)
        con = tw.Win(0, 40, 40, tw.COLS, tw.ROWS, tw.TITLE, closable=False)
        s.clear_terminal()

        def screen(wins, focus, label):
            con.content = s.client()
            compare(vm.screendump(shot), tw.compose(W, H, wins, focus, s.ptr), label)

        def docwin(wid, title, entries, scroll, status, cols=COLS, rows=ROWS):
            pos = windows(vm)
            win = tw.Win(wid, *pos[wid], cols, rows, title)
            win.content = picture(entries, scroll, status, cols, rows)[0]
            return win

        def wheel(name, times=1):
            for _ in range(times):
                vm.button(name, True)          # as QEMU's tablet delivers a notch
                vm.button(name, False)
            time.sleep(0.4)

        # a missing file: a clear message, no window
        m = vm.send("doc open /NOPE.DD", 1.5)
        check("doc: /NOPE.DD: no such file" in vm.since(m) and list(windows(vm)) == [0],
              "doc open on a missing file says so and opens no window")
        m = vm.send("doc open", 1.5)
        check("usage: doc open <file.DD>" in vm.since(m), "doc open without a file prints the usage")
        m = vm.send("doc openfoo", 1.5)
        check("usage:" in vm.since(m) and list(windows(vm)) == [0], "doc openfoo is not doc open")

        # a file over the limit: the reason, no window
        m = vm.send("doc open /BIG.DD", 3)
        check("doc: /BIG.DD: too large (262145 bytes, the limit is 262144)" in vm.since(m) and list(windows(vm)) == [0],
              "a document over 256 KiB is refused with the reason and opens no window")

        # a document in a folder: open:B.DD is looked up beside it
        vm.send("mkdir /SUB", 1)
        sa, sb = Doc(), Doc()
        sa.text("SubA")
        sa.bt("Next", "open:B.DD")
        sb.text("SubB reached")
        vm.send("write /SUB/A.DD " + sa.src, 1)
        vm.send("write /SUB/B.DD " + sb.src, 1)
        m = vm.send("doc open /SUB/A.DD", 1.5)
        r = re.search(r"\[DOC\] window (\d+): /SUB/A.DD", vm.since(m))
        check(r is not None, "doc open /SUB/A.DD opens a document in a folder")
        if r:
            swid = int(r.group(1))
            sw = docwin(swid, "A.DD", sa.e, 0, "/SUB/A.DD")
            screen([con, sw], swid, "document in /SUB: its picture")
            layout(sa.e, COLS * 8)
            s.point(*center(sa.e[1], sw))
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(0.7)
            sw = docwin(swid, "B.DD", sb.e, 0, "/SUB/B.DD")
            screen([con, sw], swid, "open:B.DD from /SUB/A.DD loads /SUB/B.DD (folder of the document)")
            vm.send(f"window close {swid}", 1)

        # doc open: the picture is the model's
        m = vm.send("doc open /DOC1.DD", 1.5)
        r = re.search(r"\[DOC\] window (\d+): /DOC1.DD", vm.since(m))
        check(r is not None, "doc open /DOC1.DD opens a window")
        wid = int(r.group(1)) if r else 1
        w1 = docwin(wid, "DOC1.DD", d1.e, 0, "/DOC1.DD")
        screen([con, w1], wid, "doc open: text, button, link, checkbox, sprite box, error, wide text, colours, tree")
        st = doc_status(vm)
        check(st is not None and st[1] == "/DOC1.DD" and int(st[2]) == len(d1.e) and st[4] == "",
              f"doc status: path, entry count, no message ({st})")

        # Enter on the document in the file browser: the same picture
        vm.send(f"window close {wid}", 1)
        m = vm.send("files", 1.5)
        bid = int(re.search(r"\[FILES\] window (\d+)", vm.since(m)).group(1))
        m = vm.send("files list", 1.5)
        names = re.findall(r"\n  ([^ \n]+?)/? \d+\r?(?=\n)", vm.since(m))
        for _ in range(names.index("DOC1.DD")):
            vm.tap("down")
        vm.tap("ret")
        time.sleep(1)
        pos = windows(vm)
        wid = max(pos)
        check(wid != bid, "Enter on DOC1.DD in the browser opens a document window")
        vm.send(f"window close {bid}", 1)
        w1 = docwin(wid, "DOC1.DD", d1.e, 0, "/DOC1.DD")
        screen([con, w1], wid, "Enter in the browser: the same picture as doc open")

        # a checkbox
        cb = d1.e[next(i for i, e in enumerate(d1.e) if e.kind == "CHECK")]
        layout(d1.e, COLS * 8)
        s.point(*center(cb, w1))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.5)
        cb.checked = False
        w1 = docwin(wid, "DOC1.DD", d1.e, 0, "/DOC1.DD")
        screen([con, w1], wid, "click on the checkbox: [ ]")

        # a tree: fold and unfold
        tr = d1.e[next(i for i, e in enumerate(d1.e) if e.kind == "TREE")]
        s.point(*center(tr, w1))
        for state in (True, False):
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(0.5)
            tr.collapsed = state
            w1 = docwin(wid, "DOC1.DD", d1.e, 0, "/DOC1.DD")
            screen([con, w1], wid, "click on the tree header: " + ("folded, [+]" if state else "unfolded, [-]"))

        # a link with an action that does nothing yet: one console line
        lk = d1.e[next(i for i, e in enumerate(d1.e) if e.kind == "LINK")]
        mark = len(vm.output())
        s.point(*center(lk, w1))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.5)
        check(vm.since(mark).count("[DOC] action not available yet: audio.pause") == 1,
              "an action that does not exist yet prints one console line")

        # open:OTHER.DD loads it in the window
        go = d1.e[next(i for i, e in enumerate(d1.e) if e.kind == "BUTTON")]
        s.point(*center(go, w1))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.7)
        w1 = docwin(wid, "OTHER.DD", o1.e, 0, "/OTHER.DD")
        screen([con, w1], wid, "open:OTHER.DD: the other document in the same window (wide button clipped)")
        layout(o1.e, COLS * 8)
        btn = {e.text: e for e in o1.e if e.kind == "BUTTON"}
        mark = len(vm.output())
        for label, target in (("Up", "../X.DD"), ("Abs", "/X.DD"), ("Empty", "(no file name)"), ("Sub", "A/B.DD"), ("Dots", "..")):
            s.point(*center(btn[label], w1))
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(0.5)
            w1 = docwin(wid, "OTHER.DD", o1.e, 0, f"open refused: {target}")
            screen([con, w1], wid, f"open:{target if label != 'Empty' else ''} is refused, the document stays")
        check(vm.since(mark).count("[DOC] open refused:") == 5, "each refused target is reported once on the console")
        st = doc_status(vm)
        check(st is not None and st[1] == "/OTHER.DD", f"nothing was loaded: still /OTHER.DD ({st})")
        s.point(*center(btn["Gone"], w1))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.5)
        w1 = docwin(wid, "OTHER.DD", o1.e, 0, "GONE.DD: no such file")
        screen([con, w1], wid, "open:GONE.DD: a missing target is a message")

        # back: DOC1.DD again, from its initial state
        s.point(*center(btn["Back"], w1))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.7)
        d1b = doc1()
        w1 = docwin(wid, "DOC1.DD", d1b.e, 0, "/DOC1.DD")
        screen([con, w1], wid, "open:DOC1.DD: back, the checkbox as the document says")
        vm.send(f"window close {wid}", 1)

        # a long document: scroll with the keys; closing gives the memory back
        base = heap_kb(vm)
        m = vm.send("doc open /LONG.DD", 2)
        wid = int(re.search(r"\[DOC\] window (\d+)", vm.since(m)).group(1))
        used = heap_kb(vm)
        check(used - base > 800, f"a long document takes memory ({used - base} KB)")
        height = layout(lg.e, COLS * 8)
        top = {"v": 0}

        def view(label):
            win = docwin(wid, "LONG.DD", lg.e, top["v"], "/LONG.DD")
            screen([con, win], wid, label)

        view("long document at the top")
        vm.tap("down")
        vm.tap("down")
        top["v"] = 2 * LINE
        view("Down twice: scrolled two lines")
        vm.tap("pgdn")
        top["v"] += VIEW_H
        view("Page Down: one view further")
        vm.tap("end")
        top["v"] = height - VIEW_H
        view("End: the last lines, no blank space after them")
        vm.tap("down")
        view("Down at the end stays")
        vm.tap("home")
        top["v"] = 0
        view("Home: back to the top")
        st = doc_status(vm)
        check(st is not None and int(st[3]) == 0, f"doc status after Home: scroll 0 ({st})")

        # the wheel: three lines a notch; Up one line; Page Up one view; the clamp at both ends
        wp = windows(vm)[wid]
        s.point(wp[0] + tw.B + 200, wp[1] + tw.B + tw.T + 100)
        wheel("wheel-down")
        top["v"] = 3 * LINE
        view("wheel down one notch: 54 px")
        wheel("wheel-down", 2)
        top["v"] = 9 * LINE
        view("wheel down two more notches: 162 px")
        wheel("wheel-up")
        top["v"] = 6 * LINE
        view("wheel up one notch: 108 px")
        vm.tap("up")
        top["v"] -= LINE
        view("Up: one line (18 px)")
        vm.tap("pgdn")
        vm.tap("pgup")
        view("Page Down then Page Up: back where it was")
        wheel("wheel-up", 5)
        top["v"] = 0
        view("wheel up past the top stays at 0")
        vm.tap("end")
        top["v"] = height - VIEW_H
        wheel("wheel-down", 2)
        view("wheel down at the end stays: no space after the last line")
        st = doc_status(vm)
        check(st is not None and int(st[3]) == height - VIEW_H, f"doc status at the end: scroll height - view ({st})")
        vm.tap("home")

        # a window with no wheel handler on top: the wheel over it does nothing
        top["v"] = 0
        m = vm.send("window new 20 6 Plain", 1.5)
        pid = int(re.search(r"\[WINDOW\] (\d+)", vm.since(m)).group(1))
        pos = windows(vm)
        plain = tw.Win(pid, *pos[pid], 20, 6, "Plain")
        s.point(plain.x + tw.B + 40, plain.y + tw.B + tw.T + 40)
        wheel("wheel-down", 3)
        screen([con, docwin(wid, "LONG.DD", lg.e, 0, "/LONG.DD"), plain], pid,
               "wheel over a window without a handler: it and the document below stay as they were")
        st = doc_status(vm)
        check(st is not None and int(st[3]) == 0, f"the document below did not scroll ({st})")
        vm.send(f"window close {pid}", 1)

        # grow the window with the document at its end: the scroll is clamped to the new view
        wp = windows(vm)[wid]
        vm.tap("end")
        gx, gy = wp[0] + tw.B + COLS * 8 + tw.B - 6, wp[1] + tw.B + tw.T + ROWS * 16 + tw.B - 6
        s.drag(gx, gy, gx, gy + 96)
        top2 = height - (ROWS + 6 - 1) * 16
        win = docwin(wid, "LONG.DD", lg.e, top2, "/LONG.DD", COLS, ROWS + 6)
        screen([con, win], wid, "window grown by 6 rows at the end: scroll clamped, no blank space after the last line")
        st = doc_status(vm)
        check(st is not None and int(st[3]) == top2, f"doc status after growing: scroll {top2} ({st})")
        vm.send(f"window close {wid}", 1)
        after = heap_kb(vm)
        check(abs(after - base) <= 8, f"closing the window frees the document ({base} KB before, {after} KB after)")

        # a document shorter than the window does not scroll
        m = vm.send("doc open /OTHER.DD", 1.5)
        wid = int(re.search(r"\[DOC\] window (\d+)", vm.since(m)).group(1))
        wp = windows(vm)[wid]
        s.point(wp[0] + tw.B + 200, wp[1] + tw.B + tw.T + 300)
        for k in ("pgdn", "end", "down"):
            vm.tap(k)
        wheel("wheel-down", 2)
        screen([con, docwin(wid, "OTHER.DD", o1.e, 0, "/OTHER.DD")], wid,
               "a document shorter than the window: keys and wheel leave it at the top")
        st = doc_status(vm)
        check(st is not None and int(st[3]) == 0, f"doc status of the short document: scroll 0 ({st})")
        vm.send(f"window close {wid}", 1)

        # after scrolling, a click hits the entry now under the pointer; the old place hits nothing
        ck = clickdoc()
        m = vm.send("doc open /CLICK.DD", 1.5)
        wid = int(re.search(r"\[DOC\] window (\d+)", vm.since(m)).group(1))
        layout(ck.e, COLS * 8)
        cbe = next(e for e in ck.e if e.kind == "CHECK")
        wp = windows(vm)[wid]
        s.point(wp[0] + tw.B + 400, wp[1] + tw.B + tw.T + 300)
        wheel("wheel-down", 3)
        w2 = docwin(wid, "CLICK.DD", ck.e, 3 * LINE * 3, "/CLICK.DD")
        screen([con, w2], wid, "click document scrolled by three notches (162 px)")
        s.point(*center(cbe, w2, 0))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.5)
        screen([con, docwin(wid, "CLICK.DD", ck.e, 162, "/CLICK.DD")], wid,
               "after scrolling, a click where the checkbox was does not toggle it")
        s.point(*center(cbe, w2, 162))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.5)
        cbe.checked = True
        screen([con, docwin(wid, "CLICK.DD", ck.e, 162, "/CLICK.DD")], wid,
               "after scrolling, a click on the checkbox's new place toggles it")
        vm.send(f"window close {wid}", 1)

        # drag the grip: the text reflows to the model, and clicks follow the new layout
        rf = reflowdoc()
        m = vm.send("doc open /REFLOW.DD", 1.5)
        wid = int(re.search(r"\[DOC\] window (\d+)", vm.since(m)).group(1))
        layout(rf.e, COLS * 8)
        cbe = next(e for e in rf.e if e.kind == "CHECK")
        old_at = center(cbe, docwin(wid, "REFLOW.DD", rf.e, 0, "/REFLOW.DD"))
        wp = windows(vm)[wid]
        gx, gy = wp[0] + tw.B + COLS * 8 + tw.B - 6, wp[1] + tw.B + tw.T + ROWS * 16 + tw.B - 6
        s.drag(gx, gy, gx - 336, gy)
        w3 = docwin(wid, "REFLOW.DD", rf.e, 0, "/REFLOW.DD", 30, ROWS)
        screen([con, w3], wid, "grip dragged to 30 columns: the text reflows as the model lays it out")
        layout(rf.e, 30 * 8)
        s.point(*old_at)
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.5)
        screen([con, docwin(wid, "REFLOW.DD", rf.e, 0, "/REFLOW.DD", 30, ROWS)], wid,
               "after resizing, a click where the checkbox was does not toggle it")
        s.point(*center(cbe, w3))
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.5)
        cbe.checked = True
        screen([con, docwin(wid, "REFLOW.DD", rf.e, 0, "/REFLOW.DD", 30, ROWS)], wid,
               "after resizing, a click on the checkbox's new place toggles it")
        vm.send(f"window close {wid}", 1)

        # a binary file: no crash, sanitised text and an error marker; the console still answers
        m = vm.send("doc open /BIN.DD", 1.5)
        r = re.search(r"\[DOC\] window (\d+)", vm.since(m))
        check(r is not None, "doc open on a binary file opens a window")
        wid = int(r.group(1)) if r else 1
        wb = docwin(wid, "BIN.DD", bd.e, 0, "/BIN.DD")
        screen([con, wb], wid, "binary file: ? for control and high bytes, [unterminated tag] in red")
        m = vm.send("window list", 1.5)
        check("YesOS Console" in vm.since(m), "the console still answers after a binary document")
        vm.send(f"window close {wid}", 1)
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "no kernel faults")
    finally:
        vm.stop()
    shutil.rmtree(tmpdir, ignore_errors=True)

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
