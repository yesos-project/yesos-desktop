#!/usr/bin/env python3
"""
Idle repaint of YesOS Desktop with the player open and nothing changing, in
retired instructions (minstret), which is only meaningful with one hart under
-icount. Boots with -smp 1 -icount shift=0 and a display, opens the player
(`apps run PLAYER`), lets the first paint settle and runs `desktop bench`
three times; prints the three `desktop bench` reports. Not part of `make test`
(it measures, it does not check). Usage: python3 tools/bench_idle.py
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core", "tools"))
import test_input as ti  # noqa: E402
import shutil  # noqa: E402

harness = ti.harness


def main():
    tmp = tempfile.mkdtemp(prefix="yesos_bench_")
    disk = os.path.join(tmp, "disk.img")
    shutil.copyfile(harness.SRC_DISK, disk)
    orig = harness.subprocess.Popen

    def popen(cmd, *a, **kw):
        cmd = list(cmd)
        cmd[cmd.index("-smp") + 1] = "1"
        return orig(cmd + ["-icount", "shift=0"], *a, **kw)

    harness.subprocess.Popen = popen
    try:
        vm = ti.InputYesOS(disk, 40000 + os.getpid() % 20000, os.path.join(tmp, "qmp.sock"))
    finally:
        harness.subprocess.Popen = orig
    try:
        if not vm.wait_for("YesOS [", 120):
            sys.exit("no boot")
        vm.send("apps run PLAYER", 3)
        print("\n".join(l.strip() for l in vm.since(vm.send("desktop", 1.5)).splitlines() if l.startswith("Desktop:")))
        for _ in range(3):
            time.sleep(1)
            out = vm.since(vm.send("desktop bench", 8))
            print("\n".join(l for l in out.splitlines() if l.startswith("desktop bench:")))
            print()
    finally:
        vm.stop()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
