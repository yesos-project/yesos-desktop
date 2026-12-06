#!/usr/bin/env python3
"""
DolDoc live elements and the service table (Task 6): boots YesOS Desktop with a
display, keyboard and tablet, puts a document with $$VAL$$, $$BAR$$ and $$LIST$$
on the RedSea disk and drives it with `doc set` (values named shell.<name>) and
the shell test items (shell.items: a list of "Row N"; shell.pick: an action that
stores its argument in shell.picked). The screenshot of the real window must equal the
model written here from the rules in include/doldoc.h (the layout and painting
of test_doldoc.py plus the three live elements), pixel for pixel.

Checks: a service that does not exist shows a red [no service NAME] in place,
for a VAL and for a BAR, and the value appears when it is set; a changed value
is repainted within 200 ms (dd_repaints +1) and composes exactly the element's
rectangle (the console's own cost is measured with a value no element shows and
taken away); a value longer than the box is cut to it and nothing is laid out
again; with no change for 3 s neither dd_repaints nor the composed pixels grow;
BAR at 0, 500, 1000, over 1000, negative and non-numeric (clamped, and a value
that clamps to the same level repaints nothing); LIST: a click selects a row,
Down and Up move it, the list scrolls inside its rows, the ends hold, a click
outside the rows does nothing; a button gets the selected row as its argument,
an argument of its own wins, Enter on a selected row runs the first button's
action; a button with an unknown action prints one console line and changes
nothing; a minimised window is not polled, and when restored shows the current
values; `doc set` keeps 16 values and says so when full, and bounds names and
values; `doc status` shows the bound documents and the repaints; closing the
window unbinds it and the idle poll stays quiet. Non-zero exit status on failure.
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
import test_doldoc as td  # noqa: E402
import redsea_injector  # noqa: E402

harness = ti.harness
check = td.check
failures = td.failures
W, H = 1280, 720
COLS, ROWS = 72, 24
VIEW_H = (ROWS - 1) * 16
PAPER = tw.PAPER
BAR_BG, SEL_BG, SEL_FG = 0x1E293B, 0x1E293B, 0x38BDF8
LIST_ROW = 18


# ---- the model: the document of the test and its picture -------------------------------------

class Live(td.E):
    """A stand-in with the box of a live element: text of `chars` characters (VAL) or a
    sprite box (BAR, LIST), so td.layout puts it where dd_layout does."""

    def __init__(self, kind, name, num, fg=td.DEF):
        if kind == "VAL":
            super().__init__("TEXT", "x" * num, fg)
        else:
            super().__init__("SPRITE", "torus", fg, w=num if kind == "BAR" else COLS * 8,
                             h=16 if kind == "BAR" else num * LIST_ROW)
        self.live, self.name, self.num = kind, name, num


class SvcDoc(td.Doc):
    def val(self, name, chars=None):
        self.src += f'$$VAL,"{name}"' + ("" if chars is None else f",{chars}") + "$$"
        self.e.append(Live("VAL", name, 24 if chars is None else chars, self.fg))

    def bar(self, name, width):
        self.src += f'$$BAR,"{name}",{width}$$'
        self.e.append(Live("BAR", name, width, self.fg))

    def lst(self, name, rows):
        self.src += f'$$LIST,"{name}",{rows}$$'
        self.e.append(Live("LIST", name, rows, self.fg))


def level_of(text):
    """The rules for a BAR's text: wholly an optional sign and digits, a negative is 0, 0..1000."""
    m = re.fullmatch(r"([+-]?)(\d+)", text)
    if not m or m.group(1) == "-":
        return 0
    return min(int(m.group(2)), 1000)


class State:
    """What the document shows: the values, the number of list rows, the list's selection."""

    def __init__(self):
        self.vals, self.rows, self.sel, self.top = {}, 10, -1, 0

    def listrow(self, r):
        return f"Row {r}" if 0 <= r < self.rows else None


def paint_live(e, img, st):
    x, y = e.x, e.y
    if e.name not in st.vals and e.name != "shell.items":
        sub = img[y:y + e.h, x:x + e.w]
        sub[:] = ti.rgb(PAPER)
        td.string(sub, 0, 0, f"[no service {e.name}]", td.ERRC)
        return
    if e.live == "VAL":
        td.fill(img, x, y, e.w, e.h, PAPER)
        td.string(img, x, y, st.vals[e.name][:e.num], e.fg)
    elif e.live == "BAR":
        lv = level_of(st.vals[e.name])
        td.fill(img, x, y, e.w, e.h, td.DARK)
        td.fill(img, x + 1, y + 1, e.w - 2, e.h - 2, BAR_BG)
        td.fill(img, x + 1, y + 1, lv * (e.w - 2) // 1000, e.h - 2, e.fg)
    else:
        td.fill(img, x, y, e.w, e.h, PAPER)
        for r in range(e.num):
            t = st.listrow(st.top + r)
            if t is None:
                break
            ry = y + r * LIST_ROW
            sel = st.top + r == st.sel
            if sel:
                td.fill(img, x, ry, e.w, LIST_ROW, SEL_BG)
            td.string(img, x + 4, ry + 1, t, SEL_FG if sel else e.fg)


def picture(entries, st, status="/SVC.DD"):
    img = np.zeros((ROWS * 16, COLS * 8, 3), np.uint8)
    img[:] = ti.rgb(PAPER)
    td.layout(entries, COLS * 8)
    for e in entries:
        if hasattr(e, "live"):
            paint_live(e, img[:VIEW_H], st)
        else:
            td.paint([e], img[:VIEW_H], 0)
    td.fill(img, 0, VIEW_H, COLS * 8, 16, td.ST_BG)
    td.string(img, 8, VIEW_H, status[:COLS - 2], td.ST_FG)
    return img


def svcdoc():
    d = SvcDoc()
    d.text("Value: ")
    d.val("shell.x", 12)
    d.nl()
    d.text("Bar: ")
    d.bar("shell.b", 200)
    d.nl()
    d.text("Gone: ")
    d.val("nope.thing")
    d.nl()
    d.bar("nope.bar", 200)
    d.nl()
    d.text("Picked: ")
    d.val("shell.picked", 10)
    d.nl()
    d.lst("shell.items", 4)
    d.bt("Pick", "shell.pick")
    d.bt("Fixed", "shell.pick fixed")
    d.bt("Bad", "no.such")
    return d


def named(d, name):
    return next(e for e in d.e if getattr(e, "name", None) == name)


def button(d, label):
    return next(e for e in d.e if e.kind == "BUTTON" and e.text == label)


# ---- the VM ----------------------------------------------------------------------------------

def live(vm):
    """(bound documents, element repaints, pixels composed less the panels' and the widgets' own repaints):
    the top bar's time badge turns with the wall clock's minute and the widgets (a clock, the harts' gauges,
    include/widgets.h) repaint with time, apart from any document; `doc status` counts both apart."""
    m = vm.send("doc status", 1.0)
    out = vm.since(m)
    r = re.search(r"Live: (\d+) bound document\(s\), (\d+) element repaints, (\d+) pixels composed", out)
    pn = re.search(r"panels: \d+ bound, \d+ element repaints, (\d+) pixels repainted", out)
    wd = re.search(r"widgets: \d+ element repaints, (\d+) pixels repainted", out)
    if not r or not pn or not wd:
        return (-1, -1, -1)
    return int(r.group(1)), int(r.group(2)), int(r.group(3)) - int(pn.group(1)) - int(wd.group(1))


def windows(vm):
    m = vm.send("window list", 1.0)
    return {int(i): (int(x), int(y)) for i, x, y in re.findall(r"  (\d+): \".*?\" at (\d+),(\d+),", vm.since(m))}


def main():
    tmpdir = tempfile.mkdtemp(prefix="yesos_services_")
    disk = os.path.join(tmpdir, "disk.img")
    qmp = os.path.join(tmpdir, "qmp.sock")
    shot = os.path.join(tmpdir, "shot.ppm")
    shutil.copyfile(harness.SRC_DISK, disk)

    d = svcdoc()
    st = State()
    check(redsea_injector.inject_bytes(disk, d.src.encode(), "SVC.DD"), "SVC.DD put on the disk")

    vm = ti.InputYesOS(disk, 40000 + os.getpid() % 20000, qmp)
    try:
        check(vm.wait_for("YesOS [", 90), "system boots with display, keyboard and tablet")
        s = tw.Session(vm)
        s.point(1000, 710)
        con = tw.Win(0, tw.CON_X, tw.CON_Y, tw.COLS, tw.ROWS, tw.TITLE, closable=False)
        s.clear_terminal()
        wid = 1
        win = None

        def screen(label):
            con.content = s.client()
            win.content = picture(d.e, st)
            got, want = vm.screendump(shot), tw.compose(W, H, [con, win], wid, s.ptr)
            td.compare(got, want, label)
            if got.shape == want.shape and np.any(got != want):
                ys, xs = np.nonzero(np.any(got != want, axis=2))     # where, in window coordinates
                print(f"        differs in x {xs.min() - win.x - tw.B}..{xs.max() - win.x - tw.B}, "
                      f"y {ys.min() - win.y - tw.B - tw.T}..{ys.max() - win.y - tw.B - tw.T}")

        def setv(name, value, settle=0.3):
            vm.send(f"doc set {name} {value}", settle)
            st.vals["shell." + name] = value

        def press(box, dx=12, dy=8):
            s.point(win.x + tw.B + box.x + dx, win.y + tw.B + tw.T + box.y + dy)
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(0.4)

        # the document opens with nothing set: markers in place of the values
        m = vm.send("doc open /SVC.DD", 1.5)
        r = re.search(r"\[DOC\] window (\d+): /SVC.DD", vm.since(m))
        check(r is not None, "doc open /SVC.DD opens a window")
        wid = int(r.group(1)) if r else 1
        pos = windows(vm)
        win = tw.Win(wid, *pos[wid], COLS, ROWS, "SVC.DD")
        screen("unknown services (shell.x, shell.b, nope.*) show [no service NAME] in red, in place")
        base = live(vm)
        check(base[0] == 1, f"doc status: one bound document ({base})")

        # a service that appears is picked up: the marker gives way to the value
        before = live(vm)
        vm.send("doc set q 12345", 0.3)                       # control: a value no element shows
        a = live(vm)
        ctl = a[2] - before[2]
        check(a[1] == before[1], f"a value no element shows repaints nothing ({before[1]} -> {a[1]})")
        vm.send("doc set x 12345", 0.2)
        st.vals["shell.x"] = "12345"
        b = live(vm)
        e = named(d, "shell.x")
        check(b[1] == a[1] + 1, f"shell.x set: the VAL repaints within 200 ms, once ({a[1]} -> {b[1]})")
        check(b[2] - a[2] - ctl == e.w * e.h, f"the repaint composes the element's rectangle only: "
                                              f"{b[2] - a[2] - ctl} px, want {e.w * e.h}")
        screen("shell.x = 12345 shown in its box")

        # a longer value is cut to the box; nothing is laid out again
        setv("x", "abcdefghijklmnopqrstuvwxyz")
        screen("a value longer than the box is cut to its 12 characters, the layout is the same")
        setv("x", "hello")
        screen("a shorter value clears the rest of the box")

        # nothing changes for 3 s: nothing is repainted or composed
        a = live(vm)
        b = live(vm)
        c = live(vm)
        ctl = c[2] - b[2]                                     # the cost of one `doc status` and its answer
        time.sleep(3)
        d_ = live(vm)
        check(d_[1] == c[1], f"no change for 3 s: dd_repaints does not grow ({c[1]} -> {d_[1]})")
        # the answer's widget counters (a clock ticks) may gain a digit: a few glyph cells more of console text
        check(abs(d_[2] - c[2] - ctl) <= 4 * 128, f"no change for 3 s: composed_px does not grow "
                                   f"({d_[2] - c[2]} vs {ctl} for the same commands; {a[2]} {b[2]} {c[2]} {d_[2]})")

        # BAR: 0, 500, 1000, out of range, negative, not a number
        for text in ("0", "500", "1000", "5000", "-20", "abc", "250"):
            setv("b", text)
            screen(f"BAR {text!r}: level {level_of(text)}")
        # a value that clamps to the level shown repaints nothing
        setv("b", "1000")
        a = live(vm)
        setv("b", "99999")
        b2 = live(vm)
        check(b2[1] == a[1], f"1000 -> 99999 shows the same level, no repaint ({a[1]} -> {b2[1]})")
        setv("b", "700")

        # LIST: click selects, arrows move, the ends hold, it scrolls inside its rows
        lst = named(d, "shell.items")
        lx, ly = win.x + tw.B + lst.x + 20, win.y + tw.B + tw.T + lst.y

        def click_row(r):
            s.point(lx, ly + r * LIST_ROW + 4)
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(0.4)

        screen("LIST shell.items: four of ten rows, none selected")
        click_row(2)
        st.sel = 2
        screen("click on the third row selects it")
        click_row(2)
        screen("a second click on the selected row keeps it")
        for key, sel, top, label in [("down", 3, 0, "Down: row 3 (the last shown)"),
                                     ("down", 4, 1, "Down: row 4, the list scrolls by one"),
                                     ("up", 3, 1, "Up: row 3"),
                                     ("up", 2, 1, "Up: row 2"),
                                     ("up", 1, 1, "Up: row 1 (first shown)"),
                                     ("up", 0, 0, "Up: row 0, the list scrolls back"),
                                     ("up", 0, 0, "Up at the first row holds")]:
            vm.tap(key)
            time.sleep(0.4)
            st.sel, st.top = sel, top
            screen("LIST " + label)
        a = live(vm)
        vm.tap("up")
        time.sleep(0.4)
        b = live(vm)
        check(b[1] == a[1], f"Up at the first row repaints nothing ({a[1]} -> {b[1]})")
        setv("rows", "6")
        st.rows = 6
        for _ in range(5):
            vm.tap("down")
            time.sleep(0.25)
        st.sel, st.top = 5, 2
        screen("rows = 6: five Downs reach the last row (5), the list shows rows 2..5")
        a = live(vm)
        vm.tap("down")
        vm.tap("down")
        time.sleep(0.4)
        screen("Down at the last row holds")
        b = live(vm)
        check(b[1] == a[1], f"Down at the last row repaints nothing ({a[1]} -> {b[1]})")
        # the list got shorter under the selection: the selection is dropped
        setv("rows", "3")
        st.rows, st.sel, st.top = 3, -1, 0
        screen("rows = 3, below the selection: the selection is dropped, the list starts at row 0")
        setv("rows", "10")
        st.rows = 10
        screen("rows = 10 again: the rows are back")
        # a click below the rows (the buttons' line is outside the list)
        click_row(1)
        st.sel = 1
        s.point(lx + 300, ly + lst.h + 12 - 4)
        vm.button("left", True)
        vm.button("left", False)
        time.sleep(0.3)
        screen("a click outside the list changes nothing")

        # actions: the selected row is the argument; an argument of its own wins
        setv("picked", "none")
        press(button(d, "Pick"))
        st.vals["shell.picked"] = "1"
        screen("the Pick button passes the selected row (1) as its argument; the VAL follows")
        press(button(d, "Fixed"))
        st.vals["shell.picked"] = "fixed"
        screen("an action with its own argument keeps it (fixed)")
        setv("picked", "none")
        vm.tap("down")
        time.sleep(0.4)
        st.sel = 2
        vm.tap("ret")
        time.sleep(0.5)
        st.vals["shell.picked"] = "2"
        screen("Enter on the selected row (2) runs the first button's action")

        # an unknown action: one console line, nothing changes
        a = live(vm)
        mark = len(vm.output())
        press(button(d, "Bad"))
        time.sleep(0.2)
        check(vm.since(mark).count("[DOC] action not available yet: no.such") == 1,
              "a button with an unknown action prints one console line")
        screen("the unknown action changed nothing")
        b = live(vm)
        check(b[1] == a[1], f"the unknown action repaints nothing ({a[1]} -> {b[1]})")

        # a minimised window is not polled; when restored it shows the current values
        vm.send(f"window min {wid}", 0.5)
        win.minimized = True
        a = live(vm)
        setv("x", "while min")
        setv("b", "123")
        time.sleep(0.5)
        b = live(vm)
        check(b[1] == a[1], f"a minimised window is not polled and not repainted ({a[1]} -> {b[1]})")
        vm.send(f"window restore {wid}", 0.4)
        win.minimized = False
        screen("restored: the window shows the values set while it was minimised")
        c = live(vm)
        check(c[1] > b[1], f"restored: the poll repainted what changed ({b[1]} -> {c[1]})")

        # doc set: sixteen values, then it says so; names and values are bounded
        m = vm.send("doc set " + "n" * 41 + " v", 0.5)
        check("doc set: name too long" in vm.since(m), "a name over 40 characters is refused")
        m = vm.send("doc set v " + "z" * 64, 0.5)
        check("doc set: value too long" in vm.since(m), "a value over 63 characters is refused")
        m = vm.send("doc set", 0.5)
        check("usage: doc set <name> <value>" in vm.since(m), "doc set without a name prints the usage")
        m = vm.send("doc setx a b", 0.5)
        check("usage:" in vm.since(m) and "[DOC] shell.setx" not in vm.since(m), "doc setx is not doc set")
        used = {"x", "b", "q", "rows", "picked"}
        full = False
        for i in range(11):
            m = vm.send(f"doc set f{i} {i}", 0.3)
            if "all 16 shell values are in use" in vm.since(m):
                full = True
                break
            used.add(f"f{i}")
        check(len(used) == 16 and not full, f"sixteen different values fit ({len(used)})")
        m = vm.send("doc set one_too_many 1", 0.5)
        check("doc set: all 16 shell values are in use" in vm.since(m), "the seventeenth value says the table is full")
        setv("x", "again")
        screen("a value in a full table can still change and shows")

        # closing the window unbinds it
        vm.send(f"window close {wid}", 1.0)
        a = live(vm)
        check(a[0] == 0, f"after the window closes no document is bound ({a})")
        time.sleep(1.0)
        b = live(vm)
        check(b[1] == a[1], "an idle poll with no bound document repaints nothing")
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
