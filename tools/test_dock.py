#!/usr/bin/env python3
"""
The shell (phase 2): the top bar and the dock, which replace the task bar. Boots YesOS Desktop with a
display, keyboard, tablet and an HD Audio controller (no sound device), /MUSIC holding one WAV, and
the default apps (About, Counter, Player). Checks, by clicks through QMP and against the models of
test_window.py (top bar and dock computed from the rules of include/shellbar.h, their dynamic texts and
icons read from the kernel's ShellProbe at every screendump):

- the dock lists Console, Files and the /APPS apps in the menu's order, with their sprites; only the
  console runs; the whole screen is pixel for pixel the model;
- truth: the time badge is the host's UTC time in whole minutes (the RTC), the heap badge is `desktop heap` rounded to
  MiB over the heap's size from the bounds the kernel printed at boot ([MEM] Heap initialized), the
  audio badge is the audio service's state (stopped, playing, paused), the
  title is the focused window's; a changing badge repaints only its own box (`doc status`);
- a click on an icon opens the app, a second raises its window, a minimised one is restored, no second
  window opens; a dot marks each running entry;
- a document opened with `doc open` gets a generic icon after a separator, which raises it; it goes
  when the window closes;
- a folder written into /APPS while running shows in the dock when the menu next opens (the YesOS
  button), not before; the menu has no icon; the YesOS button brings a covered or minimised menu to the
  front and closes it only when it is the focused front window;
- the uptime and heap badges print the figures on the console and bring it forward; the audio badge
  raises the app with the audio sprite.
- a document on disk naming topbar.report is refused; the wheel over the dock does not scroll the
  document under it, over the document it does; with no HD Audio the badge says "No audio";
- narrow modes (640x480, 464x320): the title is cut to the room left after the button, never wrapped;
  with no room for the button the left panel is not placed; the top bar pixel for pixel;
- overflow: a disk with more apps than the dock holds (a freshly formatted one, so no defaults are
  seeded): the apps that do not run are cut from the end, a running app past the cut keeps its icon, and
  a minimised generic window keeps its icon and is restored from it.
Non-zero exit status on failure.
"""
import os
import re
import shutil
import sys
import tempfile
import contextlib
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core", "tools"))
import test_input as ti  # noqa: E402
import test_window as tw  # noqa: E402
import test_audio as ta  # noqa: E402
import redsea_injector  # noqa: E402

harness = ti.harness
failures = []
W, H = tw.W, tw.H
TERMINAL, FILES, COUNTER, AUDIO, CLOCK, GENERIC, INFO = 7, 8, 1, 9, 11, 13, 14
MIB = 1024 * 1024


def check(cond, label):
    print(("  PASS  " if cond else "  FAIL  ") + label, flush=True)
    if not cond:
        failures.append(label)
    return cond


class AudioVM(ti.InputYesOS):
    def __init__(self, disk, port, qmp):
        orig = harness.subprocess.Popen

        def popen(cmd, *a, **kw):
            return orig(list(cmd) + ["-audiodev", "none,id=snd0", "-device", "intel-hda,id=hda0",
                                     "-device", "hda-output,bus=hda0.0,audiodev=snd0"], *a, **kw)

        harness.subprocess.Popen = popen
        try:
            super().__init__(disk, port, qmp)
        finally:
            harness.subprocess.Popen = orig


class Named:
    """A stand-in for the focused window in the panel model (only its id and title matter)."""

    def __init__(self, wid, title):
        self.id, self.title, self.minimized = wid, title, False


def compare(got, want, label):
    diff = np.any(got != want, axis=2)
    bad = int(diff.sum())
    where = ""
    if bad:
        ys, xs = np.nonzero(diff)
        where = f" (x {xs.min()}..{xs.max()}, y {ys.min()}..{ys.max()})"
    check(bad == 0, f"{label}: {bad} pixel(s) differ{where}")


def windows(vm):
    m = vm.send("window list", 1.5)
    return {int(i): (t, rest) for i, t, rest in
            re.findall(r"  (\d+): \"(.*?)\" at -?\d+,-?\d+, \d+x\d+ pixels, \d+x\d+ characters([^\n\r]*)", vm.since(m))}


def focused(vm):
    return next((i for i, (_, rest) in windows(vm).items() if ", focused" in rest), None)


def strips(vm, shot, focus_id, title, label):
    """The top bar's and the dock's strips of the screen against the panel model (the windows stay clear of
    both, the pointer too)."""
    got = vm.screendump(shot)
    surf = tw.pack(tw.wallpaper(W, H))
    tw.panels(surf, W, H, [Named(focus_id, title)], focus_id)
    want = tw.unpack(surf)
    for name, a, b in (("top bar", 0, tw.TOP), ("dock", H - tw.STRIP, H)):
        diff = np.any(got[a:b] != want[a:b], axis=2)
        bad = int(diff.sum())
        where = ""
        if bad:
            ys, xs = np.nonzero(diff)
            where = f" (x {xs.min()}..{xs.max()}, y {a + ys.min()}..{a + ys.max()})"
        check(bad == 0, f"{label}: the {name} pixel for pixel: {bad} pixel(s) differ{where}")
    return ti.PROBE


def live(vm):
    m = vm.send("doc status", 1.0)
    r = re.search(r"panels: \d+ bound, (\d+) element repaints, (\d+) pixels repainted", vm.since(m))
    return (int(r.group(1)), int(r.group(2))) if r else (-1, -1)


def svc_get(vm, name):
    m = vm.send(f"svc get {name}", 0.8)
    r = re.search(r'\[SVC\] ' + re.escape(name) + r' = "([^"]*)"', vm.since(m))
    return r.group(1) if r else None


def heap_size(vm):
    """The heap's size in bytes from the kernel's own boot line (its base and limit), not from MemStats."""
    r = re.search(r"\[MEM\] Heap initialized at 0x([0-9a-fA-F]+) - 0x([0-9a-fA-F]+)", vm.output())
    return int(r.group(2), 16) - int(r.group(1), 16) if r else None


def truth_heap(vm, label):
    time.sleep(0.4)                                          # past one poll
    m = vm.send("desktop heap", 1.2)
    r = re.search(r"desktop heap: (\d+) bytes used", vm.since(m))
    p = vm.read_probe()
    size = heap_size(vm)
    if not check(r is not None and size is not None and p is not None, f"{label}: desktop heap, the boot line and the probe answer"):
        return
    want = f"Heap {(int(r.group(1)) + MIB // 2) // MIB}/{size // MIB} MiB"
    check(p.vals[2] == want, f"{label}: the heap badge {p.vals[2]!r} is the heap in use rounded to MiB over the heap's size ({want!r})")


def truth_uptime(vm, label):
    """The time badge: with the RTC (always there on QEMU virt) the host's UTC time in whole minutes,
    "HH:MM UTC" (read up to a poll before, so the minute before is accepted within 2 s of its turn).
    Returns the uptime in seconds."""
    t = time.time()
    p = vm.read_probe()
    m = vm.send("uptime", 1.0)
    r = re.search(r"Uptime: (\d+)\.(\d+) seconds", vm.since(m))
    if not check(r is not None and p is not None, f"{label}: uptime and the probe answer"):
        return
    ok = {time.strftime("%H:%M UTC", time.gmtime(t + dt)) for dt in (-2.5, 0, 2)}
    check(p.vals[1] in ok, f"{label}: the time badge {p.vals[1]!r} is the host's UTC time in whole minutes ({sorted(ok)})")
    return int(r.group(1))


def badge_box(k):
    return (tw.BADGES[k] + 2) * 8 * 17


N_MANY = 30                                                  # apps on the overflow disk: 2 + 30 > 28 icons at 1280


def stage_overflow(tmpdir):
    print("== overflow: more apps than the dock holds", flush=True)
    disk = os.path.join(tmpdir, "many.img")
    with open(os.devnull, "w") as null, contextlib.redirect_stdout(null):
        redsea_injector.format_disk(disk, total_mb=64)
    ok = [redsea_injector.inject_bytes(disk, f'$$APP,"App {i:02d}",{CLOCK}$$'.encode(), f"APPS/A{i:02d}/APP.DD")
          for i in range(N_MANY)]
    check(all(ok), f"APPS/A00..A{N_MANY - 1:02d} put on a formatted disk")
    fit = (W - 2 * tw.DOCK_MARGIN - 2 * tw.DOCK_PADX + 8) // 40   # icons of 32 with 8 between in the room
    vm = ti.InputYesOS(disk, 40000 + (os.getpid() + 7) % 20000, os.path.join(tmpdir, "qmp2.sock"))
    try:
        check(vm.wait_for("YesOS [", 90), "system boots with the overflow disk")
        s = tw.Session(vm)
        s.point(1000, 300)
        m = vm.send("apps", 2)
        names = re.findall(r"^  (\S+)  \"App \d\d\"", vm.since(m), re.M)
        check(len(names) == N_MANY, f"{N_MANY} apps listed ({len(names)})")
        p = vm.read_probe()
        check(p is not None and p.vals[3] == "No audio", f"no HD Audio device: the audio badge says so ({p})")
        check(p is not None and p.ndock == fit and p.sprite[:3] == [TERMINAL, FILES, CLOCK] and p.sep == -1,
              f"the dock is full: {fit} icons, the built-ins first, the last apps cut ({p})")
        last = names[-1] if names else "A29"
        m = vm.send(f"apps run {last}", 2.5)
        r = re.search(r"in window (\d+)", vm.since(m))
        aid = int(r.group(1)) if r else -1
        p = vm.read_probe()
        check(p.ndock == fit and p.sep == -1 and sum(p.run) == 2 and p.run[0] == 1 and p.run[fit - 1] == 1,
              f"the last app, past the cut, runs: it keeps an icon (the last), with its dot; an idle app made room ({p})")
        m = vm.send(f"doc open /APPS/{names[0] if names else 'A00'}/APP.DD", 2)
        r = re.search(r"\[DOC\] window (\d+)", vm.since(m))
        did = int(r.group(1)) if r else -1
        vm.send(f"window min {did}", 1.5)
        w = windows(vm)
        check(did in w and ", minimized" in w[did][1], f"a generic window opened and minimised ({w})")
        p = vm.read_probe()
        check(p.ndock == fit and p.sep == fit - 1 and p.sprite[fit - 1] == GENERIC and p.run[fit - 1] == 1 and
              p.run[fit - 2] == 1, f"its generic icon is in the dock, last, after the separator; the app keeps its icon ({p})")
        strips(vm, os.path.join(tmpdir, "shot2.ppm"), focused(vm), windows(vm)[focused(vm)][0], "a full dock")
        if p.sep >= 0:
            s.point(*tw.dock_icon(p.sep, p))
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(1.5)
            s.point(1000, 300)
        w = windows(vm)
        check(did in w and ", minimized" not in w[did][1] and focused(vm) == did,
              f"the generic icon restores the minimised window, in front ({w})")
        check(aid in w, "the app is still open")
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "no kernel faults")
    finally:
        vm.stop()


def disk_app_sprite(disk, folder, default):
    """The dock sprite of /APPS/folder/APP.DD on the disk (a disk made before a default changed keeps its own
    APP line: its sprite, generic if unknown), or `default` when the folder is not there (written at boot)."""
    with open(disk, "rb") as f:
        sb = redsea_injector.read_superblock(f)
        e = next((e for e in redsea_injector.read_entries(f, sb) if e["name"] == f"APPS/{folder}/APP.DD"), None)
        if e is None:
            return default
        f.seek(e["start"] * 512)
        m = re.match(rb'\$\$APP,"[^"]*"(?:,(\d+))?\$\$', f.read(e["size"]))
    n = int(m.group(1)) if m and m.group(1) else 0
    return n if n in (1, 2, 7, 8, 9, 10, 11, 12, 13, 14) else GENERIC


def main():
    tmpdir = tempfile.mkdtemp(prefix="yesos_dock_")
    disk = os.path.join(tmpdir, "disk.img")
    shot = os.path.join(tmpdir, "shot.ppm")
    shutil.copyfile(harness.SRC_DISK, disk)
    about = disk_app_sprite(disk, "ABOUT", INFO)                # the default About is info (14)
    wav = ta.wav_bytes(48000, 2, np.zeros((48000 * 40, 2), dtype=np.int16))   # 40 s of silence: still playing when paused
    check(redsea_injector.inject_bytes(disk, wav, "MUSIC/A.WAV"), "MUSIC/A.WAV put on the disk")
    shell_dd = '$$BT,"Report","topbar.report"$$\n' + "".join(f"Line {i} of a long document\n" for i in range(80))
    check(redsea_injector.inject_bytes(disk, shell_dd.encode(), "SHELL.DD"), "SHELL.DD put on the disk")
    vm = AudioVM(disk, 40000 + os.getpid() % 20000, os.path.join(tmpdir, "qmp.sock"))
    try:
        check(vm.wait_for("YesOS [", 90), "system boots with a display, keyboard, tablet and HD Audio")
        s = tw.Session(vm)
        s.point(1000, 300)
        con = tw.Win(0, tw.CON_X, tw.CON_Y, tw.COLS, tw.ROWS, tw.TITLE, closable=False)

        def click(x, y, wait=1.0):
            s.point(x, y)
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(wait)
            s.point(1000, 300)

        def icon(k, wait=1.5):
            click(*tw.dock_icon(k, vm.read_probe()), wait)

        p = vm.read_probe()
        check(p is not None and p.magic == 0x53484C50, f"the shell probe is in memory ({p})")
        check(p.sprite == [TERMINAL, FILES, about, COUNTER, AUDIO] and p.run == [1, 0, 0, 0, 0] and p.sep == -1,
              f"the dock: Console, Files, About, Counter, Player (menu order, their sprites); only the console runs ({p})")
        s.clear_terminal()
        con.content = s.client()
        compare(vm.screendump(shot), tw.compose(W, H, [con], 0, s.ptr), "boot: the whole screen with the top bar and the dock")
        p = ti.PROBE
        check(p.vals[0] == tw.TITLE, f"the title is the focused window's ({p.vals[0]!r})")
        check(p.vals[3] == "Audio stopped" and svc_get(vm, "audio.state") == "stopped",
              f"the audio badge is the audio service's state ({p.vals[3]!r})")
        truth_heap(vm, "boot")
        truth_uptime(vm, "boot")

        # a changing badge repaints its own box and nothing else
        r0, px0 = live(vm)
        p0 = vm.read_probe()
        vm.send("svc act audio.play 0", 1.5)
        p1 = vm.read_probe()
        r1, px1 = live(vm)
        p2 = vm.read_probe()
        # the time badge (0) follows the clock: whether its minute turned during the step is read from
        # the probes on both sides of the counters, and either answer is allowed if it did
        changed = [k for k in (1, 2) if p0.vals[k + 1] != p1.vals[k + 1]]
        ticked = p0.vals[1] != p1.vals[1] or p1.vals[1] != p2.vals[1]
        ok_counts = {(len(changed), sum(badge_box(k) for k in changed))}
        if ticked:
            ok_counts.add((len(changed) + 1, sum(badge_box(k) for k in changed + [0])))
        check(p1.vals[3] == "Audio playing" and svc_get(vm, "audio.state") == "playing", f"playing: the badge says so ({p1.vals[3]!r})")
        check(3 - 1 in changed and (r1 - r0, px1 - px0) in ok_counts,
              f"each badge that changed ({changed}, time ticked: {ticked}) repainted once, only its own box: {r1 - r0} repaints, {px1 - px0} pixels")
        vm.send("svc act audio.pause", 1.5)
        st, pv = svc_get(vm, "audio.state"), vm.read_probe().vals[3]
        check(pv == "Audio paused" and st == "paused", f"paused: the badge says so ({pv!r}, audio.state {st!r})")
        vm.send("svc act audio.stop", 1.5)
        check(vm.read_probe().vals[3] == "Audio stopped", "stopped again")

        # Files: opened by its icon, a dot
        icon(1)
        w = windows(vm)
        check(sorted(w) == [0, 1] and w[1][0] == "Files: /" and focused(vm) == 1, f"the Files icon opens the file browser ({w})")
        p = strips(vm, shot, 1, "Files: /", "Files open")
        check(p.run == [1, 1, 0, 0, 0], f"a dot under Files now ({p.run})")
        check(p.vals[0] == "Files: /", f"the title follows the focus ({p.vals[0]!r})")
        # Player: opened by its icon
        icon(4, 2.5)
        w = windows(vm)
        pid = max(w)
        check(len(w) == 3 and w[pid][0] == "Player" and focused(vm) == pid, f"the Player icon opens the player ({w})")
        p = strips(vm, shot, pid, "Player", "Player open")
        check(p.run == [1, 1, 0, 0, 1], f"dots under Console, Files and Player ({p.run})")
        # a second click raises, no second window
        icon(1)
        check(len(windows(vm)) == 3 and focused(vm) == 1, "the Files icon again: the browser to the front, no new window")
        vm.send(f"window min {pid}", 1.5)
        check(", minimized" in windows(vm)[pid][1], "the player minimised")
        p = strips(vm, shot, focused(vm), windows(vm)[focused(vm)][0], "player minimised")
        check(p.run[4] == 1, "a minimised app still has its dot")
        icon(4)
        w = windows(vm)
        check(len(w) == 3 and ", minimized" not in w[pid][1] and focused(vm) == pid,
              f"the Player icon restores the minimised player, in front ({w})")
        truth_heap(vm, "three windows")

        # a document opened by hand: a generic icon after a separator
        m = vm.send("doc open /APPS/ABOUT/APP.DD", 2)
        r = re.search(r"\[DOC\] window (\d+)", vm.since(m))
        did = int(r.group(1)) if r else -1
        p = strips(vm, shot, did, "About", "a document with no entry")
        check(p.ndock == 6 and p.sep == 5 and p.sprite[5] == GENERIC and p.run[5] == 1,
              f"the document has a generic icon after the separator, with a dot ({p})")
        check(p.run[2] == 0, "the About app's own icon has no dot: that window is not the app's")
        vm.send("window front 0", 1.5)
        icon(5)
        check(focused(vm) == did, "the generic icon brings its window to the front")
        icon(2, 2.5)
        w = windows(vm)
        aid = max(w)
        p = vm.read_probe()
        check(aid != did and w[aid][0] == "About" and p.run[2] == 1 and p.ndock == 6,
              f"the About icon opens the app itself, which has its dot; the document keeps its generic icon ({p})")
        vm.send(f"window close {did}", 1.5)
        p = strips(vm, shot, focused(vm), windows(vm)[focused(vm)][0], "the document closed")
        check(p.ndock == 5 and p.sep == -1, f"its generic icon and the separator are gone ({p})")

        # rescanned when the menu opens, not before
        vm.send('write /APPS/ZAPP/APP.DD $$APP,"Zed",11$$', 1.5)
        check(vm.read_probe().ndock == 5, "a folder written to /APPS: not in the dock yet")
        click(*tw.YESOS_BTN, 1.5)
        w = windows(vm)
        mid = max(w)
        p = vm.read_probe()
        check(w[mid][0] == "Applications" and focused(vm) == mid, f"the YesOS button opens the start menu ({w})")
        check(p.ndock == 6 and p.sprite[5] == CLOCK and p.sep == -1,
              f"the menu scanned /APPS: Zed in the dock with its clock icon, the menu has no icon ({p})")
        p = strips(vm, shot, mid, "Applications", "the menu open, Zed in the dock")
        # the YesOS button closes the menu only when it is the focused front window; else it brings it there
        vm.send("window front 0", 1.5)
        click(*tw.YESOS_BTN, 1.5)
        w = windows(vm)
        check(mid in w and focused(vm) == mid, f"the menu covered by the console: the YesOS button brings it to the front ({w})")
        vm.send(f"window min {mid}", 1.5)
        click(*tw.YESOS_BTN, 1.5)
        w = windows(vm)
        check(mid in w and ", minimized" not in w[mid][1] and focused(vm) == mid,
              f"the menu minimised: the YesOS button restores it, in front ({w})")
        click(*tw.YESOS_BTN, 1.5)
        check(mid not in windows(vm), "the menu focused in front: the YesOS button closes it")
        click(*tw.YESOS_BTN, 1.5)
        w = windows(vm)
        mid = max(w)
        check(w[mid][0] == "Applications" and focused(vm) == mid, f"and opens it again ({w})")
        vm.tap("esc")
        time.sleep(1)
        check(mid not in windows(vm), "Escape closes the menu")

        # `apps` scans /APPS too, with no window opened or closed: the dock follows the scan itself
        vm.send('write /APPS/YAPP/APP.DD $$APP,"Yonder",12$$', 1.5)
        check(vm.read_probe().ndock == 6, "another folder written to /APPS: not in the dock yet")
        vm.send("apps", 2)
        p = vm.read_probe()
        check(p.ndock == 7 and 12 in p.sprite and len(windows(vm)) == 4,
              f"after `apps` (a scan, no window change) Yonder is in the dock with its logo icon ({p})")

        # the badges are buttons
        vm.send(f"window front {pid}", 1.5)
        mark = len(vm.output())
        click(W - tw.tb_right_w() + tw.TB_PADX + 20, tw.TB_PADY_R + 8)
        out = vm.output()[mark:]
        check("[TOPBAR] uptime" in out and focused(vm) == 0, "the uptime badge prints the figures and brings the console forward")
        mark = len(vm.output())
        click(W - tw.tb_right_w() + tw.TB_PADX + (tw.BADGES[0] + 2) * 8 + 8 + 20, tw.TB_PADY_R + 8)
        check("[TOPBAR] uptime" in vm.output()[mark:], "so does the heap badge")
        click(W - tw.TB_PADX - 20, tw.TB_PADY_R + 8)
        check(focused(vm) == pid, "the audio badge raises the app with the audio sprite (the player)")

        # a document on disk may not run the shell's actions; the wheel over the dock scrolls nothing
        m = vm.send("doc open /SHELL.DD", 2)
        r = re.search(r"\[DOC\] window (\d+)", vm.since(m))
        sid = int(r.group(1)) if r else -1
        vm.send(f"window move {sid} 300 {H - 300}", 1.5)
        m = vm.send("window list", 1.5)
        r = re.search(rf"  {sid}: \".*?\" at (-?\d+),(-?\d+), (\d+)x(\d+) pixels", vm.since(m))
        sx, sy, sw, sh = (int(g) for g in r.groups()) if r else (0, 0, 0, 0)
        check(r is not None and sy + sh > H - tw.STRIP + tw.DOCK_PADY, f"a document from the disk, under the dock ({sx},{sy} {sw}x{sh})")
        mark = len(vm.output())
        click(sx + tw.B + 10, sy + tw.B + tw.T + 6)
        out = vm.output()[mark:]
        check("action refused: topbar.report" in out and "[TOPBAR] uptime" not in out,
              "its button naming topbar.report is refused, nothing printed")
        p = vm.read_probe()
        dw = tw.dock_xs(p.ndock, p.sep)[-1] + tw.DOCK_ICON + 2 * tw.DOCK_PADX
        dock_pt = (max((W - dw) // 2 + 10, sx + 20), H - tw.STRIP + tw.DOCK_PADY + 16)   # in the dock, over the document

        def wheel_at(x, y):
            s.point(x, y)
            vm.button("wheel-down", True)
            vm.button("wheel-down", False)
            time.sleep(0.6)
            st = re.search(r"Doc \d+: \S+, \d+ entries, scroll (-?\d+)", vm.since(vm.send("doc status", 1.0)))
            return int(st.group(1)) if st else None

        check(wheel_at(*dock_pt) == 0, f"the wheel over the dock at {dock_pt} does not scroll the document under it")
        check(wheel_at(sx + sw // 2, sy + tw.B + tw.T + 40) not in (0, None), "the wheel over the document scrolls it")
        s.point(1000, 300)
        vm.send(f"window close {sid}", 1.5)

        # the time badge again, after more than a minute
        up = truth_uptime(vm, "later") or 0
        if up < 70:
            time.sleep(70 - up)
            truth_uptime(vm, "after a minute")
        truth_heap(vm, "at the end")

        # narrow modes: the title is cut to the room left after the button, never wrapped; no room for the
        # button: no left panel at all
        long_title = "A window whose title is 39 characters x"
        m = vm.send(f"window new 20 4 {long_title}", 1.5)
        r = re.search(r"\[WINDOW\] (\d+)", vm.since(m))
        lid = int(r.group(1)) if r else -1
        for mw, mh in ((640, 480), (464, 320)):
            m = vm.send(f"display mode {mw} {mh}", 3)
            check(f"mode {mw}x{mh}" in vm.since(m), f"display mode {mw}x{mh}")
            vm.send(f"window front {lid}", 1.5)
            s.point(mw // 2, mh // 2)
            tc = tw.tb_title_chars(mw)
            got = vm.screendump(shot)
            p = ti.PROBE
            want_title = long_title[:tc] if tc is not None else ""
            check(p is not None and p.vals[0] == want_title,
                  f"{mw}x{mh}: the title shown is {want_title!r} ({tc} characters; {p.vals[0] if p else None!r})")
            surf = tw.pack(tw.wallpaper(mw, mh))
            tw.panels(surf, mw, mh, [Named(lid, long_title)], lid)
            want = tw.unpack(surf)
            if tc is not None:
                compare(got[:tw.TOP], want[:tw.TOP], f"{mw}x{mh}: the top bar pixel for pixel")
            else:                                            # the windows' shadows reach up to y = TOP - S
                lw = mw - tw.tb_right_w()
                compare(got[:tw.TOP, lw:], want[:tw.TOP, lw:], f"{mw}x{mh}: the badges' panel pixel for pixel")
                compare(got[:tw.TOP - tw.S, :lw], tw.wallpaper(mw, mh)[:tw.TOP - tw.S, :lw],
                        f"{mw}x{mh}: no left panel: the wallpaper left of the badges")
        vm.send("display mode 1280 720", 3)
        vm.send(f"window close {lid}", 1.5)
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "no kernel faults")
    finally:
        vm.stop()
    try:
        stage_overflow(tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
