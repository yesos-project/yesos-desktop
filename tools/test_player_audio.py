#!/usr/bin/env python3
"""
Audio and files services (Task 7): boots YesOS Desktop with an HD Audio
controller whose output QEMU records into a WAV file, puts a /MUSIC folder on
the RedSea disk and drives the services from the console (`svc get`, `svc list`,
`svc act`; the documents call the very same items).

/MUSIC holds 0P.WAV (10 s mono), A.WAV, B_BAD.WAV (corrupt), C.WAV, D.WAV, E.WAV,
Z2.WAV (8 s each, D.WAV 1 s; 48 kHz stereo, no all-zero frame), NOTES.TXT and
a SUB folder with a WAV in it.
Checks: files.music lists only the .WAV files (the injector stores names in upper case), sorted by byte order (Z2.WAV
after E.WAV); the audio state/title/pos values; audio.play 0 plays the queue in
order, bit for bit in the recording, with B_BAD.WAV (corrupt) and D.WAV (deleted
after the queue was made) reported and skipped; a pause inserts silence and the
samples after it continue with no loss (the recording without its silent frames
equals the files played back to back), the position holds while paused and files.music
sees a deleted file within 2.5 s; audio.stop keeps the queue, an empty audio.play
plays its current row, audio.next on the last track stops, audio.prev on the first
restarts it and on another goes back (skipping a file that fails), bad and
out-of-range rows change nothing; with no /MUSIC the list is empty and audio.play says so.
The service sources contain no call that writes, deletes, links or creates anything.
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
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core", "tools"))
import test_audio as ta  # noqa: E402
import redsea_injector  # noqa: E402

harness = ta.harness
check = ta.check
failures = ta.failures
RATE = 48000


def track(seconds, seed, mono=False):
    """Random samples, never zero, so a (0, 0) frame is always silence."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    mag = rng.integers(1, 20000, (n, 1 if mono else 2))
    x = (mag * rng.choice([-1, 1], mag.shape)).astype(np.int16)
    return np.repeat(x, 2, axis=1) if mono else x


def get(vm, name):
    m = vm.send(f"svc get {name}", 0.6)
    r = re.search(r'\[SVC\] ' + re.escape(name) + r' = "([^"]*)"', vm.since(m))
    return r.group(1) if r else None


def rows(vm, name):
    m = vm.send(f"svc list {name}", 0.8)
    out = vm.since(m)
    return re.findall(r'\[SVC\] ' + re.escape(name) + r'\[\d+\] = "([^"]*)"', out), \
        re.search(r"\[SVC\] " + re.escape(name) + r": (\d+) row", out)


def act(vm, name, arg="", settle=0.8):
    m = vm.send(f"svc act {name} {arg}".rstrip(), settle)
    return vm.since(m)


def starts(vm, name):
    return vm.output().count(f"[AUDIO] start /MUSIC/{name}")


def longest_zero_run(x):
    z = np.all(x == 0, axis=1)
    best = cur = 0
    for v in z:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def service_sources_read_only():
    bad = []
    for f in ("svc_audio.c", "svc_files.c"):
        src = open(os.path.join(os.path.dirname(HERE), "src", f)).read()
        src = re.sub(r"/\*.*?\*/|//[^\n]*", "", src, flags=re.S)
        bad += [f"{f}: {m}" for m in re.findall(r"\b(\w*(?:write|delete|link|mkdir|remove)\w*)\s*\(", src, flags=re.I)]
    return bad


def main():
    tmpdir = tempfile.mkdtemp(prefix="yesos_player_audio_")
    disk = os.path.join(tmpdir, "disk.img")
    bare = os.path.join(tmpdir, "bare.img")
    wav = os.path.join(tmpdir, "out.wav")
    shutil.copyfile(harness.SRC_DISK, disk)
    shutil.copyfile(harness.SRC_DISK, bare)
    t = {"0P.WAV": track(10, 1, mono=True), "A.WAV": track(8, 2), "C.WAV": track(8, 3), "D.WAV": track(1, 4),
         "E.WAV": track(8, 5), "Z2.WAV": track(8, 6)}
    files = {f"MUSIC/{n}": ta.wav_bytes(RATE, 1 if n == "0P.WAV" else 2, t[n][:, :1] if n == "0P.WAV" else t[n])
             for n in t}
    files["MUSIC/B_BAD.WAV"] = b"RIFF\x10\x00\x00\x00WAVEfmt \xff\xff\xff\x7f"
    files["MUSIC/NOTES.TXT"] = b"not music\n"
    files["MUSIC/SUB/IN.WAV"] = ta.wav_bytes(RATE, 2, track(1, 9))
    for name, data in files.items():
        check(redsea_injector.inject_bytes(disk, data, name), f"{name} ({len(data)} bytes) injected")
    names = ["0P.WAV", "A.WAV", "B_BAD.WAV", "C.WAV", "D.WAV", "E.WAV", "Z2.WAV"]

    vm = ta.AudioYesOS(disk, 40000 + os.getpid() % 20000, wav)
    try:
        check(vm.wait_for("YesOS [", 90), "system boots")
        lst, n = rows(vm, "files.music")
        check(lst == names and n and n.group(1) == "7", f"files.music: only the WAV files, byte order: {lst}")
        check(get(vm, "audio.state") == "stopped" and get(vm, "audio.title") == "" and get(vm, "audio.pos") == "0",
              "stopped: state stopped, title empty, pos 0")
        lq, nq = rows(vm, "audio.list")
        check(lq == [] and nq and nq.group(1) == "0", "audio.list: no queue yet")

        # phase 1: the queue in order, a pause inside the first track
        act(vm, "audio.play", "0", 0.3)
        act(vm, "audio.pause", "", 0.3)
        check(get(vm, "audio.state") == "paused", "audio.pause: state paused")
        check(get(vm, "audio.title") == "0P.WAV", "audio.title: the file name, no folder")
        p1 = get(vm, "audio.pos")
        time.sleep(1.5)
        p2 = get(vm, "audio.pos")
        check(p1 is not None and p1 == p2 and 0 < int(p1) < 1000, f"audio.pos holds while paused ({p1}, {p2} of 1000)")
        lq, _ = rows(vm, "audio.list")
        check(lq == names, "audio.list: the queue is the whole listing, in order")
        vm.send("rm /MUSIC/D.WAV", 0.5)
        time.sleep(2.5)
        lst, _ = rows(vm, "files.music")
        check("D.WAV" not in lst and len(lst) == 6, f"files.music sees the deleted file within 2.5 s: {lst}")
        lq, _ = rows(vm, "audio.list")
        check(lq == names, "audio.list: the queue keeps D.WAV, later changes do not alter it")
        time.sleep(1.0)
        act(vm, "audio.pause", "", 0.3)                        # resume
        check(get(vm, "audio.state") == "playing", "audio.pause again: playing")
        check(vm.wait_for("play done: /MUSIC/Z2.WAV", 90), "the queue plays through to the last track")
        out = vm.output()
        check("queue: B_BAD.WAV: " in out and "skipped" in out, "corrupt B_BAD.WAV: reported and skipped")
        check("queue: D.WAV: no such file, skipped" in out, "deleted D.WAV: reported and skipped")
        time.sleep(0.5)
        check(get(vm, "audio.state") == "stopped" and get(vm, "audio.title") == "" and get(vm, "audio.pos") == "0",
              "after the last track: stopped, title empty, pos 0")

        # phase 2: transport. D.WAV is gone, so a new queue has six tracks and Z2.WAV is row 5.
        names2 = [n for n in names if n != "D.WAV"]
        act(vm, "audio.play", "5", 0.5)
        check(get(vm, "audio.state") == "playing" and get(vm, "audio.title") == "Z2.WAV", "audio.play 5: Z2.WAV playing")
        act(vm, "audio.next")
        check(get(vm, "audio.state") == "stopped", "audio.next on the last track stops")
        act(vm, "audio.play", "5", 0.5)
        act(vm, "audio.stop")
        lq, _ = rows(vm, "audio.list")
        check(get(vm, "audio.state") == "stopped" and lq == names2, "audio.stop: stopped, the queue stays (the new one, without D.WAV)")
        act(vm, "audio.play", "", 0.5)
        check(get(vm, "audio.state") == "playing" and get(vm, "audio.title") == "Z2.WAV",
              "audio.play with no row: plays the queue's current row")
        act(vm, "audio.stop")
        act(vm, "audio.pause")
        check(get(vm, "audio.state") == "stopped", "audio.pause with nothing playing does nothing")
        k = starts(vm, "0P.WAV")
        act(vm, "audio.play", "0", 0.5)
        act(vm, "audio.prev", "", 0.5)
        check(starts(vm, "0P.WAV") == k + 2 and get(vm, "audio.title") == "0P.WAV" and get(vm, "audio.state") == "playing",
              "audio.prev on the first track restarts it")
        act(vm, "audio.stop")
        act(vm, "audio.play", "3", 0.5)
        act(vm, "audio.prev", "", 0.5)
        check(get(vm, "audio.title") == "A.WAV", "audio.prev from C.WAV: B_BAD.WAV fails, A.WAV plays")
        act(vm, "audio.stop")
        act(vm, "audio.play", "1", 0.5)
        act(vm, "audio.next", "", 0.5)
        check(get(vm, "audio.title") == "C.WAV", "audio.next from A.WAV: B_BAD.WAV is skipped, C.WAV plays")
        act(vm, "audio.stop")
        out = act(vm, "audio.play", "x")
        check("not a row number" in out and get(vm, "audio.state") == "stopped", "audio.play x: a message, nothing changes")
        out = act(vm, "audio.play", "99")
        lq, _ = rows(vm, "audio.list")
        check("out of range" in out and get(vm, "audio.state") == "stopped" and lq == names2,
              "audio.play 99: out of range, nothing changes")
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "no kernel faults")
    finally:
        vm.quit()

    rec = ta.read_wav(wav)
    want = np.concatenate([np.repeat(t["0P.WAV"][:, :1], 2, axis=1), t["A.WAV"], t["C.WAV"], t["E.WAV"], t["Z2.WAV"]])
    at = ta.find_exact(rec, want[:1000])
    check(at >= 0, "the first track is in the recording")
    if at >= 0:
        span = rec[at:]
        got = span[~np.all(span == 0, axis=1)][:len(want)]
        check(len(got) == len(want) and np.array_equal(got, want),
              f"0P, A, C, E, Z2 come out in order bit for bit with the silence removed ({len(want)} frames)")
        gap = longest_zero_run(rec[at:at + len(want) + 4 * RATE])
        check(gap >= RATE, f"the pause inserted {gap / RATE:.2f} s of silence (at least 1 s)")
    else:
        check(False, "tracks in order bit for bit")
        check(False, "the pause inserted silence")

    # no /MUSIC at all
    vm = ta.AudioYesOS(bare, 40000 + (os.getpid() + 3) % 20000, os.path.join(tmpdir, "bare.wav"))
    try:
        check(vm.wait_for("YesOS [", 90), "second boot, a disk with no /MUSIC")
        lst, n = rows(vm, "files.music")
        check(lst == [] and n and n.group(1) == "0", "no /MUSIC: files.music is empty")
        out = act(vm, "audio.play", "")
        check("no music" in out and get(vm, "audio.state") == "stopped", "audio.play with no music: a message, stopped")
        out = act(vm, "audio.play", "0")
        check("no music" in out and get(vm, "audio.state") == "stopped", "audio.play 0 with no music: a message, stopped")
        check("FATAL" not in vm.output() and "RISC-V EXCEPTION" not in vm.output(), "no kernel faults")
    finally:
        vm.quit()

    bad = service_sources_read_only()
    check(not bad, f"svc_audio.c and svc_files.c call nothing that writes, deletes, links or creates ({bad})")
    shutil.rmtree(tmpdir, ignore_errors=True)
    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED")
        sys.exit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
