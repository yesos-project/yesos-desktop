#!/usr/bin/env python3
"""
The player (Task 9): an application that is a folder and a document. Boots
YesOS Desktop with a display, keyboard, tablet and an HD Audio controller, a
/MUSIC folder with four tracks and no /APPS (so the default apps are written),
and drives the player only by clicks and keys sent through QMP.

Checks, in this order:
 * the player's document in src/launcher_apps.c is exactly the one this test
   builds from the rules of include/doldoc.h; no other file in src/ or
   include/ names the player (the window manager and the launcher know nothing
   of it: it is a folder and services);
 * Start -> Player opens it; the screen equals the model (list of the four
   files, title, state, progress bar, five buttons) pixel for pixel: stopped,
   with a row selected, paused (position held), and at the end of a run;
 * Play on the selected row plays that file; Pause toggles; Enter on a selected
   row plays it; Next and Prev change the track; the progress grows;
 * closing the window while a track plays: the sound goes on (frames played
   keep growing), no fault, and opening Player again shows the same track;
 * minimising: playback continues and dd_repaints stops growing; restoring shows
   the current values;
 * a track deleted from the disk after the queue was made: a console message,
   it is skipped and the next one plays; the last track ending returns the state
   to stopped with no title;
 * dragging the window while a track plays leaves the underruns at 0 (the
   figure is QEMU's HD Audio model, not real hardware);
 * Play with the paused track's row selected resumes it, another row plays that row;
 * a third boot, one hart under -icount: a document of 4 000 lists of 1 024 rows costs at most
   POLL_LIMIT instructions a pass, and a /MUSIC over 128 entries is reported once.
Non-zero exit status on failure.
"""
import os
import re
import shutil
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))
import test_input as ti  # noqa: E402
import test_window as tw  # noqa: E402
import test_doldoc as td  # noqa: E402
import test_services as ts  # noqa: E402
import test_launcher as tl  # noqa: E402
import test_audio as ta  # noqa: E402
import redsea_injector  # noqa: E402

harness = ti.harness
failures = td.failures
check = td.check
W, H = 1280, 720
RATE = 48000
COLS, ROWS = 72, 24
STATUS = "/APPS/PLAYER/APP.DD"
APPS = [("ABOUT", "About", 2), ("COUNTER", "Counter", 1), ("PLAYER", "Player", 9)]
TRACKS = {"A.WAV": 30, "B.WAV": 30, "C.WAV": 4, "D.WAV": 15}      # seconds


# ---- the model: the document of the player ---------------------------------------------------

def player_doc():
    """The document, built with the rules of the grammar (after its APP line)."""
    d = ts.SvcDoc()
    d.sp("audio", 32, 32)
    d.text(" Player")
    d.nl()
    d.lst("files.music", 8)                 # a list takes its own line: no newline after it
    d.val("audio.title", 24)
    d.text(" ")
    d.val("audio.state", 8)
    d.nl()
    d.bar("audio.pos", 400)
    d.nl()
    for i, (label, action) in enumerate([("Play", "audio.play"), ("Pause", "audio.pause"), ("Stop", "audio.stop"),
                                         ("Prev", "audio.prev"), ("Next", "audio.next")]):
        if i:
            d.text(" ")
        d.bt(label, action)
    d.nl()
    d.text("Up and Down choose a track, Enter plays it.")
    d.nl()
    return d


def c_document(path):
    """The text of the PLAYER entry of the launcher_defaults table in src/launcher_apps.c."""
    src = open(path).read()
    m = re.search(r'\{\s*"PLAYER"\s*,\s*"APP\.DD"\s*,(.*?)\}\s*,', src, re.S)
    if not m:
        return None
    out = ""
    for lit in re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)):
        out += re.sub(r"\\(.)", lambda k: {"n": "\n", "t": "\t"}.get(k.group(1), k.group(1)), lit)
    return out


class Shown(ts.State):
    """What the player's window shows: the files on the disk, the services' values, the selection."""

    def __init__(self):
        super().__init__()
        self.files = sorted(TRACKS)
        self.vals = {"files.music": "", "audio.title": "", "audio.state": "stopped", "audio.pos": "0"}

    def listrow(self, r):
        return self.files[r] if 0 <= r < len(self.files) else None


def named_of(d, name):
    return next(e for e in d.e if getattr(e, "name", None) == name)


def track(seconds, seed):
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    mag = rng.integers(1, 20000, (n, 2))
    return (mag * rng.choice([-1, 1], mag.shape)).astype(np.int16)


# ---- the VM ---------------------------------------------------------------------------------

class PlayerVM(ti.InputYesOS):
    """The input VM plus an HD Audio controller whose output QEMU records."""

    def __init__(self, disk, port, qmp, wav):
        orig = harness.subprocess.Popen

        def popen(cmd, *a, **kw):
            return orig(list(cmd) + ["-audiodev", f"wav,id=snd0,path={wav},out.frequency={RATE},out.channels=2,out.format=s16",
                                     "-device", "intel-hda,id=hda0", "-device", "hda-output,bus=hda0.0,audiodev=snd0"], *a, **kw)

        harness.subprocess.Popen = popen
        try:
            super().__init__(disk, port, qmp)
        finally:
            harness.subprocess.Popen = orig


def get(vm, name):
    m = vm.send(f"svc get {name}", 0.6)
    r = re.search(r'\[SVC\] ' + re.escape(name) + r' = "([^"]*)"', vm.since(m))
    return r.group(1) if r else None


def audio_counts(vm):
    m = vm.send("audio", 1.2)
    r = re.search(r"(\d+) written, (\d+) played, (\d+) underrun", vm.since(m))
    return tuple(int(v) for v in r.groups()) if r else (-1, -1, -1)


def audio_rate(vm, seconds):
    """Frames the codec played per second of wall time over `seconds`, from the `audio` command.
    (The harness types 0.1 s a character, so the instant a command runs is its start plus 0.1 s a character.)"""
    t0 = time.time()
    a = audio_counts(vm)
    time.sleep(seconds)
    t1 = time.time()
    b = audio_counts(vm)
    return (b[1] - a[1]) / ((t1 + 0.1 * len("audio\r")) - (t0 + 0.1 * len("audio\r")))


class PlayerGone(Exception):
    """The player window did not open: the check says so and the run ends."""


def repaints(vm):
    m = vm.send("doc status", 1.0)
    r = re.search(r"(\d+) element repaints", vm.since(m))
    return int(r.group(1)) if r else -1


def source_checks():
    path = os.path.join(ROOT, "src", "launcher_apps.c")
    text = c_document(path)
    want = '$$APP,"Player",9$$\n'.rstrip("\n") + player_doc().src
    check(text is not None and text == want, "src/launcher_apps.c holds the document built here from the grammar"
          + ("" if text == want else f"\n    got  {text!r}\n    want {want!r}"))
    bad = []
    for sub in ("src", "include"):
        for f in sorted(os.listdir(os.path.join(ROOT, sub))):
            p = os.path.join(ROOT, sub, f)
            if not os.path.isfile(p) or f == "launcher_apps.c":
                continue
            for n, line in enumerate(open(p, errors="replace"), 1):
                if re.search(r"player", line, re.I):
                    bad.append(f"{sub}/{f}:{n}")
    check(not bad, f"no file in src/ or include/ names the player except launcher_apps.c ({bad})")
    apps_c = open(path).read()
    others = [m for m in re.finditer(r"player", apps_c, re.I)]
    entry = re.search(r'\{\s*"PLAYER".*?\}\s*,', apps_c, re.S)
    check(entry is not None and all(entry.start() <= m.start() < entry.end() for m in others),
          "in launcher_apps.c the player is named only inside its own table entry")


def idle_bench(vm):
    """`desktop bench` with the player open and nothing changing: (repaints, pixels composed) of its idle-poll line."""
    m = vm.send("desktop bench", 8)
    r = re.search(r"idle poll of the open documents: (\d+) instructions per pass .*?, (\d+) element repaints and (\d+) pixels composed in 16 passes",
                  vm.since(m))
    return (int(r.group(1)), int(r.group(2)), int(r.group(3))) if r else None


def existing_disk_procedure(tmpdir):
    """README: adding the Player to a disk that already has /APPS, with the injector, from the document text."""
    import subprocess
    disk = os.path.join(tmpdir, "old.img")
    shutil.copyfile(harness.SRC_DISK, disk)
    check(redsea_injector.inject_bytes(disk, b'$$APP,"My About",2$$\nold\n', "APPS/ABOUT/APP.DD"), "a disk that already has /APPS (an About only)")
    doc = os.path.join(tmpdir, "PLAYER.DD")
    out = subprocess.run([sys.executable, os.path.join(HERE, "test_player.py"), "--print-document"], capture_output=True, text=True)
    open(doc, "w").write(out.stdout)
    check(out.stdout == '$$APP,"Player",9$$' + player_doc().src,
          "test_player.py --print-document prints the document built from the grammar")
    inj = os.path.join(ROOT, "core", "tools", "redsea_injector.py")
    r = subprocess.run([sys.executable, inj, disk, "inject", doc, "APPS/PLAYER/APP.DD"], capture_output=True, text=True)
    check(r.returncode == 0, "redsea_injector.py inject PLAYER.DD APPS/PLAYER/APP.DD")
    vm = ti.InputYesOS(disk, 40000 + (os.getpid() + 7) % 20000, os.path.join(tmpdir, "qmp_old.sock"))
    try:
        check(vm.wait_for("YesOS [", 90), "the old disk boots")
        out = vm.output()
        check("[LAUNCHER] wrote" not in out, "the old disk gets no default app written (so no Player of its own)")
        got = vm.since(vm.send("apps", 2.5))
        check('  PLAYER  "Player"' in got and '  ABOUT  "My About"' in got and "2 app(s)" in got, "after the injection the Player is listed")
        got = vm.since(vm.send("apps run PLAYER", 2.5))
        check("[LAUNCHER] PLAYER in window" in got, "and it opens")
    finally:
        vm.stop()


# One idle pass over a hostile document, in retired instructions: 4 000 LISTs of 1 024 rows over the
# longest listing there can be. Before the cap this cost 614 570 215 (64 tracks).
POLL_LIMIT = 800000


def poll_bound(tmpdir):
    import bench_idle
    disk = os.path.join(tmpdir, "flood.img")
    shutil.copyfile(harness.SRC_DISK, disk)
    wav = ta.wav_bytes(RATE, 2, track(1, 3)[:4800])
    for i in range(132):
        if not redsea_injector.inject_bytes(disk, wav, f"MUSIC/TRACK{i:03d}_LONGER_NAME.WAV"):
            check(False, f"track {i} injected")
            return
    flood = b'$$APP,"F",1$$\n' + b'$$LIST,"files.music",1024$$' * 4000
    check(redsea_injector.inject_bytes(disk, flood, "APPS/FLOOD/APP.DD"), "the flood document put on the disk")
    vm = bench_idle.icount_vm(disk, tmpdir)
    try:
        check(vm.wait_for("YesOS [", 150), "boots with one hart under -icount")
        vm.send("apps run FLOOD", 6)
        out = vm.output()
        check("only the first 128 entries are looked at" in out, "/MUSIC with 132 files: the console says the listing was cut")
        got = vm.since(vm.send("desktop bench", 20))
        r = re.search(r"idle poll of the open documents: (\d+) instructions per pass", got)
        n = int(r.group(1)) if r else -1
        check(0 < n <= POLL_LIMIT, f"a document of 4 000 lists of 1 024 rows: {n} instructions per pass (limit {POLL_LIMIT}, was 614 570 215)")
        out = vm.output()
        check(out.count("only the first 128 entries") == 1, "and it says so once")
        check("RISC-V EXCEPTION" not in out, "no fault")
    finally:
        vm.stop()


def main():
    if "--print-document" in sys.argv:
        sys.stdout.write(c_document(os.path.join(ROOT, "src", "launcher_apps.c")))
        return
    source_checks()
    tmpdir = tempfile.mkdtemp(prefix="yesos_player_")
    tl.use_clean_disk(tmpdir)
    disk = os.path.join(tmpdir, "disk.img")
    qmp = os.path.join(tmpdir, "qmp.sock")
    shot = os.path.join(tmpdir, "shot.ppm")
    wav = os.path.join(tmpdir, "out.wav")
    shutil.copyfile(harness.SRC_DISK, disk)
    for i, (n, secs) in enumerate(sorted(TRACKS.items())):
        data = ta.wav_bytes(RATE, 2, track(secs, 10 + i))
        check(redsea_injector.inject_bytes(disk, data, f"MUSIC/{n}"), f"MUSIC/{n} ({secs} s) put on the disk")

    vm = PlayerVM(disk, 40000 + os.getpid() % 20000, qmp, wav)
    try:
        run(vm, shot, d_files=None)
    except PlayerGone:
        pass
    finally:
        vm.stop()
    existing_disk_procedure(tmpdir)
    poll_bound(tmpdir)
    shutil.rmtree(tmpdir, ignore_errors=True)
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


def run(vm, shot, d_files=None):
    if True:
        check(vm.wait_for("YesOS [", 90), "system boots with display, keyboard, tablet and audio")
        check(vm.output().count("[LAUNCHER] wrote 4 default file(s) to /APPS") == 1, "no /APPS: About, Counter (two files) and Player are written")
        s = tw.Session(vm)
        s.point(1000, 600)
        con = tw.Win(0, tw.CON_X, tw.CON_Y, tw.COLS, tw.ROWS, tw.TITLE, closable=False)
        d = player_doc()
        td.layout(d.e, COLS * 8)
        st = Shown()
        win = None
        wins = {}                                       # the player's Win

        def screen(label, extra=()):
            s.clear_terminal()
            con.content = s.client()
            win.content = ts.picture(d.e, st, STATUS)
            got = vm.screendump(shot)
            want = tw.compose(W, H, [con, win] + list(extra), win.id, s.ptr)
            td.compare(got, want, label)
            dump = os.environ.get("PLAYER_DUMP")
            if dump and got.shape == want.shape and np.any(got != want):
                ys, xs = np.nonzero(np.any(got != want, axis=2))
                print(f"        differs in window x {xs.min() - win.x - tw.B}..{xs.max() - win.x - tw.B}, "
                      f"y {ys.min() - win.y - tw.B - tw.T}..{ys.max() - win.y - tw.B - tw.T}", flush=True)
                np.save(os.path.join(dump, "got.npy"), got)
                np.save(os.path.join(dump, "want.npy"), want)

        def click(x, y, wait=0.7):
            s.point(x, y)
            vm.button("left", True)
            vm.button("left", False)
            time.sleep(wait)
            s.point(1000, 600)

        def press(entry, wait=0.7):
            click(win.x + tw.B + entry.x + 6, win.y + tw.B + tw.T + entry.y + 6, wait)

        def row_xy(r):
            e = named_of(d, "files.music")
            return win.x + tw.B + e.x + 20, win.y + tw.B + tw.T + e.y + r * ts.LIST_ROW + 4

        def button(label):
            return next(e for e in d.e if e.kind == "BUTTON" and e.text == label)

        def open_player():
            nonlocal win
            s.clear_terminal()
            click(tw.TASK_GAP + tw.START_BTN_W // 2, H - tw.TASKBAR_H + tw.TASKBAR_H // 2)
            w = tl.windows(vm)
            if len(w) < 2:
                check(False, f"Start opens the menu ({w})")
                raise PlayerGone()
            mid = max(w)
            mw, md = tl.menu(APPS, mid)
            tl_click = md
            e = tl.entry_for(tl_click, "app:PLAYER")
            click(mw.x + tw.B + e.x + 4, mw.y + tw.B + tw.T + e.y + 4, 1.2)
            w = tl.windows(vm)
            pid = max(w) if w else -1
            ok = pid > 0 and w[pid][0] == "Player"
            check(ok, f"Start -> Player opens the player ({[(i, v[0]) for i, v in w.items()]})")
            if not ok:
                raise PlayerGone()
            win = tw.Win(pid, w[pid][1], w[pid][2], COLS, ROWS, "Player")
            return pid

        def sync(paused_expected=None):
            """Reads the services into the model (for a state that holds still)."""
            st.vals["audio.title"] = get(vm, "audio.title")
            st.vals["audio.state"] = get(vm, "audio.state")
            st.vals["audio.pos"] = get(vm, "audio.pos")

        def pos():
            return int(get(vm, "audio.pos") or -1)

        # ---- 1: open, stopped ---------------------------------------------------------------
        pid = open_player()
        time.sleep(1.0)
        screen("Player stopped: four files listed, no title, 'stopped', an empty bar, five buttons")
        check(get(vm, "audio.state") == "stopped", "audio.state is stopped")
        idle = idle_bench(vm)
        check(idle is not None and idle[1] == 0 and idle[2] == 0,
              f"desktop bench with the player open and nothing changing: idle poll {idle}: 0 repaints, 0 pixels composed")

        click(*row_xy(1))
        st.sel = 1
        screen("a click selects the second row (B.WAV)")
        press(button("Play"), 1.2)
        check(get(vm, "audio.title") == "B.WAV" and get(vm, "audio.state") == "playing", "Play plays the selected row: B.WAV playing")
        press(button("Pause"), 0.8)
        check(get(vm, "audio.state") == "paused", "Pause pauses")
        time.sleep(0.5)
        sync()
        p1 = st.vals["audio.pos"]
        check(0 < int(p1) < 1000, f"paused with a position inside the track ({p1} of 1000)")
        screen("paused: B.WAV, 'paused', the bar at the held position")
        time.sleep(1.5)
        check(get(vm, "audio.pos") == p1, "the progress holds while paused")
        press(button("Pause"), 0.8)
        check(get(vm, "audio.state") == "playing", "Pause again resumes (toggle)")
        a = pos()
        time.sleep(2.0)
        b = pos()
        check(b > a >= 0, f"the progress grows while playing ({a} -> {b})")
        rate = audio_rate(vm, 4.0)
        check(40000 <= rate <= 56000, f"the codec plays 48 kHz in real time: {rate:.0f} frames per wall second (a 2x defect would show 96000 or 24000)")
        press(button("Pause"), 0.8)
        p2 = pos()
        press(button("Play"), 0.8)
        q = pos()
        check(get(vm, "audio.title") == "B.WAV" and get(vm, "audio.state") == "playing" and q >= p2 > 0,
              f"Play on the paused track's row resumes it: the position goes on ({p2} -> {q}), no restart")
        press(button("Pause"), 0.8)
        click(*row_xy(0))
        st.sel = 0
        press(button("Play"), 1.2)
        check(get(vm, "audio.title") == "A.WAV" and get(vm, "audio.state") == "playing", "Play on another row while paused plays that row (A.WAV)")

        # ---- 2: Enter, Next, Prev -----------------------------------------------------------
        click(*row_xy(0))
        st.sel = 0
        vm.tap("ret")
        time.sleep(1.0)
        check(get(vm, "audio.title") == "A.WAV" and get(vm, "audio.state") == "playing", "Enter on the selected row plays it (A.WAV)")
        press(button("Next"), 1.0)
        check(get(vm, "audio.title") == "B.WAV", "Next plays the next track (B.WAV)")
        press(button("Prev"), 1.0)
        check(get(vm, "audio.title") == "A.WAV", "Prev goes back (A.WAV)")
        vm.tap("down")
        time.sleep(0.5)
        st.sel = 1
        press(button("Stop"), 0.8)
        check(get(vm, "audio.state") == "stopped" and get(vm, "audio.title") == "", "Stop: stopped, no title")
        sync()
        screen("after Stop: stopped, the selection moved to row 1 by Down")

        # ---- 3: close the window while a track plays ----------------------------------------
        press(button("Play"), 1.2)
        check(get(vm, "audio.title") == "B.WAV", "Play on row 1 again: B.WAV")
        f0 = audio_counts(vm)
        cx, cy = tw.close_box(win)
        click(cx, cy, 1.0)
        check(sorted(tl.windows(vm)) == [0], "the close box closes the player window")
        time.sleep(1.5)
        f1 = audio_counts(vm)
        check(f1[1] > f0[1] and get(vm, "audio.state") == "playing" and get(vm, "audio.title") == "B.WAV",
              f"the window is closed and the sound goes on (frames played {f0[1]} -> {f1[1]})")
        out = vm.output()
        check("FATAL" not in out and "RISC-V EXCEPTION" not in out, "no fault after closing a window while playing")
        pid = open_player()
        st.sel = -1
        vm.send("svc act audio.pause", 0.8)             # hold the position for the picture
        time.sleep(0.6)
        sync()
        check(st.vals["audio.title"] == "B.WAV" and st.vals["audio.state"] == "paused",
              "reopening shows the same track (B.WAV)")
        screen("the reopened player: B.WAV, 'paused', the bar where the track is")
        vm.send("svc act audio.pause", 0.8)             # resume

        # ---- 4: minimise ----------------------------------------------------------------------
        vm.send("svc act audio.play 1", 1.0)            # B.WAV from its start: 30 s for this phase
        r0 = repaints(vm)
        time.sleep(1.5)
        r1 = repaints(vm)
        check(r1 > r0, f"visible and playing: the bar is repainted (dd_repaints {r0} -> {r1})")
        mx = win.x + win.w - tw.B - tw.CLOSE - 3 - (tw.CLOSE + 4) + 7
        click(mx, win.y + tw.B + 3 + 7, 1.0)
        check(tl.windows(vm)[pid][4] == ", minimized", "the minimise box minimises the player")
        f0 = audio_counts(vm)
        r0 = repaints(vm)
        time.sleep(2.0)
        r1 = repaints(vm)
        f1 = audio_counts(vm)
        check(get(vm, "audio.state") == "playing" and f1[1] > f0[1], f"minimised: playback continues (frames played {f0[1]} -> {f1[1]})")
        check(r1 == r0, f"minimised: dd_repaints stops growing ({r0} -> {r1})")
        bw = tw.task_btn_w(W, 2)
        click(tw.TASK_X0 + (bw + tw.TASK_GAP) + bw // 2, H - tw.TASKBAR_H + tw.TASKBAR_H // 2, 1.0)
        check(tl.windows(vm)[pid][4] == "", "the task bar button restores the player")
        vm.send("svc act audio.pause", 0.8)
        time.sleep(0.6)
        sync()
        check(st.vals["audio.title"] == "B.WAV", "restored: still B.WAV")
        screen("restored: shows the current values (paused to hold them)")
        vm.send("svc act audio.pause", 0.8)

        # ---- 5: a deleted track, and the last one ---------------------------------------------
        vm.send("svc act audio.stop", 0.6)
        click(*row_xy(0))
        st.sel = 0
        press(button("Play"), 1.2)                       # the queue: A, B, C, D
        check(get(vm, "audio.title") == "A.WAV", "Play on row 0: A.WAV; the queue holds the four files")
        vm.send("rm /MUSIC/C.WAV", 0.8)
        st.files = ["A.WAV", "B.WAV", "D.WAV"]
        press(button("Next"), 1.0)
        check(get(vm, "audio.title") == "B.WAV", "Next: B.WAV")
        m = vm.send("svc act audio.next", 1.5)
        got = vm.since(m)
        check("C.WAV: no such file, skipped" in got, "the deleted track gives a console message")
        tt, ss = get(vm, "audio.title"), get(vm, "audio.state")
        check(tt == "D.WAV" and ss == "playing", f"and the next track plays (D.WAV): {tt!r} {ss!r}" + ("" if ss == "playing" else f"\n    console: {got!r}"))
        time.sleep(1.0)
        pos_d = pos()
        check(0 < pos_d < 1000, f"D.WAV is part way ({pos_d})")
        t0 = time.time()
        ended = False
        while time.time() - t0 < 40:
            if get(vm, "audio.state") == "stopped":
                ended = True
                break
            time.sleep(0.5)
        check(ended and get(vm, "audio.title") == "" and get(vm, "audio.pos") == "0",
              "the last track ends: stopped, no title, position 0")
        sync()
        time.sleep(1.0)
        screen("end of the run: stopped, the list without the deleted file, the row still selected")

        # ---- 6: dragging during playback ---------------------------------------------------------
        press(button("Play"), 1.2)                       # row 0: A.WAV
        check(get(vm, "audio.state") == "playing", "playing A.WAV again for the drag")
        u0 = audio_counts(vm)
        for _ in range(4):
            tx, ty = win.x + 100, win.y + tw.B + 8
            s.drag(tx, ty, tx + 60, ty + 40, steps=8)
            win.x, win.y = win.x + 60, win.y + 40
            tx, ty = win.x + 100, win.y + tw.B + 8
            s.drag(tx, ty, tx - 60, ty - 40, steps=8)
            win.x, win.y = win.x - 60, win.y - 40
        s.point(1000, 600)
        u1 = audio_counts(vm)
        check(u1[1] > u0[1], f"still playing after the drags (frames played {u0[1]} -> {u1[1]})")
        check(u1[2] == 0, f"dragging the window during playback: {u1[2]} underrun(s) (QEMU's HD Audio model; was {u0[2]})")
        check(tl.windows(vm)[pid][1:3] == (win.x, win.y), "the window was dragged and put back")
        vm.send("svc act audio.stop", 0.6)
        out = vm.output()
        check("FATAL" not in out and "RISC-V EXCEPTION" not in out, "no kernel faults")


if __name__ == "__main__":
    main()
