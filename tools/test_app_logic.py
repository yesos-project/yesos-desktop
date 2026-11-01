#!/usr/bin/env python3
"""
Logic in apps (Task 11): a document app with a MAIN.HQ next to its APP.DD runs that program in a
PMP cell with no window of its own. BT,"label",n in the document sends the cell the event
CELL_IN_ACTION | n; the cell's doc_set(name, value) sets the value that VAL and BAR elements of
that document show. A cell is hostile: every pointer and every string it sends is checked by hart 0.
Boots YesOS Desktop with a display, keyboard and tablet. Three boots:

1. The seeded COUNTER (no /APPS on the disk): the Add button increments, Reset zeroes, the window
   matches the model pixel for pixel; a second COUNTER with the one cell busy is refused with a
   message and opens nothing; closing the window stops the cell and frees it.
2. Hostile and odd apps on the disk:
   - ECHO: the cell reads the events exactly (0x40000000 | n, n up to 0x3FFFFFFF); a button with n
     over the limit is an error marker; a plain document app (OTHER) still opens while the cell
     is busy; an app that needs a cell is refused, with nothing half-opened;
   - NUMONLY: a numeric button with no cell does nothing but say so;
   - EVIL: pointers into the kernel, into the cell's code, wrapping around the address space, null,
     empty, unterminated or over 63 bytes are refused (-1) and reported once, the kernel stays up,
     a value that looks like markup is shown as plain text with no button, a name of a service or
     an action does nothing, and another document's VAL of the same name is not touched;
   - MULTI: a BAR driven by doc_set ("500", a non-number, a negative), open: to another page with
     the cell running (values kept, numeric button still reaches the cell); BADHQ: MAIN.HQ that does
     not compile; the Start menu comes back with the reason when the cell is busy;
   - OVER: the 17th name is refused with one console line, the old names still update;
   - FLOOD: a cell calling doc_set in a tight loop leaves the console answering and the repaints
     and composed pixels bounded by the 10 Hz poll;
   - FIN, STALE, BEE, FAULT: when the cell ends or faults the window stays with its values frozen;
     a later app on the same cell (a canvas app, or another document's) never writes into the
     older document, and closing the older window does not stop the newer app.
3. A MAIN.HQ that used to stop hart 0 while it compiled (a token nothing consumes, 3000 parentheses,
   66 locals): each ends in a compile error from the launcher and a console that still answers.
Non-zero exit status on failure.
"""
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core", "tools"))
import test_input as ti  # noqa: E402
import test_window as tw  # noqa: E402
import test_doldoc as td  # noqa: E402
import test_services as ts  # noqa: E402
import test_launcher as tl  # noqa: E402

failures = []
COLS, ROWS = 72, 24


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label, flush=True)
    if not cond:
        failures.append(label)
    return cond


def new_disk(tmpdir, tag):
    return tl.new_disk(tmpdir, tag)


# ---- the models ---------------------------------------------------------------------------------

def counter_doc():
    d = ts.SvcDoc()
    d.text("Counter: ")
    d.val("count", 8)
    d.nl()
    d.bt("Add", "")
    d.text(" ")
    d.bt("Reset", "")
    d.nl()
    d.text("The buttons send events to the program in MAIN.HQ, which runs in an isolated cell.")
    d.nl()
    return d


def val_doc(name, chars, prefix="V: ", extra=()):
    d = ts.SvcDoc()
    d.text(prefix)
    d.val(name, chars)
    d.nl()
    for n, c in extra:
        d.val(n, c)
        d.nl()
    return d


def shot(doc, vals, status):
    st = ts.State()
    st.vals = dict(vals)
    return ts.picture(doc.e, st, status)


def make_win(wid, pos, title, doc, vals, status):
    w = tw.Win(wid, pos[1], pos[2], COLS, ROWS, title)
    w.content = shot(doc, vals, status)
    return w


# ---- helpers ---------------------------------------------------------------------------------------

def win_id(out, name):
    m = re.search(rf"\[LAUNCHER\] {name} in window (\d+)", out)
    return int(m.group(1)) if m else -1


def press(r, win, doc, label, dx=12, dy=8, wait=0.5):
    b = ts.button(doc, label)
    r.click(win.x + tw.B + b.x + dx, win.y + tw.B + tw.T + b.y + dy, wait)


def cell_lines(out, tag):
    """The numbers a cell printed with kprintf("<tag><n> %d")."""
    return {int(n): int(v) for n, v in re.findall(rf"\[cell \d\] {tag}(\d+) (-?\d+)", out)}


# ---- programs ---------------------------------------------------------------------------------------

ECHO_MAIN = b"""U0 Main() {
    while (1) {
        I64 e = input();
        if (e != 0) { kprintf("EV %x\\n", e); }
        SleepMS(5);
    }
}
Main();
"""

N63 = "n" * 63
V63 = "v" * 63
N64 = "n" * 64
V64 = "v" * 64
MARKUP = '$$BT,\\"x\\",\\"sys.files\\"$$'                      # as it is written inside a HolyQ string
MARKUP_TEXT = '$$BT,"x","sys.files"$$'

EVIL_MAIN = f"""U0 Main() {{
    I64 p = "A";
    kprintf("P %x\\n", p);
    kprintf("R1 %d\\n", doc_set(0x80000000, "v"));
    kprintf("R2 %d\\n", doc_set("n", 0x80000000));
    kprintf("R3 %d\\n", doc_set(0xFFFFFFFFFFFFFFF0, "v"));
    kprintf("R4 %d\\n", doc_set("n", 0xFFFFFFFFFFFFFFFF));
    kprintf("R5 %d\\n", doc_set(p - 0x2000, "v"));
    kprintf("R6 %d\\n", doc_set("n", p - 0x2000));
    kprintf("R7 %d\\n", doc_set(0, "v"));
    kprintf("R8 %d\\n", doc_set("", "v"));
    kprintf("R9 %d\\n", doc_set("{N64}", "v"));
    kprintf("R10 %d\\n", doc_set("n", "{V64}"));
    kprintf("R11 %d\\n", doc_set("{N63}", "{V63}"));
    kprintf("R12 %d\\n", doc_set("shell.picked", "pwn"));
    kprintf("R13 %d\\n", doc_set("shell.pick", "5"));
    kprintf("R14 %d\\n", doc_set("audio.stop", "1"));
    kprintf("R15 %d\\n", doc_set("count", "{MARKUP}"));
    I64 hi = p - 0x1000 + 0x70000;
    I64 q = hi - 8;
    q[0] = 0x4141414141414141;
    kprintf("R16 %d\\n", doc_set(q, "v"));
    kprintf("R17 %d\\n", doc_set("n", q));
    kprintf("DONE\\n");
    while (1) {{ SleepMS(100); }}
}}
Main();
""".encode()

FLOOD_MAIN = b"""U0 Main() {
    while (1) {
        doc_set("count", "aaaa");
        doc_set("count", "bbbb");
    }
}
Main();
"""

FIN_MAIN = b"""U0 Main() { doc_set("count", "7"); }
Main();
"""

STALE_HQ = b"""U0 Main() {
    gfx_clear(0x00101010);
    gfx_present();
    doc_set("count", "HACK");
    while (1) { SleepMS(50); }
}
Main();
"""

BEE_MAIN = b"""U0 Main() {
    doc_set("count", "B");
    while (1) {
        I64 e = input();
        if (e == 0x40000001) { doc_set("count", "E"); }
        SleepMS(5);
    }
}
Main();
"""

FAULT_MAIN = b"""U0 Main() {
    doc_set("count", "5");
    I64 p = 0x80000000;
    kprintf("stolen: %x\\n", p[0]);
}
Main();
"""

MULTI_MAIN = b"""U0 Main() {
    doc_set("count", "zero");
    doc_set("lvl", "0");
    while (1) {
        I64 e = input();
        if (e == 0x40000001) { doc_set("count", "one"); doc_set("lvl", "500"); }
        if (e == 0x40000002) { doc_set("lvl", "abc"); }
        if (e == 0x40000003) { doc_set("lvl", "-5"); }
        if (e == 0x40000004) { doc_set("count", "four"); }
        SleepMS(5);
    }
}
Main();
"""

BADHQ_MAIN = b"""U0 Main() { nosuchfn(1); }
Main();
"""

OVER_NAMES = [f"k{i}" for i in range(17)]
OVER_MAIN = ("U0 Main() {\n" + "".join(f'    doc_set("{n}", "v{i}");\n' for i, n in enumerate(OVER_NAMES)) +
             '    doc_set("k0", "changed");\n    doc_set("k17", "x");\n    while (1) { SleepMS(100); }\n}\nMain();\n').encode()


def app_dd(title, body):
    return f'$$APP,"{title}",1$$'.encode() + body.encode()


FILES = {
    "APPS/ECHO/APP.DD": app_dd("Echo", '$$BT,"Zero",0$$ $$BT,"Max",1073741823$$ $$BT,"Seven",7$$ $$BT,"Over",1073741824$$\n'),
    "APPS/ECHO/MAIN.HQ": ECHO_MAIN,
    "APPS/OTHER/APP.DD": app_dd("Other", 'O: $$VAL,"count",40$$\n'),
    "APPS/NUMONLY/APP.DD": app_dd("Num", '$$BT,"Go",5$$\n'),
    "APPS/EVIL/APP.DD": app_dd("Evil", 'V: $$VAL,"count",40$$\n$$VAL,"shell.picked",10$$\n'),
    "APPS/EVIL/MAIN.HQ": EVIL_MAIN,
    "APPS/OVER/APP.DD": app_dd("Over", '$$VAL,"k0",10$$\n$$VAL,"k15",10$$\n$$VAL,"k16",10$$\n'),
    "APPS/OVER/MAIN.HQ": OVER_MAIN,
    "APPS/FLOOD/APP.DD": app_dd("Flood", 'V: $$VAL,"count",8$$\n'),
    "APPS/FLOOD/MAIN.HQ": FLOOD_MAIN,
    "APPS/FIN/APP.DD": app_dd("Fin", 'V: $$VAL,"count",8$$\n'),
    "APPS/FIN/MAIN.HQ": FIN_MAIN,
    "APPS/BEE/APP.DD": app_dd("Bee", 'V: $$VAL,"count",8$$\n$$BT,"Go",1$$\n'),
    "APPS/BEE/MAIN.HQ": BEE_MAIN,
    "APPS/FAULT/APP.DD": app_dd("Fault", 'V: $$VAL,"count",8$$\n'),
    "APPS/FAULT/MAIN.HQ": FAULT_MAIN,
    "APPS/MULTI/APP.DD": app_dd("Multi", 'V: $$VAL,"count",8$$\n$$BAR,"lvl",200$$\n$$BT,"A",1$$ $$BT,"B",2$$ $$BT,"C",3$$ $$BT,"Next","open:P2.DD"$$\n'),
    "APPS/MULTI/P2.DD": b'P2: $$VAL,"count",8$$\n$$BT,"Hit",4$$\n',
    "APPS/MULTI/MAIN.HQ": MULTI_MAIN,
    "APPS/BADHQ/APP.DD": app_dd("Bad", "x\n"),
    "APPS/BADHQ/MAIN.HQ": BADHQ_MAIN,
    "STALE.HQ": STALE_HQ,
}

MENU_APPS = [("BADHQ", "Bad", 1), ("BEE", "Bee", 1), ("ECHO", "Echo", 1), ("EVIL", "Evil", 1), ("FAULT", "Fault", 1),
             ("FIN", "Fin", 1), ("FLOOD", "Flood", 1), ("MULTI", "Multi", 1), ("NUMONLY", "Num", 1), ("OTHER", "Other", 1),
             ("OVER", "Over", 1)]
BUSY = "this app needs a cell and cannot get one: all cells are busy"

FREE = "No app is running. 1 cell(s) available."


def idle_live(vm, secs=3.0):
    """(repaints, composed pixels, seconds between the two readings) with nothing else typed."""
    a = ts.live(vm)
    t0 = time.time()
    time.sleep(secs)
    b = ts.live(vm)
    return b[1] - a[1], b[2] - a[2], time.time() - t0


# ---- boot 1: the seeded COUNTER -------------------------------------------------------------------

def boot_counter(tmpdir):
    r = tl.Rig(tmpdir, "counter", new_disk(tmpdir, "counter"))
    vm = r.vm
    try:
        if not r.ok:
            return
        d = counter_doc()
        status = "/APPS/COUNTER/APP.DD"
        got = vm.send("apps run COUNTER", 2.5)
        out = vm.since(got)
        wid = win_id(out, "COUNTER")
        check(wid > 0 and "COUNTER started on cell hart 3" in out, "apps run COUNTER starts MAIN.HQ on cell hart 3 and opens the document")
        pos = tl.windows(vm).get(wid)
        check(pos is not None and pos[0] == "Counter", f"the window is titled by the APP line ({pos})")
        if not pos:
            return
        win = make_win(wid, pos, "Counter", d, {"count": "0"}, status)
        r.screen([r.con, win], wid, "COUNTER opens showing 0, the value its cell set")
        got = vm.since(vm.send("app", 1.5))
        check(f"cell 3: COUNTER, the logic of window {wid}" in got, "app lists the cell as the logic of the document's window")

        # the model: Add increments, Reset zeroes
        n = 0
        for _ in range(3):
            press(r, win, d, "Add")
            n += 1
        win.content = shot(d, {"count": str(n)}, status)
        r.screen([r.con, win], wid, "three presses of Add: the window shows 3")
        for _ in range(8):
            press(r, win, d, "Add", wait=0.35)
            n += 1
        win.content = shot(d, {"count": str(n)}, status)
        r.screen([r.con, win], wid, "eleven presses: two digits")
        press(r, win, d, "Reset")
        win.content = shot(d, {"count": "0"}, status)
        r.screen([r.con, win], wid, "Reset: the window shows 0")

        # a second app that needs a cell: refused, nothing half-opened
        before = tl.ids(vm)
        got = vm.since(vm.send("apps run COUNTER", 2))
        check("[LAUNCHER] cannot run COUNTER: this app needs a cell and cannot get one: all cells are busy" in got,
              "a second COUNTER with the one cell busy says so")
        check(tl.ids(vm) == before, "and opens no window")
        # a plain document app still opens while the cell is busy
        got = vm.since(vm.send("apps run ABOUT", 2))
        aid = win_id(got, "ABOUT")
        check(aid > 0 and len(tl.ids(vm)) == len(before) + 1, "a plain document app (About) opens while the cell is busy")
        vm.send(f"window close {aid}", 1)

        # closing the window stops the cell and frees it
        m = vm.send(f"window close {wid}", 1.5)
        got = vm.since(m)
        check("COUNTER stopped: stopped by the user" in got, "closing the window stops the cell")
        got = vm.since(vm.send("app", 1.5))
        check(FREE in got, "the cell is free again")
        got = vm.since(vm.send("apps run COUNTER", 2.5))
        wid = win_id(got, "COUNTER")
        pos = tl.windows(vm).get(wid)
        win = make_win(wid, pos, "Counter", d, {"count": "0"}, status)
        r.screen([r.con, win], wid, "COUNTER runs again from 0 on the freed cell")
        vm.send(f"window close {wid}", 1)
        out = vm.output()
        check("FATAL" not in out and "RISC-V EXCEPTION" not in out, "boot 1: no kernel faults")
    finally:
        r.stop()


# ---- boot 2: hostile and odd apps ----------------------------------------------------------------

def run_doc(vm, name, wait=2.0):
    out = vm.since(vm.send(f"apps run {name}", wait))
    return win_id(out, name), out


def boot_hostile(tmpdir):
    r = tl.Rig(tmpdir, "hostile", new_disk(tmpdir, "hostile"), FILES)
    vm = r.vm
    try:
        if not r.ok:
            return
        # ---- ECHO: exact events, bounds, the busy cell ------------------------------------------
        eid, out = run_doc(vm, "ECHO")
        check(eid > 0, "ECHO starts")
        pos = tl.windows(vm)[eid]
        ed = td.Doc()
        for label in ("Zero", "Max", "Seven"):
            ed.bt(label, "")
            ed.text(" ")
        ed.bad("BT,\"Over\",1073741824")
        ed.nl()
        win = tw.Win(eid, pos[1], pos[2], COLS, ROWS, "Echo")
        # buttons are read from the real layout: compute their boxes with the model's layout
        td.layout(ed.e, COLS * 8)
        m = len(vm.output())
        for e in [e for e in ed.e if e.kind == "BUTTON"]:
            r.click(win.x + tw.B + e.x + 4, win.y + tw.B + tw.T + e.y + 4, 0.5)
        got = vm.since(m)
        evs = [int(x, 16) for x in re.findall(r"EV ([0-9a-fA-F]+)", got)]
        check(evs == [0x40000000, 0x7FFFFFFF, 0x40000007],
              f"the cell reads exactly CELL_IN_ACTION | n for n = 0, 0x3FFFFFFF and 7 ({[hex(e) for e in evs]})")
        err = [e for e in ed.e if e.kind == "ERROR"]
        win.content = td.picture(ed.e, 0, "/APPS/ECHO/APP.DD")[0]
        r.screen([r.con, win], eid, "ECHO: the fourth button (n = 0x40000000) is an error marker, not a button")
        m = len(vm.output())
        if err:
            r.click(win.x + tw.B + err[0].x + 4, win.y + tw.B + tw.T + err[0].y + 4, 0.5)
        check("EV" not in vm.since(m), "a click on the error marker sends nothing")

        base_repaints, base_px, _ = idle_live(vm)

        # the Start menu with the cell busy: the menu comes back with the reason in its status line
        r.start()
        mid = max(tl.windows(vm))
        mw, md = tl.menu(MENU_APPS, mid)
        r.click_entry(mw, md, "app:FLOOD")
        w = tl.windows(vm)
        nid = max(w)
        check(sorted(w) == [0, eid, nid] and w[nid][0] == tl.MENU_TITLE, f"choosing an app that needs the busy cell reopens the menu ({w})")
        mw2 = tw.Win(nid, 0, tl.H - tw.TASKBAR_H - (2 * tw.B + tw.T + mw.rows * 16), 64, mw.rows, tl.MENU_TITLE)
        mw2.content = td.picture(md.e, 0, BUSY, 64, mw.rows)[0]
        epos2 = w[eid]
        ewin2 = tw.Win(eid, epos2[1], epos2[2], COLS, ROWS, "Echo")
        ewin2.content = td.picture(ed.e, 0, "/APPS/ECHO/APP.DD")[0]
        r.screen([r.con, ewin2, mw2], nid, "the menu is back, wide enough, with the reason in its status line (pixel for pixel)")
        vm.tap("esc")
        time.sleep(0.5)
        check(tl.ids(vm) == [0, eid], "Escape closes it; nothing else opened")

        n0 = tl.ids(vm)
        got = vm.since(vm.send("apps run FLOOD", 2))
        check("[LAUNCHER] cannot run FLOOD: this app needs a cell and cannot get one: all cells are busy" in got and tl.ids(vm) == n0,
              "an app that needs a cell is refused while the cell is busy, and its document does not open")
        oid, out = run_doc(vm, "OTHER")
        check(oid > 0 and len(tl.ids(vm)) == len(n0) + 1, "a plain document app opens while the cell is busy")
        vm.send(f"window close {oid}", 1)
        got = vm.since(vm.send(f"window close {eid}", 1.5))
        check("ECHO stopped: stopped by the user" in got, "closing ECHO's window stops its cell")
        check(FREE in vm.since(vm.send("app", 1.5)), "and frees it")

        # ---- NUMONLY: a numeric button with no cell -----------------------------------------------
        nid, out = run_doc(vm, "NUMONLY")
        pos = tl.windows(vm)[nid]
        nd = td.Doc()
        nd.bt("Go", "")
        nd.nl()
        win = tw.Win(nid, pos[1], pos[2], COLS, ROWS, "Num")
        td.layout(nd.e, COLS * 8)
        b = nd.e[0]
        m = len(vm.output())
        r.click(win.x + tw.B + b.x + 4, win.y + tw.B + tw.T + b.y + 4, 0.6)
        check("[APP] button 5: no app is running for this document" in vm.since(m), "a numeric button with no cell says so on the console")
        win.content = td.picture(nd.e, 0, "no app is running for button 5")[0]
        r.screen([r.con, win], nid, "and in the window's status line; nothing else changes")
        vm.send(f"window close {nid}", 1)

        # ---- EVIL ------------------------------------------------------------------------------
        cellinfo = vm.since(vm.send("cell", 1.5))
        ds = re.search(r"data 0x([0-9A-Fa-f]+)", cellinfo)
        data_start = int(ds.group(1), 16) if ds else 0
        eid, out = run_doc(vm, "EVIL", 3.0)
        vm.wait_for("DONE", 5)
        out = vm.output()
        p = re.search(r"\[cell 3\] P ([0-9a-fA-F]+)", out)
        check(p is not None and int(p.group(1), 16) == data_start + 0x1000,
              f"the first string of the program is at the start of the cell's string pool (0x{int(p.group(1), 16) if p else 0:x}, data 0x{data_start:x})")
        res = cell_lines(out, "R")
        want = {i: -1 for i in range(1, 11)}
        want.update({11: 0, 12: 0, 13: 0, 14: 0, 15: 0, 16: -1, 17: -1})
        for i in range(1, 18):
            what = {1: "name in the kernel", 2: "value in the kernel", 3: "name wrapping around the address space",
                    4: "value at the last address", 5: "name in the cell's code", 6: "value in the cell's code",
                    7: "null name", 8: "empty name", 9: "name of 64 bytes", 10: "value of 64 bytes",
                    11: "name and value of 63 bytes", 12: "name shell.picked", 13: "name shell.pick",
                    14: "name audio.stop", 15: "markup as a value",
                    16: "name filling the arena's last 8 bytes, no NUL before the end", 17: "value the same"}[i]
            check(res.get(i) == want[i], f"doc_set: {what} -> {want[i]} (got {res.get(i)})")
        check(out.count("<rejected doc_set") == 1, f"a cell's refused calls are reported once ({out.count('<rejected doc_set')} lines)")
        check("RISC-V EXCEPTION" not in out and "FATAL" not in out, "the kernel stays up")
        got = vm.since(vm.send("svc get shell.picked", 1.5))
        check("no such service" in got, "doc_set(\"shell.picked\") did not set the service's value")
        got = vm.since(vm.send("svc act shell.pick x", 1.0))
        got = vm.since(vm.send("svc get shell.picked", 1.5))
        check('"x"' in got, "the service itself still works")

        edoc = val_doc("count", 40, extra=[("shell.picked", 10)])
        evals = {"count": MARKUP_TEXT, "shell.picked": "pwn"}
        epos = tl.windows(vm)[eid]
        ewin = make_win(eid, epos, "Evil", edoc, evals, "/APPS/EVIL/APP.DD")
        # the same name in another document is not touched
        oid, o = run_doc(vm, "OTHER", 2.0)
        opos = tl.windows(vm)[oid]
        odoc = val_doc("count", 40, prefix="O: ")
        owin = make_win(oid, opos, "Other", odoc, {}, "/APPS/OTHER/APP.DD")
        r.screen([r.con, ewin, owin], oid, "EVIL shows its values (markup as plain text, no button); OTHER's VAL of the same name shows [no service count]")
        n1 = tl.ids(vm)
        vm.send("", 0.1)
        e = ts.named(edoc, "count")
        r.click(ewin.x + tw.B + e.x + 40, ewin.y + tw.B + tw.T + e.y + 8, 0.7)
        check(len(tl.ids(vm)) == len(n1), "a click on the markup text opens nothing: no button, no action")
        vm.send(f"window close {oid}", 1)
        vm.send(f"window close {eid}", 1.5)
        check(FREE in vm.since(vm.send("app", 1.5)), "EVIL's window closed: the cell is free")

        # ---- OVER ---------------------------------------------------------------------------------
        m = len(vm.output())
        vid, out = run_doc(vm, "OVER", 3.0)
        got = vm.since(m)
        check(got.count("the app's 16 values are all in use") == 1, f"the 17th name is refused with one console line ({got.count('are all in use')})")
        odoc = ts.SvcDoc()
        for n in ("k0", "k15", "k16"):
            odoc.val(n, 10)
            odoc.nl()
        opos = tl.windows(vm)[vid]
        owin = make_win(vid, opos, "Over", odoc, {"k0": "changed", "k15": "v15"}, "/APPS/OVER/APP.DD")
        r.screen([r.con, owin], vid, "an existing name still updates when the table is full; the refused name stays [no service]")
        vm.send(f"window close {vid}", 1.5)

        # ---- BADHQ: a MAIN.HQ that does not compile -----------------------------------------------
        n0 = tl.ids(vm)
        got = vm.since(vm.send("apps run BADHQ", 2))
        check("[LAUNCHER] cannot run BADHQ: MAIN.HQ did not compile: " in got and tl.ids(vm) == n0,
              "a MAIN.HQ that does not compile says so, and nothing opens")

        # ---- MULTI: a BAR driven by doc_set, and open: to another page with the cell running ----------
        mdoc = ts.SvcDoc()
        mdoc.text("V: ")
        mdoc.val("count", 8)
        mdoc.nl()
        mdoc.bar("lvl", 200)
        mdoc.nl()
        for lab in ("A", "B", "C", "Next"):
            mdoc.bt(lab, "")
            mdoc.text(" ")
        mdoc.nl()
        mid_, out = run_doc(vm, "MULTI", 2.5)
        mpos = tl.windows(vm)[mid_]
        mst = "/APPS/MULTI/APP.DD"
        vals = {"count": "zero", "lvl": "0"}
        mwin = make_win(mid_, mpos, "Multi", mdoc, vals, mst)
        r.screen([r.con, mwin], mid_, "MULTI: the BAR at 0 and the VAL set by the cell")
        for lab, upd, what in (("A", {"count": "one", "lvl": "500"}, "a BAR set to \"500\" is half full"),
                               ("B", {"lvl": "abc"}, "a BAR set to a non-number (\"abc\") is empty"),
                               ("A", {"lvl": "500"}, "the BAR full again to half"),
                               ("C", {"lvl": "-5"}, "a BAR set to a negative (\"-5\") is empty")):
            vals.update(upd)
            press(r, mwin, mdoc, lab)
            mwin.content = shot(mdoc, vals, mst)
            r.screen([r.con, mwin], mid_, what)
        press(r, mwin, mdoc, "A")
        vals.update({"lvl": "500"})
        # open: another page of the app with its cell running: the values are still there
        press(r, mwin, mdoc, "Next", wait=0.8)
        d2 = ts.SvcDoc()
        d2.text("P2: ")
        d2.val("count", 8)
        d2.nl()
        d2.bt("Hit", "")
        d2.nl()
        mwin.title = "P2.DD"
        mwin.content = shot(d2, vals, "/APPS/MULTI/P2.DD")
        r.screen([r.con, mwin], mid_, "open:P2.DD with the cell running: the page shows the cell's value (one)")
        press(r, mwin, d2, "Hit")
        vals["count"] = "four"
        mwin.content = shot(d2, vals, "/APPS/MULTI/P2.DD")
        r.screen([r.con, mwin], mid_, "a numeric button on the second page still reaches the cell (count = four)")
        vm.send(f"window close {mid_}", 1.5)
        check(FREE in vm.since(vm.send("app", 1.5)), "MULTI closed: the cell is free")

        # ---- FLOOD --------------------------------------------------------------------------------
        fid, out = run_doc(vm, "FLOOD", 2.0)
        fdoc = val_doc("count", 8)
        td.layout(fdoc.e, COLS * 8)
        box = ts.named(fdoc, "count")
        lat = []
        for _ in range(5):
            mk = len(vm.output())
            t0 = time.time()
            vm.p.stdin.write(b"uptime\r")
            vm.p.stdin.flush()
            while "Uptime" not in vm.output()[mk:] and time.time() - t0 < 5:
                time.sleep(0.005)
            lat.append(time.time() - t0)
            time.sleep(0.31)
        check(max(lat) < 0.3, f"the console answers within 0.3 s while a cell calls doc_set in a tight loop ({', '.join(f'{v:.3f}' for v in sorted(lat))} s)")
        reps, px, wall = idle_live(vm)
        polls = int(wall * 10) + 3                       # the poll runs every 100 ms: at most this many in the interval
        check(5 <= reps <= polls, f"repaints are the poll's, not the cell's: {reps} in {wall:.1f} s (at most {polls} at 10 Hz)")
        extra = px - base_px
        check(extra <= polls * box.w * box.h,
              f"composed pixels stay bounded by the poll: {extra} beyond the idle cost, at most {polls * box.w * box.h}")
        vm.send(f"window close {fid}", 1.5)

        # ---- FIN, STALE, BEE, FAULT ------------------------------------------------------------------
        fdoc = val_doc("count", 8)
        gid, out = run_doc(vm, "FIN", 2.5)
        check("FIN (logic of window" in out or "FIN (logic of window" in vm.output(), "FIN's cell ended: the console says its values are frozen")
        gpos = tl.windows(vm)[gid]
        gwin = make_win(gid, gpos, "Fin", fdoc, {"count": "7"}, "app finished: values frozen")
        r.screen([r.con, gwin], gid, "the window stays open with the last value, and says the app finished")
        m = vm.send("app run /STALE.HQ", 2.5)
        sout = vm.since(m)
        sm = re.search(r"\[APP\] STALE.HQ running in window (\d+)", sout)
        sid = int(sm.group(1)) if sm else -1
        check(sm is not None, "a canvas app starts on the same cell")
        time.sleep(0.6)
        gwin = make_win(gid, tl.windows(vm)[gid], "Fin", fdoc, {"count": "7"}, "app finished: values frozen")
        vm.send(f"window close {sid}", 1.5)
        gwin = make_win(gid, tl.windows(vm)[gid], "Fin", fdoc, {"count": "7"}, "app finished: values frozen")
        r.screen([r.con, gwin], gid, "the canvas app on the same cell (it called doc_set) cannot write into the older document: it still shows 7")

        bid, out = run_doc(vm, "BEE", 2.5)
        bpos = tl.windows(vm)[bid]
        bdoc = val_doc("count", 8, extra=[])
        bdoc.bt("Go", "")
        bdoc.nl()
        bwin = make_win(bid, bpos, "Bee", bdoc, {"count": "B"}, "/APPS/BEE/APP.DD")
        gwin = make_win(gid, tl.windows(vm)[gid], "Fin", fdoc, {"count": "7"}, "app finished: values frozen")
        order = sorted([gwin, bwin], key=lambda w: w.id)
        r.screen([r.con] + order, bid, "BEE on the reused cell shows B; FIN's window still shows 7")
        # close the older window: the newer app must keep running
        m = vm.send(f"window close {gid}", 1.5)
        got = vm.since(m)
        check("stopped" not in got, "closing the older document does not stop the newer app")
        check(f"cell 3: BEE, the logic of window {bid}" in vm.since(vm.send("app", 1.5)), "BEE is still running")
        bwin = make_win(bid, tl.windows(vm)[bid], "Bee", bdoc, {"count": "B"}, "/APPS/BEE/APP.DD")
        press(r, bwin, bdoc, "Go")
        bwin.content = shot(bdoc, {"count": "E"}, "/APPS/BEE/APP.DD")
        r.screen([r.con, bwin], bid, "BEE still answers its button")
        vm.send(f"window close {bid}", 1.5)

        xid, out = run_doc(vm, "FAULT", 3.0)
        got = vm.output()
        check("stopped: hardware fault" in got and "stolen:" not in got, "FAULT's cell is stopped by the PMP")
        xpos = tl.windows(vm)[xid]
        xwin = make_win(xid, xpos, "Fault", val_doc("count", 8), {"count": "5"}, "app fault: values frozen")
        r.screen([r.con, xwin], xid, "its window stays with the value it set and says so")
        vm.send(f"window close {xid}", 1.5)
        check(FREE in vm.since(vm.send("app", 1.5)), "the cell is free after all of this")
        out = vm.output()
        check("RISC-V EXCEPTION" not in out and "FATAL" not in out, "boot 2: no kernel faults")
    finally:
        r.stop()


# ---- boot 3: MAIN.HQ that used to stop hart 0 while it compiled -----------------------------------

STOPPERS = {
    "HANG": (b"U0 Main() { ) }\nMain();\n", "syntax error"),
    "DEEP": (b"U0 Main() { I64 x = " + b"(" * 3000 + b"1" + b")" * 3000 + b"; }\nMain();\n", "nested too deeply"),
    "WILD": (b"U0 Main() {\n" + b"".join(b"I64 a%d;\n" % i for i in range(64)) + b"I64 zzzzzzzz;\nI64 q;\n}\nMain();\n", "too many locals"),
}


def boot_compile(tmpdir):
    files = {}
    for name, (src, _) in STOPPERS.items():
        files[f"APPS/{name}/APP.DD"] = app_dd(name, "x\n")
        files[f"APPS/{name}/MAIN.HQ"] = src
    r = tl.Rig(tmpdir, "stoppers", new_disk(tmpdir, "stoppers"), files)
    try:
        vm = r.vm
        check(vm.wait_for("YesOS [", 90), "boot 3: system boots")
        for name, (_, words) in STOPPERS.items():
            m = vm.send(f"apps run {name}", 0)
            got = vm.wait_for(f"[LAUNCHER] cannot run {name}: MAIN.HQ did not compile: ", 15, m)
            time.sleep(0.5)
            check(got and words in vm.since(m), f"{name}: MAIN.HQ refused with a compile error ({words})")
            check(FREE in vm.since(vm.send("app", 1.5)), f"{name}: the console answers, the cell is free")
        out = vm.output()
        check("RISC-V EXCEPTION" not in out and "FATAL" not in out, "boot 3: no kernel faults")
    finally:
        r.stop()


def main():
    tmpdir = tempfile.mkdtemp(prefix="yesos_logic_")
    tl.use_clean_disk(tmpdir)
    try:
        boot_counter(tmpdir)
        boot_hostile(tmpdir)
        boot_compile(tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    allf = failures + [f for f in tl.failures if f not in failures] + [f for f in td.failures if f not in failures]
    print()
    if allf:
        print(f"{len(allf)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
