#!/usr/bin/env python3
"""
Applications and the Start menu (Task 8): boots YesOS Desktop with a display,
keyboard and tablet and checks that an application is a folder in /APPS.
Four boots:

1. /APPS on the disk holds good apps (a plain title, a hostile title, a title
   over 31 characters, an unknown sprite number, no sprite), a user's own ABOUT
   (never overwritten by the defaults), and four things that are not apps: a
   folder with no APP.DD, an APP.DD with no APP line, a plain file, a folder
   whose name has `$$` in it. Each is skipped with exactly one console line at
   boot, the good ones are listed (`apps`), and the menu opened with a click on
   Start is compared pixel for pixel with the menu computed here from the rules
   in include/launcher.h (built-ins first, then the apps by folder name, a label
   with '$' or '"' shown with '?', cut to 31 characters). A folder written while
   the system runs is in the menu the next time it opens: no rebuild. Start
   again and Escape close the menu; choosing an entry closes it and opens the
   app (open: links resolve in the app's own folder), the console (restored if
   minimised) or the file browser. `apps run`, `svc act app:NAME` and the menu
   refuse a name with '/' or '..' or that is not an app, with a console line.
   With every window in use the menu does not open and says so; with seven plus
   the menu, choosing an entry still opens the app.
2. A disk with no /APPS: the default About app is written, listed and opens.
3. 35 valid apps: the first 32 by name are listed, the console says three were
   left out, the menu is cut to the work area and scrolls.
4. A disk with no RedSea volume: no crash, the menu has the two built-ins.

Non-zero exit status on failure.
"""
import contextlib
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
failures = []
W, H = 1280, 720
LAUNCHER_MAX = 32
ROW_H = 20                                       # a button's height: a row of the menu
WHEEL_NOTCH = 54                                              # dd_window.c DD_WHEEL_STEP: 3 * DD_LINE_STEP (18)
FIT_ROWS = (H - tw.TOP - tw.STRIP - 2 * tw.B - tw.T - 32) // 16     # the most rows a window can have
SPRITES = {1: "counter", 2: "torus", 7: "terminal", 8: "files", 9: "audio", 10: "system", 11: "clock", 12: "logo",
           13: "generic", 14: "info"}
BUILTINS = [("terminal", "Console", "sys.console"), ("files", "Files", "sys.files")]
MENU_TITLE = "Applications"


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label, flush=True)
    if not cond:
        failures.append(label)
    return cond


def compare(got, want, label):
    if got.shape != want.shape:
        check(False, f"{label}: screenshot {got.shape[1]}x{got.shape[0]}, expected {want.shape[1]}x{want.shape[0]}")
        return
    bad = int(np.any(got != want, axis=2).sum())
    check(bad == 0, f"{label}: {bad} pixel(s) differ")


# ---- the model ---------------------------------------------------------------------------------

def label_of(title):
    """What the menu shows of an APP title: cut to 31, '$' and '"' and non-printables as '?'."""
    return "".join("?" if (ord(c) < 32 or ord(c) > 126 or c in '$"') else c for c in title)[:31]


def menu(apps, wid, scroll=0):
    """The menu window for apps [(folder, label, sprite number)] sorted by folder, and its document."""
    d = td.Doc()
    rows = list(BUILTINS) + [(SPRITES.get(spr, "generic"), label, "app:" + folder) for folder, label, spr in apps]
    for sprite, label, action in rows:
        d.sp(sprite, 16, 16)
        d.bt(label, action)
        d.nl()
    wide = max(len(r[1]) for r in rows)
    cols = max(16, 3 + wide + 2 + 1)
    nrows = min(FIT_ROWS, max(3, (len(rows) * ROW_H + 15) // 16 + 1))
    h = 2 * tw.B + tw.T + nrows * 16
    win = tw.Win(wid, 0, tw.TOP, cols, nrows, MENU_TITLE)     # just below the top bar, at the left
    win.content = td.picture(d.e, scroll, MENU_TITLE, cols, nrows)[0]
    td.layout(d.e, cols * 8)
    return win, d


def entry_for(d, action):
    return next(e for e in d.e if e.kind == "BUTTON" and e.action == action)


def doc_of(*items):
    """A document from ('t', text) / ('n',) / ('b', label, action) items."""
    d = td.Doc()
    for it in items:
        if it[0] == "t":
            d.text(it[1])
        elif it[0] == "n":
            d.nl()
        else:
            d.bt(it[1], it[2])
    return d


# ---- the VM ------------------------------------------------------------------------------------

class Rig:
    def __init__(self, tmpdir, tag, disk, files=None):
        self.shot = os.path.join(tmpdir, f"shot_{tag}.ppm")
        qmp = os.path.join(tmpdir, f"qmp_{tag}.sock")
        for name, data in (files or {}).items():
            if not redsea_injector.inject_bytes(disk, data, name):
                check(False, f"{name} put on the disk")
        self.vm = ti.InputYesOS(disk, 40000 + (os.getpid() + len(tag) * 13 + sum(map(ord, tag))) % 20000, qmp)
        self.ok = self.vm.wait_for("YesOS [", 90)
        check(self.ok, f"{tag}: system boots with a display, keyboard and tablet")
        self.s = tw.Session(self.vm)
        self.s.point(1000, 600)
        self.con = tw.Win(0, tw.CON_X, tw.CON_Y, tw.COLS, tw.ROWS, tw.TITLE, closable=False)

    def screen(self, wins, focus, label):
        self.s.clear_terminal()
        self.con.content = self.s.client()
        compare(self.vm.screendump(self.shot), tw.compose(W, H, wins, focus, self.s.ptr), label)

    def click(self, x, y, wait=0.7):
        self.s.point(x, y)
        self.vm.button("left", True)
        self.vm.button("left", False)
        time.sleep(wait)
        self.s.point(1000, 600)

    def start(self):
        self.click(*tw.YESOS_BTN)                                  # the YesOS button of the top bar

    def click_entry(self, win, d, action, scroll=0):
        e = entry_for(d, action)
        self.click(win.x + tw.B + e.x + 4, win.y + tw.B + tw.T + e.y - scroll + 4)

    def says(self, cmd, text, label, wait=1.5):
        m = self.vm.send(cmd, wait)
        got = self.vm.since(m)
        check(text in got, f"{label} ({text!r})")
        return got

    def stop(self):
        self.vm.stop()


def windows(vm):
    m = vm.send("window list", 1.5)
    return {int(i): (t, int(x), int(y), f, mn) for i, t, x, y, f, mn in
            re.findall(r"  (\d+): \"(.*?)\" at (\d+),(\d+), \d+x\d+ pixels, \d+x\d+ characters(, focused)?(?:, top)?(, minimized)?",
                       vm.since(m))}


def ids(vm):
    return sorted(windows(vm))


def use_clean_disk(tmpdir):
    """`make run` seeds /APPS on yesos_disk.img, so the tests format their own."""
    path = os.path.join(tmpdir, "clean.img")
    with open(os.devnull, "w") as null, contextlib.redirect_stdout(null):
        redsea_injector.format_disk(path, total_mb=64)
    harness.SRC_DISK = path


def new_disk(tmpdir, tag, src=None):
    disk = os.path.join(tmpdir, f"disk_{tag}.img")
    shutil.copyfile(src or harness.SRC_DISK, disk)
    return disk


# ---- boot 1: apps, bad apps, the menu ---------------------------------------------------------------

HOSTILE = 'x$$BT,y,sys.files$$'                  # the tag ends at the first $$: not a valid APP line for dd_parse either
EDGE_TITLE = "ABCDEFGHIJ" * 3 + "K"               # 31 characters: the longest title
LONG_TITLE = "ABCDEFGHIJ" * 4                      # 40: not valid


def boot_apps(tmpdir):
    good = [("$$APP,\"Good App\",7$$\nGood app body\n$$BT,\"More\",\"open:MORE.DD\"$$\n", "GOOD"),]
    files = {
        "APPS/ABOUT/APP.DD": b'$$APP,"My About",2$$\nThe user wrote this one.\n',
        "APPS/GOOD/APP.DD": good[0][0].encode(),
        "APPS/GOOD/MORE.DD": b"More of Good\n",
        "APPS/HOSTILE/APP.DD": f'$$APP,"{HOSTILE}",1$$\nbody\n'.encode(),
        "APPS/LONGT/APP.DD": f'$$APP,"{LONG_TITLE}",9$$\nbody\n'.encode(),
        "APPS/JUNKX/APP.DD": b'$$APP,"T",x$$\nbody\n',
        "APPS/JUNKT/APP.DD": b'$$APP,"T" junk$$\nbody\n',
        "APPS/EDGE/APP.DD": f'$$APP,"{EDGE_TITLE}",9$$\nbody\n'.encode(),
        "APPS/FILTER/APP.DD": b'$$APP,"Cost $5",8$$\nbody\n',
        "APPS/TOOL.HQ": b"a HolyQ program, not an app\n",
        "APPS/NOSPR/APP.DD": b'$$APP,"No Sprite"$$\nbody\n',
        "APPS/ODD/APP.DD": b'$$APP,"Odd Sprite",99$$\nbody\n',
        "APPS/NOAPP/NOTES.TXT": b"a folder with no APP.DD\n",
        "APPS/NOLINE/APP.DD": b"Just text, no APP line\n",
        "APPS/STRAY.TXT": b"a plain file in /APPS\n",
        "APPS/BAD$$NAME/APP.DD": b'$$APP,"Bad Name",1$$\nbody\n',
        "X.DD": b"outside\n",
    }
    apps = [("ABOUT", "My About", 2), ("EDGE", EDGE_TITLE, 9), ("FILTER", label_of("Cost $5"), 8), ("GOOD", "Good App", 7),
            ("NOSPR", "No Sprite", 0), ("ODD", "Odd Sprite", 99)]
    assert label_of("Cost $5") == "Cost ?5" and len(EDGE_TITLE) == 31
    r = Rig(tmpdir, "apps", new_disk(tmpdir, "apps"), files)
    vm = r.vm
    try:
        if not r.ok:
            return
        boot = vm.output()
        for line in ("[LAUNCHER] skipped NOAPP: no APP.DD",
                     "[LAUNCHER] skipped NOLINE: no valid APP line in APP.DD",
                     "[LAUNCHER] skipped STRAY.TXT: not a folder",
                     "[LAUNCHER] skipped BAD$$NAME: unsafe name",
                     "[LAUNCHER] skipped HOSTILE: no valid APP line in APP.DD",
                     "[LAUNCHER] skipped LONGT: no valid APP line in APP.DD",
                     "[LAUNCHER] skipped JUNKX: no valid APP line in APP.DD",
                     "[LAUNCHER] skipped JUNKT: no valid APP line in APP.DD"):
            check(boot.count(line) == 1, f"boot: exactly one console line {line!r} ({boot.count(line)})")
        check("skipped ABOUT" not in boot and "skipped GOOD" not in boot and "skipped NOSPR" not in boot and "skipped EDGE" not in boot,
              "boot: the good apps are not reported (no sprite is fine)")
        check("skipped TOOL.HQ" not in boot and "skipped HELLO.HQ" not in boot,
              "boot: plain .HQ files in /APPS (one on the disk, the RamFS's HELLO.HQ) are skipped silently")
        check("[LAUNCHER] wrote" not in boot, "boot: /APPS exists, so no default app is written")
        check("left out" not in boot, "boot: no 'left out' line under the limit")

        got = vm.since(vm.send("apps", 2.5))
        listed = re.findall(r'^  (\S+)  "(.*)"\r?$', got, re.M)
        check("skipped TOOL.HQ" not in got and "skipped HELLO.HQ" not in got and "skipped STRAY.TXT: not a folder" in got,
              "apps: .HQ files are silent, another plain file is still reported")
        check(listed == [(f, l) for f, l, _ in apps], f"apps lists the good ones by folder name ({listed})")
        check(f"{len(apps)} app(s) in /APPS (at most 32)" in got, "apps says how many")
        check(got.count("[LAUNCHER] skipped NOAPP: no APP.DD") == 1, "apps scans again: one line for the folder with no APP.DD")
        r.s.clear_terminal()

        # The menu from the Start button.
        r.screen([r.con], 0, "before Start: the console, the top bar with its YesOS button, the dock")
        r.start()
        w = windows(vm)
        mid = max(w)
        check(sorted(w) == [0, mid] and w[mid][0] == MENU_TITLE, f"Start opens the menu window ({w})")
        mw, md = menu(apps, mid)
        r.screen([r.con, mw], mid, "the menu: Console and Files, then the apps by name; a title with '$' is plain text; the hostile one is not listed, so no extra button")
        r.start()
        check(ids(vm) == [0], "Start again closes the menu")
        r.screen([r.con], 0, "menu closed: only the console")
        r.start()
        vm.tap("esc")
        time.sleep(0.5)
        check(ids(vm) == [0], "Escape closes the menu")

        # A new folder shows up the next time the menu opens.
        vm.send('write /APPS/NEWAPP/APP.DD $$APP,"New One",8$$', 1.5)
        apps2 = sorted(apps + [("NEWAPP", "New One", 8)])
        mark = len(vm.output())
        r.start()
        mid = max(windows(vm))
        mw, md = menu(apps2, mid)
        r.screen([r.con, mw], mid, "a folder written while running is in the menu the next time it opens (no rebuild)")
        check(vm.since(mark).count("skipped NOAPP: no APP.DD") == 1, "opening the menu scans again: one line for the folder with no APP.DD")

        # Choosing an app: the menu closes, the app opens with its folder as the base of open:.
        r.click_entry(mw, md, "app:GOOD")
        w = windows(vm)
        gid = max(w)
        check(sorted(w) == [0, gid] and w[gid][0] == "Good App", f"choosing Good App closes the menu and opens the app ({w})")
        gd = doc_of(("n",), ("t", "Good app body"), ("n",), ("b", "More", "open:MORE.DD"), ("n",))
        gw = tw.Win(gid, w[gid][1], w[gid][2], 72, 24, "Good App")
        gw.content = td.picture(gd.e, 0, "/APPS/GOOD/APP.DD")[0]
        r.screen([r.con, gw], gid, "the app's APP.DD in a window titled by its APP line")
        td.layout(gd.e, 72 * 8)
        more = entry_for(gd, "open:MORE.DD")
        r.click(gw.x + tw.B + more.x + 4, gw.y + tw.B + tw.T + more.y + 4)
        md2 = doc_of(("t", "More of Good"), ("n",))
        gw.title = "MORE.DD"
        gw.content = td.picture(md2.e, 0, "/APPS/GOOD/MORE.DD")[0]
        r.screen([r.con, gw], gid, "open:MORE.DD in the app loads it from the app's own folder")
        vm.send(f"window close {gid}", 1)

        # A title with '$' in it is a plain label; its entry runs app:FILTER.
        r.start()
        mid = max(windows(vm))
        mw, md = menu(apps2, mid)
        r.click_entry(mw, md, "app:FILTER")
        w = windows(vm)
        hid = max(w)
        check(sorted(w) == [0, hid] and w[hid][0] == "Cost $5", f"the entry with '$' in its title opens that app ({w})")
        vm.send(f"window close {hid}", 1)

        # An app with no sprite in its APP line is valid and its document shows no error marker.
        vm.send("apps run NOSPR", 2)
        w = windows(vm)
        nid = max(w)
        nd = doc_of(("n",), ("t", "body"), ("n",))
        nw = tw.Win(nid, w[nid][1], w[nid][2], 72, 24, "No Sprite")
        nw.content = td.picture(nd.e, 0, "/APPS/NOSPR/APP.DD")[0]
        r.screen([r.con, nw], nid, "NOSPR opens: no sprite in its APP line, and no error marker in the document")
        vm.send(f"window close {nid}", 1)

        # Console and Files.
        vm.send("window min 0", 1)
        check(windows(vm)[0][4] == ", minimized", "the console is minimised")
        r.start()
        mid = max(windows(vm))
        mw, md = menu(apps2, mid)
        r.click_entry(mw, md, "sys.console")
        w = windows(vm)
        check(sorted(w) == [0] and w[0][3] == ", focused" and w[0][4] == "", f"Console restores the console, in front, and closes the menu ({w})")
        r.start()
        mid = max(windows(vm))
        mw, md = menu(apps2, mid)
        r.click_entry(mw, md, "sys.files")
        w = windows(vm)
        fid = max(w)
        check(sorted(w) == [0, fid] and w[fid][0].startswith("Files"), f"Files opens the file browser and closes the menu ({w})")
        vm.send(f"window close {fid}", 1)

        # Names that are not plain folder names.
        n0 = ids(vm)
        got = vm.since(vm.send("apps run GOOD", 2))
        check("[LAUNCHER] GOOD in window" in got and len(ids(vm)) == len(n0) + 1, "apps run GOOD opens the app")
        vm.send(f"window close {max(ids(vm))}", 1)
        n0 = ids(vm)
        for name, why in (("HOSTILE", "no valid APP line in APP.DD"), ("JUNKX", "no valid APP line in APP.DD"),
                          ("../X", "not a valid app name"), ("A/B", "not a valid app name"), ("..", "not a valid app name"),
                          ("BAD$$NAME", "not a valid app name"), ("NOAPP", "no APP.DD"),
                          ("NOLINE", "no valid APP line in APP.DD"), ("STRAY.TXT", "no APP.DD"), ("NOPE", "no APP.DD")):
            got = vm.since(vm.send(f"apps run {name}", 1.5))
            check(f"[LAUNCHER] cannot run {name}: {why}" in got and ids(vm) == n0, f"apps run {name} is refused: {why}")
        got = vm.since(vm.send("svc act app:../X", 1.5))
        check("[LAUNCHER] cannot run ../X: not a valid app name" in got and ids(vm) == n0, "the action app:../X is refused")
        got = vm.since(vm.send("svc act app:", 1.5))
        check("[LAUNCHER] cannot run : not a valid app name" in got and ids(vm) == n0, "the action app: with no name is refused")
        got = vm.since(vm.send("svc act app:GOOD", 2))
        check("[SVC] app:GOOD done" in got and len(ids(vm)) == len(n0) + 1, "the action app:GOOD, through the service table, opens the app")
        vm.send(f"window close {max(ids(vm))}", 1)

        # Every window in use.
        while len(ids(vm)) < 8:
            vm.send("window new 20 4 Filler", 0.6)
        check(len(ids(vm)) == 8, "eight windows are open")
        mark = len(vm.output())
        r.start()
        check(len(ids(vm)) == 8 and "[LAUNCHER] menu not opened: all 8 windows are in use" in vm.since(mark),
              "with every window in use the menu does not open and the console says why")
        got = vm.since(vm.send("apps run GOOD", 1.5))
        check("[LAUNCHER] cannot run GOOD: no room: all 8 windows are in use" in got and len(ids(vm)) == 8,
              "apps run says there is no room, and opens nothing")
        vm.send(f"window close {max(ids(vm))}", 1)
        r.start()
        w = windows(vm)
        mid = max(w)
        check(len(w) == 8 and w[mid][0] == MENU_TITLE, "with one slot free the menu opens (seven windows and the menu)")
        mw, md = menu(apps2, mid)
        r.click_entry(mw, md, "app:GOOD")
        w = windows(vm)
        check(len(w) == 8 and not any(t == MENU_TITLE for t, *_ in w.values()) and any(t == "Good App" for t, *_ in w.values()),
              f"choosing an app closes the menu first, so the app opens in its slot ({[t for t, *_ in w.values()]})")

        out = vm.output()
        check("FATAL" not in out and "RISC-V EXCEPTION" not in out, "boot 1: no kernel faults")
    finally:
        r.stop()


# ---- boot 2: first boot without /APPS ------------------------------------------------------------------

ABOUT_LINES = ["", "A small desktop for YesOS, the RISC-V operating system:", "windows, a file browser and DolDoc documents.", "",
               "Every application is a folder in /APPS with an APP.DD file.",
               "Put a new folder there and it is in the Start menu the next", "time you open it. No rebuild."]


def boot_seed(tmpdir):
    disk = new_disk(tmpdir, "seed")
    r = Rig(tmpdir, "seed", disk)
    vm = r.vm
    try:
        if not r.ok:
            return
        boot = vm.output()
        check(boot.count("[LAUNCHER] wrote 4 default file(s) to /APPS") == 1,
              "no /APPS: the default apps (About, Counter with its MAIN.HQ, Player) are written once, at boot")
        got = vm.since(vm.send("apps", 2))
        check('  ABOUT  "About"' in got and '  COUNTER  "Counter"' in got and '  PLAYER  "Player"' in got and "3 app(s) in /APPS" in got,
              "the default About, Counter and Player apps are listed")
        r.s.clear_terminal()
        r.start()
        mid = max(windows(vm))
        mw, md = menu([("ABOUT", "About", 14), ("COUNTER", "Counter", 1), ("PLAYER", "Player", 9)], mid)
        r.screen([r.con, mw], mid, "the menu with the built-ins, About, Counter and Player")
        r.click_entry(mw, md, "app:ABOUT")
        w = windows(vm)
        aid = max(w)
        check(sorted(w) == [0, aid] and w[aid][0] == "About", f"About opens ({w})")
        d = td.Doc()
        d.sp("torus", 32, 32)
        d.text(" YesOS Desktop")
        d.nl()
        for line in ABOUT_LINES:
            if line:
                d.text(line)
            d.nl()
        aw = tw.Win(aid, w[aid][1], w[aid][2], 72, 24, "About")
        aw.content = td.picture(d.e, 0, "/APPS/ABOUT/APP.DD")[0]
        r.screen([r.con, aw], aid, "About: the default document")
        out = vm.output()
        check("FATAL" not in out and "RISC-V EXCEPTION" not in out, "boot 2: no kernel faults")
        vm.send('write /APPS/ABOUT/APP.DD $$APP,"Edited",2$$\nthe user changed it\n', 2)
    finally:
        r.stop()

    # Second boot on the same image: the default is on the RedSea volume, and the user's edit is not overwritten.
    with open(disk, "rb") as f:
        names = [e["name"].upper() for e in redsea_injector.read_entries(f, redsea_injector.read_superblock(f))]
    check("APPS/ABOUT/APP.DD" in names and "APPS/COUNTER/MAIN.HQ" in names and "APPS/PLAYER/APP.DD" in names, f"the default apps are on the RedSea volume after the first boot ({[n for n in names if 'APPS' in n]})")
    r = Rig(tmpdir, "seed2", disk)
    try:
        if not r.ok:
            return
        check("[LAUNCHER] wrote" not in r.vm.output(), "second boot: /APPS is on the disk, nothing is written")
        got = r.vm.since(r.vm.send("apps", 2))
        check('  ABOUT  "Edited"' in got and "3 app(s) in /APPS" in got, "second boot: the user's edit of ABOUT survived (not overwritten by the default)")
    finally:
        r.stop()


# ---- boot 3: more apps than the menu holds ----------------------------------------------------------------

def boot_many(tmpdir):
    files = {f"APPS/Z{i:02d}/APP.DD": f'$$APP,"App {i:02d}",{1 + i % 9}$$\nbody {i}\n'.encode() for i in range(1, 36)}
    apps = [(f"Z{i:02d}", f"App {i:02d}", 1 + i % 9) for i in range(1, LAUNCHER_MAX + 1)]
    r = Rig(tmpdir, "many", new_disk(tmpdir, "many"), files)
    vm = r.vm
    try:
        if not r.ok:
            return
        left = "[LAUNCHER] 3 app(s) left out: only the first 32 by name are listed"
        check(vm.output().count(left) == 1, "35 valid apps: one console line says 3 were left out")
        got = vm.since(vm.send("apps", 3))
        check(len(re.findall(r'^  Z\d\d  ', got, re.M)) == 32 and "  Z32  " in got and "  Z33  " not in got and "32 app(s) in /APPS" in got,
              "apps lists the first 32 by name")
        r.s.clear_terminal()
        r.start()
        mid = max(windows(vm))
        mw, md = menu(apps, mid)
        check(mw.rows == FIT_ROWS, f"the menu is cut to the work area ({mw.rows} rows)")
        r.screen([r.con, mw], mid, "the menu of 34 rows, cut to the screen: Console, Files and 32 apps from the top")
        r.s.point(mw.x + 100, mw.y + 100)
        scroll = td.layout(md.e, mw.cols * 8) - (mw.rows - 1) * 16
        for _ in range(-(-scroll // WHEEL_NOTCH)):                 # as many notches as it takes to reach the end
            vm.button("wheel-down", True)
            vm.button("wheel-down", False)
        time.sleep(0.5)
        mw2, md2 = menu(apps, mid, scroll)
        r.screen([r.con, mw2], mid, f"the wheel scrolls the menu to its end ({scroll} px)")
        r.s.point(1000, 600)
        r.click_entry(mw2, md2, "app:Z32", scroll)
        w = windows(vm)
        check(sorted(w) == [0, max(w)] and w[max(w)][0] == "App 32", f"the last entry, reached by scrolling, opens App 32 ({w})")
        out = vm.output()
        check("FATAL" not in out and "RISC-V EXCEPTION" not in out, "boot 3: no kernel faults")
    finally:
        r.stop()


# ---- boot 4: no RedSea volume --------------------------------------------------------------------------------

def boot_nodisk(tmpdir):
    disk = os.path.join(tmpdir, "disk_blank.img")
    with open(disk, "wb") as f:
        f.truncate(16 * 1024 * 1024)
    r = Rig(tmpdir, "blank", disk)
    vm = r.vm
    try:
        if not r.ok:
            return
        check("[LAUNCHER] cannot write /APPS/ABOUT/APP.DD (no disk?)" in vm.output(), "no volume: the default app cannot be written, and the console says so")
        got = vm.since(vm.send("apps", 2))
        check("0 app(s) in /APPS" in got, "no volume: no apps")
        r.s.clear_terminal()
        r.start()
        mid = max(windows(vm))
        mw, md = menu([], mid)
        r.screen([r.con, mw], mid, "no volume: the menu holds the two built-ins")
        r.click_entry(mw, md, "sys.files")
        w = windows(vm)
        check(sorted(w)[0] == 0 and any(t.startswith("Files") for t, *_ in w.values()), f"the file browser still opens ({w})")
        out = vm.output()
        check("FATAL" not in out and "RISC-V EXCEPTION" not in out, "boot 4: no kernel faults")
    finally:
        r.stop()


def main():
    tmpdir = tempfile.mkdtemp(prefix="yesos_launcher_")
    use_clean_disk(tmpdir)
    try:
        boot_apps(tmpdir)
        boot_seed(tmpdir)
        boot_many(tmpdir)
        boot_nodisk(tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
