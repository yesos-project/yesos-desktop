<div align="center">

# YesOS Desktop

**A desktop for bare-metal RISC-V: windows, a file browser and sound,<br>
on a kernel whose memory protection is proven at every build.**

<img alt="RISC-V RV64GCV" src="https://img.shields.io/badge/RISC--V-RV64GCV-283272?logo=riscv&logoColor=white">
<img alt="Machine mode only" src="https://img.shields.io/badge/runs%20in-Machine%20mode-4a5568">
<img alt="PMP proven with Z3" src="https://img.shields.io/badge/PMP-proven%20with%20Z3-6b46c1">
<img alt="No floating point" src="https://img.shields.io/badge/floating%20point-none%2C%20checked-2f855a">
<img alt="License MIT" src="https://img.shields.io/badge/license-MIT-2b6cb0">

[Quick start](#quick-start) · [Features](#at-a-glance) · [Tests](#tests) · [Limits](#honest-limits) · [YesOS core](https://github.com/yesos-project/yesos-core)

<br>

<img src="docs/screenshot.png" width="820" alt="YesOS Desktop in the Obsidian look at 1280x720: the top bar with the YesOS button, the focused window's title and the uptime, heap and audio badges; the console window with a PCI listing and fsck, a file browser, and a text viewer showing WELCOME.TXT; the dock at the bottom with the terminal, files, About, Counter and Player icons and, after a separator, a generic icon for the viewer">

<sub>The real screen: QEMU's <code>screendump</code> of YesOS Desktop, made by <code>tools/screenshot.py</code>. Nothing is drawn on top.</sub>

</div>

---

The desktop product of YesOS, built on the YesOS core (the `core` git
submodule): Machine mode only, a locked Z3-proven PMP, an integer-only kernel
(no floating point, checked at every build), no Linux, libc or binary blobs.
It has no network services, and of the core's optional modules it takes only
`gfx` (the font) and `lineedit` (console line editing). Features come over
one at a time from the old desktop experiments in `yesos-lab`, each with its
own tests.

## At a glance

| What | Source |
|---|---|
| **Desktop**: overlapping windows with their own contents off the screen, composed only where something changed; drag, raise, resize, minimise, close; a **top bar** (the YesOS button, the focused window's title, the UTC time (uptime with no RTC), heap and audio badges) and a **dock** (an icon per built-in and per app, a dot for what runs, on a backdrop plate) | `src/desktop.c`, `src/surface.c`, `src/topbar.c`, `src/dock.c` |
| **Widgets**: a right-hand column of panels below the windows: an analog **clock** (`$$CLOCK$$`, the Goldfish RTC's time, UTC, repainted once a second, only its own rectangle; not shown with no RTC) and a **gauge per hart** (`$$GAUGE$$` rings bound to `sys.hart.N`: hart 0's measured load, the worker and cell harts busy or idle, the key hart "reserved" with no figure). The read-only **sys service**: `sys.time`, `sys.uptime`, `sys.ram.used`, `sys.ram.total` (the kernel heap, KiB), `sys.hart.N`. Every figure is measured | `src/rtc.c`, `src/svc_sys.c`, `src/dd_widget.c`, `src/widgets.c` |
| **File browser** on the RedSea disk: open, play, view; copy, rename, delete, new folder | `src/files.c` |
| **Text viewer**: UTF-8, tabs, scrolling | `src/files.c` |
| **Apps in windows**: HolyQ programs run in an isolated PMP cell, each in its own window, with keys and pointer through `input()` | `src/apps.c` |
| **DolDoc documents** (`.DD`): text with `$$TAG$$` markup (colours, buttons, links, checkboxes, trees, sprites (bitmap icons, vector marks), `$$JU,1$$` justified text, error markers) parsed to a bounded list of entries, laid out, painted and shown in a scrollable window; `open:NAME` loads a document of the same folder. **Live elements**: `$$VAL$$`, `$$BAR$$` and `$$LIST$$` bound by name to a service table, polled at 10 Hz only for windows that are on screen, repainting only the element that changed | `src/dd_parse.c`, `src/dd_layout.c`, `src/dd_justify.c`, `src/dd_sprite.c`, `src/dd_icons.c`, `src/dd_paint.c`, `src/dd_window.c`, `src/svc.c` |
| **Applications and the Start menu**: an app is a folder `/APPS/NAME/` with an `APP.DD` (its first line `$$APP,"Title",sprite$$`); no rebuild. The folders are scanned at boot and each time the **YesOS** button of the top bar opens the menu, a DolDoc document made from the scan (Console, Files, then the apps by name, at most 32); a folder that is not an app is skipped with one console line (plain `.HQ` files are not reported). The APP line has one grammar, shared with the document parser (`dd_app_line`). Default apps are written to `/APPS` on the first boot only. Names and titles from the disk cannot inject markup into the menu. An app that needs a cell while the cell is busy is refused: the menu comes back with the reason in its status line | `src/launcher.c`, `src/launcher_apps.c` |
| **Logic in apps**: a document app with a `MAIN.HQ` next to its `APP.DD` runs that program in a PMP cell with no window of its own. `$$BT,"label",n$$` sends the cell the event `0x40000000 \| n` (read with `input()`); the cell's `doc_set(name, value)` sets a value that `$$VAL$$` and `$$BAR$$` of that document show before they look for a service. The cell is hostile: its pointers and strings are checked by the core, a value is plain text (never markup, never an action) and a cell can only ever reach its own document. The seeded **Counter** app is the example | `src/apps.c`, `src/dd_window.c`, `src/launcher.c`, `src/launcher_apps.c` |
| **Player, the sound studio**: an application with no code of its own, `/APPS/PLAYER/APP.DD`, one document laid out like the reference's studio: the track and its state, the position as a `$$BAR$$` (not clickable) with the time heard and the length (`audio.time`, `m:ss / m:ss`), the PLAY, PAUSE, STOP, `\|<<` and `>>\|` buttons that run `audio.*`, a 24-band `$$SPECTRUM$$`, a waveform `$$SCOPE$$` and an XY (mid/side) one, the technical lines (format, ring fill, underruns: all measured), and the tracks, a `$$LIST$$` of `files.music` in a tree that folds. Enter plays the selected row (PLAY is the first button), Up and Down choose. Closing its window leaves the sound playing; opening it again shows the same track; minimised, nothing is repainted. No file in `src/` names it except its text in the default-apps table | `src/launcher_apps.c` |
| **HD Audio**: tones, WAV files bit for bit, other rates resampled to the codec's, playback in the background with pause and position. **Audio and files services** for documents: a 64-track play queue (`audio.play`, `.pause`, `.stop`, `.next`, `.prev`; values `audio.title`, `.state`, `.pos`, `.time`, `.format`, `.ring`, `.underruns`), the sample source `audio.peek` (the frames of the DMA ring from the position the codec plays) and `files.music` (the `.WAV` files of `/MUSIC`, sorted); read only | `src/hda.c`, `src/wav.c`, `src/audio_shell.c`, `src/svc_audio.c`, `src/svc_files.c` |
| **Sound studio elements**: `$$SPECTRUM,"audio.peek",bands[,h]$$` (log-spaced bands from 25 Hz to 24 kHz, bars of lit segments coloured by height, peak marks that hold half a second and fall, frequency labels where those frequencies are, 0 to -60 dBFS) and `$$SCOPE,"audio.peek"[,w,h[,"xy"]]$$` (both channels from a rising zero crossing, or the XY picture). A new integer FFT (1024 points, radix 2, Q15 twiddles, Hann window; no `float` or `double`) runs on hart 0 at most 20 times a second, only while a track plays and such an element is on screen; each frame repaints only the elements' boxes, and when the ring is less than half full the frame is skipped so the audio is never kept waiting | `src/studio.c`, `src/dd_studio.c`, `src/dd_window.c` |
| **Keyboard and tablet** (virtio): US and Spanish layouts with dead keys, a pointer | `src/input.c` |
| **Console on the screen**: in its window or the whole screen, with line editing and history | `src/terminal.c` |
| **Framebuffer** (bochs-display) and the core's 8x16 font, Latin-1 and € | `src/display.c` |

## Quick start

Requirements (clang, lld, llvm, QEMU, Rust, Python): see the
[yesos-core README](https://github.com/yesos-project/yesos-core#readme).

```bash
git clone --recurse-submodules https://github.com/yesos-project/yesos-desktop && cd yesos-desktop
make prover-setup        # once (Z3, in core/tools/.venv)
make                     # yesos.elf (771 432 bytes, text 391 564 as `size` counts it: .text 268 KiB + .rodata 113 KiB; 757 096 and 385 236 before logic in apps)
make run-gui             # the screen in a window (UI=gtk, or UI=sdl): type there or in the terminal
make run                 # serial console only (Ctrl-A X to quit), sound via PulseAudio
make run AUDIO=none      # the same without sound (or AUDIO=pipewire, alsa)
make test                # tools/test_*.py: desktop, audio, display, input, window, files, fileops, ... services, player_audio, launcher, player, app_logic, widgets
```

The default apps (About, Counter with its `MAIN.HQ`, and the Player) are written to `/APPS` only when
the volume has no `/APPS` at all, so a disk that already has one does not
receive them. To add it there, with the system off, put the document in
the image with the injector (run by `test_player.py` on a disk that has an
`/APPS`, which then lists the Player and opens it):

```bash
python3 tools/test_player.py --print-document > PLAYER.DD      # the text of the PLAYER entry of src/launcher_apps.c
python3 core/tools/redsea_injector.py yesos_disk.img inject PLAYER.DD APPS/PLAYER/APP.DD
```

The same two commands replace an older `/APPS/PLAYER/APP.DD` (the injector rewrites a file of the
same name), which is how a disk made before the sound studio gets the new Player. There is
deliberately no upgrade path in the system.

Add an application in three lines (no rebuild; it is in the start menu and the dock the next time the menu opens):

```text
mkdir /APPS/HELLO
write /APPS/HELLO/APP.DD $$APP,"Hello",2$$ Hello, world.
apps
```

In the window, try `files`, then the arrows and Enter; `input layout es`
for a Spanish keyboard; `help` for everything else.

Design choices, a comparison with Linux, seL4, Zephyr and TempleOS, and what
is measured today: see the
[yesos-core README](https://github.com/yesos-project/yesos-core#2-design-choices).

## Desktop and windows

- **The Obsidian look**: a dark palette (`include/theme.h`), a pre-built
  wallpaper (a vertical gradient, three faint rings and the words `YesOS
  Desktop` centred horizontally, 40 pixels below the middle of the screen),
  windows with rounded corners (radius 8), a soft shadow 12 pixels wide, a gradient title bar and three round buttons
  (minimise, maximise, close), a top bar and a dock. The default screen is
  1280x720. The **maximise** button (or `window maximize <id>`) fills the work
  area below the top bar, 159x38 characters at 0,28; a second press puts the window
  back where it was. Everything is drawn by integer code in `src/surface.c`
  and `src/frame.c`, and every pixel is checked against a model in the tests.
- **Overlapping windows**, up to 8. Window 0 holds
  the console and cannot be closed; the file browser and the viewer open
  their own; `window new` and `window text` make plain ones.
- Each window keeps its **contents in its own buffer** off the screen
  (`Surface`). The screen is **composed** only where something changed:
  background, the windows from the bottom up, the pointer on top. Text
  written into a covered window shows only where it is visible, and what a
  moved or closed window covered comes back.
- A **press** on a window brings it to the front and gives it the focus
  (a lit title bar; the others are dim). The **title bar drags** it; the
  **red button** at its right closes it. Windows always stay whole on the screen.
  **Keys go to the focused window** if its program takes them, else to the
  console.
- **Resizing**: a window's grip, three diagonals in the bottom-right corner
  of its contents, drags its size in whole characters (or `window size`;
  at least 16 x 3, at most what fits the mode). The pixels that still fit
  are kept and each program re-lays itself out: the console keeps the text
  rows that end with the cursor's (and its size across mode changes), the
  browser and the viewer show as many lines as now fit, a plain window
  keeps its text top-left. An app's window keeps the size of its canvas.
- **The shell: top bar and dock** (`src/topbar.c`, `src/dock.c`, `include/shellbar.h`). Both are
  *panels*: windows with no frame that are not in the window list, drawn above the windows, on the
  wallpaper tinted once with the card colour (alpha 200 of 255) and kept in their own surface, so
  composing them is a copy. Their contents are DolDoc documents, so they use the same live elements as
  any document: polled at 10 Hz, a changing value repaints only its own box.
  - The **top bar**, 28 pixels high across the screen: the **YesOS** button (opens the start menu,
    brings it to the front if it is covered or minimised, closes it if it is the focused window), the
    focused window's title, then at the right three badges, each a `$$VAL$$` in an outlined pill:
    `Up 1h 05m` (the uptime in whole minutes), `Heap 6/128 MiB` (the kernel heap in use, rounded to MiB,
    over the heap's size: the ceiling of every allocation, not the RAM) and `Audio stopped` (the audio
    service's state, or `No audio` with no HD Audio device). The title is cut to the room left by the
    badges (36 characters at most); with no room for the YesOS button the left part is not shown. The
    wheel over the top bar or the dock does nothing (it does not scroll the window under them). The
    `dock.*` and `topbar.*` actions run only from the panels' own documents: a document on disk that
    names one is refused. A click on the uptime or heap badge prints the figures on the console and
    brings it to the front; the audio badge opens or raises the first app with the audio sprite.
  - The **dock**, centred 8 pixels above the bottom, 48 pixels high with rounded corners: one 32x32
    icon per entry of the start menu, in its order (Console, Files, then the apps of `/APPS`), and,
    after a separator, a generic icon for each window that has none (a document opened with `doc
    open`, a plain `window new`). A dot under an icon marks a running entry, minimised or not. A click
    opens the app, brings its newest window to the front, or restores it if minimised. The dock is
    rebuilt when a window opens or closes and each time the launcher scans `/APPS` (at boot and when
    the menu opens), so a new app shows there with the menu, not before. It holds (width - 136) / 40
    icons: 28 at 1280x720, 16 at 800x600. When there are more entries, the entries that do not run
    are cut from the end; an icon that stands for an open window (a running app, a generic icon) is
    kept.
  - The **widgets' column** (`src/widgets.c`, `include/widgets.h`): panels *below* the windows, 200
    pixels wide, 16 from the right edge and below the top bar, 12 apart, tinted and rounded like the
    dock: the clock panel (a 120-pixel `$$CLOCK$$`: face, ticks, hour, minute and second hands, `UTC`
    in it; only with an RTC) and the hart panel (`Harts` and a 56-pixel `$$GAUGE$$` per hart online,
    two a row, labelled `H0`..). A panel whose bottom would pass the dock's strip is not shown (at
    800x600 both fit; at 640x400 only the clock). A gauge's value 0..1000 lights its arc that far round
    and shows `N%` under it; any other value is a state shown as text under an empty ring. **Hart 0's
    load** is the share of each whole second (CLINT mtime) that hart 0 spends working: the time inside
    `product_poll` (audio, input, document polls, composing) plus whatever a gap between two passes of
    the main loop lasts beyond one 1 ms timer tick (the loop sleeps in `wfi` and the tick wakes it, so
    a longer gap is hart 0 busy elsewhere, such as a console command). It is about 3% idle under QEMU
    and reaches 85% while the console runs `barrett bench`. A cell hart is `busy` while an app runs on
    it, the worker hart while it runs a task, the key hart (hart 2) is `reserved`.
  - The **time badge** shows the Goldfish RTC's time (`14:05 UTC`, QEMU virt's `rtc@101000`), read at
    every poll; with no RTC (a reading before 2020) the uptime as before.
  - The dock's **backdrop plate**: a gradient from `THEME_RAISED` to `THEME_CARD` blended at 110 over
    its tinted ground, a `THEME_BORDER` outline following the rounded corners and a faint highlight
    along its top, drawn once into the ground when the dock is placed.
  - **Windows** stay below the top bar and whole on the screen; they may go under the dock (it is
    narrower than the screen), but fitting and maximising use the area between the two. The box left
    of the close box (a white bar) **minimises** a window: it is no longer drawn and takes no presses,
    and the focus goes to the window below; its dock icon restores it.
  - The **icons** are bitmaps made from the SVG sources in `art/icons/`: counter, terminal, files,
    audio, system, clock, logo, generic and info (`$$SP$$` and `$$APP$$` ids 1, 7 to 13 and 14).
    `tools/gen_icons.py` renders each with `rsvg-convert` at 32x32 and 16x16 into the generated,
    committed `src/dd_icons.c` (RGB and an alpha mask), so the build needs neither; `src/dd_sprite.c`
    blends the 32x32 one into a box at least that big and the 16x16 one into a smaller box, centred
    and cut to the box. Run `python3 tools/gen_icons.py` after changing an SVG (`--check` tells
    whether `src/dd_icons.c` is up to date).
- `desktop off` gives the whole screen to the console; `desktop on` puts
  the windows back. A mode change lays everything out again.
- Pixel rows are filled and copied with **yesmath**, the core's optional
  `math` module: RVV 1.0 vector code when the hart has V, word-wide scalar
  code otherwise, the same pixels either way (`math use scalar|vector`
  switches). `desktop bench` measures it. Retired instructions per pixel
  under QEMU `-icount -smp 1` (with several harts QEMU's counter adds them
  all; instructions, not cycles: a real chip is limited by memory):

  | | Before (C loops) | yesmath scalar | yesmath RVV |
  |---|---:|---:|---:|
  | Compose the whole screen, 1024x768 (plain background) | 6.39 | 4.13 | 0.43 |
  | Scroll the console's contents, 800x640 | 5.01 | 3.03 | 0.24 |

  Measured on the old plain look at 1024x768. The figures for the current look,
  at 1280x720, are in the table below.

  The audio ring is filled the same way (`ym_memcpy`).

- **Idle repaint**: with a document open and nothing changing, what the
  desktop spends. `desktop bench` prints it as *one idle poll*: retired
  instructions (`minstret`) for one pass of `dd_poll_now`, the 100 ms poll
  of `dd_poll` without its time limit, over every open, visible document
  (each live element read again, compared with what it shows, nothing
  repainted), the mean of 16 passes, with the element repaints and pixels
  composed in those 16 passes (both must be 0). Only meaningful under
  `-icount -smp 1`; `tools/bench_idle.py` boots that way with 8 tracks in
  `/MUSIC` (the player's list full, 8 rows), opens the player and runs it three
  times; `desktop bench` reads `/MUSIC` just before the passes, so its 2 s rescan
  cannot fall inside them and the three figures are the same. Measured:

  | | Instructions | Screen, windows |
  |---|---:|---|
  | YesOS Desktop, one idle poll (a pass every 100 ms, so 26 240 a second) | 2 624 | 1024x768, 2 windows (console and the player, stopped, 8 tracks listed); 0 repaints, 0 pixels composed. The same 2 624 at 1280x720 with the current look (table below) |
  | YesOS Desktop, composing the whole screen once, for comparison | 476 279 | 1024x768, the same 2 windows, plain look (the run made before the resolution change; the figures for the current look at 1280x720 are in the table below) |
  | `yesos-lab` `wm_render`, one call | 9 911 847 to 9 912 678 (7 samples) | 1280x720, 0 windows (its default desktop: gradient, grid, icons, two HUD widgets, top bar) |

  **Cost of the Obsidian look** (all figures from QEMU `-icount shift=0 -smp 1`
  with `tools/bench_idle.py`: instructions, not cycles; the same setup before and
  after: 2 windows, the console and the player, stopped, 8 tracks listed). Only
  rows with the same screen size are compared.

  | At 1280x720, 2 windows | Before (commit `f4ffe93`: plain background, flat windows) | After (this look) |
  |---|---:|---:|
  | Compose the whole screen | 502 007 (0.54 per pixel) | 2 624 934 (2.84 per pixel) |
  | Scroll the console's contents | 122 979 (800x640) | 119 907 (800x624) |
  | One idle poll | 2 624, 0 repaints, 0 pixels | 2 624, 0 repaints, 0 pixels |
  | One drag step (the console moved 16 pixels) | 757 935 instructions, 1 067 712 pixels composed | 4 672 811 instructions, 1 116 752 pixels composed |

  So composing the whole screen takes about 5.2 times the instructions and a
  drag step about 6.2 times; the drag step is the one that follows the pointer.
  Idle is unchanged: nothing is repainted. A drag step composes the window's old
  and new rectangles, each grown by the 12 pixel shadow, so at 1280x720 it
  composes 1 116 752 pixels here, more than the 921 600 of the whole screen
  (the two rectangles overlap). The test bounds it by those two grown
  rectangles (at most 1 095 881 pixels for the console at 3,3 moved 16 pixels,
  and at least both windows' own pixels): a step that composed the whole screen
  fails it, but it does not bound the step by the screen. The console was 100x39 characters then
  (40 rows plus its shadow margin did not fit above the old task bar at 720 lines); it is 100x36 with
  the top bar and the dock. At 1024x768 with 2 windows, before any look change, the whole-screen
  compose was 476 279 (0.60 per pixel) and the idle poll 2 624 (the run in the
  table above); that is a different screen size and is not used for a ratio.

  **Cost of the shell** (top bar and dock; the same `tools/bench_idle.py` run, 2 windows, the console
  and the player, stopped, 8 tracks listed, 1280x720):

  | | Before (task bar, commit `a0ede0b`) | After (top bar and dock) |
  |---|---:|---:|
  | Compose the whole screen | 2 624 934 (2.84 per pixel) | 2 545 569 (2.76 per pixel) |
  | Scroll the console's contents | 119 907 (800x624) | 110 683 (800x576) |
  | One idle poll | 2 624, 0 repaints, 0 pixels | 4 555, 0 repaints, 0 pixels |
  | One drag step (the console moved 16 pixels) | 4 672 811 instructions, 1 116 752 pixels | 4 534 006 instructions, 1 037 456 pixels |

  The panels are composed as plain copies of their own surfaces (the tinted wallpaper is made once,
  when they are placed), so the whole screen costs a little less than with the task bar, whose
  buttons were drawn at every compose; the console is three rows shorter, hence the smaller scroll
  and drag. The idle poll grows by the four live values of the top bar (title, uptime, heap, audio),
  read and compared at every pass; nothing is repainted. When a badge changes, only its pill is
  repainted: 2 040 pixels for `Audio stopped` (15x8 by 17), checked by `test_dock.py` through
  `doc status`.

  **Cost of the sound studio** (QEMU `-icount shift=0 -smp 1`, 1280x720, the console and the Player, one
  60 s track in `/MUSIC`; before: commit `452d546`, the old Player document):

  | | Before | After (the studio) |
  |---|---:|---:|
  | Compose the whole screen | 2 585 688 | 2 585 688 |
  | One idle poll, the Player open and stopped | 5 254, 0 repaints, 0 pixels | 6 715, 0 repaints, 0 pixels |
  | One drag step | 4 534 228 instructions, 1 037 456 pixels | the same |
  | One visualizer frame (a track playing) | - | 1 096 788 instructions, 96 192 pixels |

  The idle poll grows by the four new values (time, format, ring, underruns). A visualizer frame is
  `dd_viz_now`: the ring read at the play position (1 024 frames), one 1 024-point FFT, the 24 bands,
  and the three elements repainted and composed over their own boxes (576x96 + 488x72 + 80x72 =
  96 192 pixels); at 20 frames a second that is about 22 million instructions a second. Hart 0's load
  (`sys.hart.0`) reads 3.5% while a track plays with the studio on screen. Frames run only while a
  track plays and an element is on screen (not when stopped, paused or minimised: `doc status` counts
  them), and a frame is skipped, not delayed, when the ring holds less than half its 16 384 frames.
  `test_player.py` checks 0 underruns with the studio running and while dragging (QEMU's HD Audio
  model).

  **Memory** (QEMU with 512 MiB, 1280x720, the top bar and dock included): eight windows all
  maximised hold 29 066 720 bytes of heap (6 050 720 with the console alone, 6 269 408 with eight
  small windows, the console among the eight); each maximised window's contents are 159x38
  characters, 4 bytes a pixel. With the task bar it was 30 509 952 (159x41 characters), 5 804 368 and
  5 912 448. With the console alone the heap grows by 246 352 bytes: the panels' grounds and
  contents (2 x 1280x28 and 2 x 208x48 pixels, 4 bytes each: 366 592 bytes) and their documents, less
  the console's three rows (153 600 bytes); the shorter maximised windows save more than the panels
  cost. A ninth window is refused. Playing a track while dragging a
  window keeps the audio `underruns` at 0 under QEMU's HD Audio model.

  The 2 624 grows with the rows in the list. It is
  the `dd_poll_now` pass only: it does not include the per-loop input and timer
  work, nor the `files.music` rescan (a directory read, at most every 2 s, done
  before the passes). A hostile document is bounded too: 4 000 lists of 1 024
  rows over 64 tracks cost 574 057 instructions a pass (64 live elements, the
  rows that fit); they cost 614 570 215 before those limits. The screens
  are not the same, so these are not a ratio of like with like.
  What differs by design: the lab's main loop calls `wm_render` on every pass
  (it redraws the whole desktop whether or not anything changed: about 10.8
  instructions per pixel of 921 600), the desktop spends 2 624 instructions
  to find out that nothing changed and composes nothing. Method for the
  lab: a temporary copy of `yesos-lab` (not the repository) with minstret read
  around the `wm_render` call in `kernel/main.c`, mean of 512 calls printed
  to the console, booted with `-smp 1 -icount shift=0`, bochs-display, virtio
  keyboard and tablet and no input sent; `hartprof` (which counts per
  function and per hart, with no `-icount`) was not needed because the
  call count was one per loop pass and minstret is exact with one hart. The
  lab's repository was not modified.

```text
Desktop     desktop [status]   desktop on   desktop off   desktop move <x> <y>   desktop bench   desktop heap
            window [list]   window new <cols> <rows> <title>   window text <id> <col> <row> <rrggbb> <text>
            window front <id>   window move <id> <x> <y>   window size <id> <cols> <rows>   window close <id>
            window min <id>   window restore <id>   window maximize <id>
Apps        apps   apps run <name>   apps menu
```

## File browser and viewer

- `files [path]` opens a **browser** on a directory of the RedSea disk
  (through the VFS, which also shows the RAM file system in the same tree):
  `..` first below the root, sizes on the right, a selection bar and a
  status line.
- **Arrows, Home, End, Page Up/Down** move; **Enter or a double click**
  opens; **Backspace** goes up. A directory is entered; a **`.wav` file
  plays in the background** (the status line says when it has ended); any
  other file opens in the **viewer** if it is text (no NUL byte, at most
  1 MiB), else the status line says why not.
- **File operations**, the name typed in the status line (**Esc** cancels):

  | Key | Does |
  |---|---|
  | **F5** | copy a file, to a name in the same folder or a path such as `sub/copy.txt` |
  | **F2** | rename a file: on the RedSea disk a second name for the data, then the old one removed, so a power cut in between leaves both names and loses nothing |
  | **Delete** | delete a file or an empty folder, after Enter |
  | **F7** | make a folder |

  A name that exists or is not valid is refused; a folder that is not empty
  is not deleted (RedSea would leave its files behind).
- The **viewer** shows the lines cut at its width, tabs to 8 columns,
  control characters as `?`; the arrows, Page Up/Down, Home and End scroll.
- **Enter on a `.DD` file** (or `doc open <file.DD>`) opens a **DolDoc
  document** in a window of 72 x 24 characters, the last row a status line.
  Text in its colour (dark grey by default, readable on the paper), buttons
  with a bevel, underlined links, checkboxes with a check-mark or empty
  sprite (a click flips them), trees with a minus or plus sprite (a click
  folds them), `$$SP,"name",w,h$$` sprites (the bitmap icons `counter`, `torus`,
  `terminal`, `files`, `audio`, `system`, `clock`, `logo`, `generic`, `info`; any other name is an error),
  a bad tag as a red `[bad tag: ...]`. Sprites are cut to their box. After `$$JU,1$$` a paragraph (text up to a newline or a
  button, link or other element) is set justified by the Knuth-Plass line
  breaker: lines run to the margin, the spare pixels go to the first gaps,
  the last line stays left; a paragraph that starts after a button on its
  line, has a word wider than the window or over 512 words is wrapped as
  before. A text wider than the window breaks by character. The arrows, Page Up/Down, Home and End
  scroll. A button or link with `open:NAME` loads `NAME` from the
  document's folder in the same window; only a plain name is accepted (no
  `/`, no `..`, not empty), anything else is refused with a message in the
  status line and on the console. Any other action is a **service action**
  (`name` or `name arg`): a button runs `svc_act`, and an unknown action
  prints one console line and changes nothing. A binary file shows its text
  with `?` and error markers; a file over 256 KiB is refused with the reason.
- **Live elements** (`src/svc.c`, `include/svc.h`): a service is a table of
  named items with a value, a list provider and an action (32 items in all).
  `$$VAL,"name"[,chars]$$` shows the value in a box of `chars` characters
  (24 unless given; a longer value is cut to it and nothing is laid out
  again), `$$BAR,"name",width$$` a bar for a decimal value read as 0..1000
  (a negative or non-numeric value is 0, above 1000 is 1000), and
  `$$LIST,"name",rows$$` the rows of a provider with a click or Up/Down
  selecting one (the list scrolls inside its rows); a button's action gets
  the selected row as its argument unless it carries one, and Enter on a
  selected row runs the first button. A name with no service shows a red
  `[no service NAME]` in place. About ten times a second (`dd_poll`, from
  `product_poll`: one comparison when nothing is due, nothing at all when no
  window has live elements) the values of the windows that are not minimised
  are read again, and only an element whose value changed is repainted and
  composed, only its rectangle. `doc set <name> <value>` sets `shell.<name>`
  (16 values), `doc status` also prints the bound documents, the element
  repaints and the pixels composed.

```text
Files       files [path]   files list
Documents   doc open <file.DD>   doc status
            in the browser: F5 copy  F2 rename  Delete delete  F7 new folder  Esc cancel
```

## Apps in windows

A HolyQ program from the disk runs in a **PMP cell**: a hart whose locked
memory protection lets it see only its own code, data and a private
320x240 canvas, never the kernel, the screen or other windows (the core's
`kernel/cell.c`; its code is checked by the instruction verifier first).
`app run <file.HQ>`, or Enter on a `.HQ` file in the browser, starts it in a
window of its own, 40 x 15 characters, the size of the canvas.

- The app draws with `gfx_clear`, `gfx_rect`, `gfx_plot`, `gfx_text` and
  shows a frame with `gfx_present()`: the core hands the canvas to the
  desktop, which copies it into the window (`ym_memcpy`).
- Keys typed in the focused app window and presses in its contents are
  queued (16) for the app, which reads them with `input()`: a character
  (Enter 10, Backspace 8, Esc 27), an arrow (0x110001 up, 0x110002 down,
  0x110003 left, 0x110004 right), or 0x80000000 | x << 16 | y for a press at
  canvas pixel (x, y); 0 when there is none.
- `SleepMS` in an app does not hold the desktop: hart 0 keeps running and
  completes the sleep later.
- Closing the window stops the app. An app that ends on its own, faults
  (e.g. reading kernel memory: the PMP stops it) or hits the 10-minute
  watchdog keeps its window and last frame; the title says `(finished)`,
  `(fault)` or `(watchdog)`.

```text
Apps        app [list]   app run <file.HQ>
```

### Logic in a document app

An app that is a folder `/APPS/NAME/` can have a `MAIN.HQ` beside its `APP.DD`.
`apps run NAME` (or the Start menu) starts `MAIN.HQ` in a free cell first and
then opens the document; the cell has no window of its own. So that this
cannot leave a half-started app, the order is: no free cell, or a `MAIN.HQ`
over 64 KiB or one the compiler rejects, and nothing opens, with the reason on
the console (`this app needs a cell and cannot get one: all cells are busy`).
A plain document app needs no cell and opens whatever the cell is doing.

- **Events.** `$$BT,"label",n$$` (n a number, 0 to 0x3FFFFFFF; anything else is
  an error marker) sends the cell `0x40000000 | n`, which the program reads with
  `input()`. With no cell running (it ended, or the app has none) the button
  does nothing but a console line and a status-line message.
- **Values.** The program calls `doc_set("count", "12")`. The document's `VAL` and
  `BAR` named `count` show that text; the lookup is the document's own 16 values
  first, then the service table. Names are at most 63 bytes, values at most 63;
  a longer one is refused whole, not cut. A 17th name is refused with one console
  line, the 16 old names still update. Nothing is repainted by the call: it only
  stores, and the 10 Hz poll repaints the elements that changed, so a cell calling
  `doc_set` in a loop costs the desktop what the poll costs.
- **Text, nothing else.** A value is drawn as the characters it is. A value
  `$$BT,"x","sys.files"$$` shows as that text; it is not parsed and adds no button. A name
  that is a service or an action (`audio.stop`, `shell.pick`) is only a name in
  that document's table: it runs nothing and changes no service.
- **One document.** The cell and the document are tied together by the cell and
  the core's job generation (`cell_app_generation`). A later app on the same cell,
  a canvas app or another document's, can never write into an older document,
  and closing the older window never stops the newer app.
- **Lifecycle.** Closing the window stops the cell and frees it. If the cell
  finishes, faults or hits the watchdog first, the window stays, its values stay
  as they were, the status line says `app finished: values frozen` (or `fault`)
  and the console says so.

The example is `Counter` (`src/launcher_apps.c`, written to `/APPS` on a first boot):
an `Add` button, a `Reset` button and a `VAL`; its `MAIN.HQ` counts the events and
makes the text itself, since there is no formatting call in a cell: it packs the digits
into the 8 bytes of a string it owns.

## Keyboard and pointer

- **virtio-input** (PCI 1AF4:1052): QEMU's `virtio-keyboard-pci`,
  `virtio-tablet-pci` and `virtio-mouse-pci`, up to 4, each recognised by
  the event types it reports; polled from the main loop. Rewritten from the
  lab's driver: BARs from the core's PCI allocator (the lab used its own
  fixed window), rings in their natural layout (the lab's were packed, the
  bug that once made virtio-blk read torn indexes), the tablet's axis range
  read from the device.
- **Keyboard**: Linux key codes to UTF-8. Layouts `us` and `es` (Spanish:
  ñ, ¿ ¡, ç, º ª, AltGr for @ # | € [ ] { }, and dead keys: ´ ¨ ` ^ with a
  vowel give á ü à â …, with a space the accent itself). Shift, caps lock,
  keypad; Ctrl and Alt combinations type nothing. The layout is kept in
  `/input.cfg` on the disk and used again at the next boot.
- **Editing keys** reach the console as the escape sequences a terminal
  sends, so the core's line editor (cursor inside the line, the last 16
  commands with up and down) works the same from the window and from the
  serial port; in a window they go to its program.
- **Pointer**: an arrow at the tablet's position (axis 0..max scaled to
  0..width-1), or moved by a mouse; the pixels under it are put back when it
  moves, and all drawing happens under it.

```text
Input       input [status]   input layout us|es
```

## Console on the screen

Everything the console writes is also drawn on the display, in the
console's window or, with `desktop off`, on the whole screen: the core's
kprintf hook sees it, and the shell's echo of typed characters goes through
it too. 100x36 characters in the window (160x45 on the whole screen at
1280x720), with UTF-8, a cursor, scrolling, line wrap (backspace goes back
over it), tabs and the ANSI sequences the core prints (colours 30–37, clear
screen). `term off` leaves the screen to the `display` commands.

```text
Terminal    term [status]   term on   term off   term clear
```

## Display

- QEMU's **bochs-display** (PCI 1234:1111), found through the core's PCI
  enumerator, which assigns its BARs: the framebuffer (BAR0, 16 MiB) and the
  Bochs VBE "DISPI" registers (BAR2 + 0x500).
- 32 bits per pixel, 1280x720 at boot; `display mode` sets any mode the
  device accepts, read back from the registers (up to 4096x4096 and the size
  of video memory); a refused mode falls back to 1280x720.
- **Text** in the core's 8x16 font (`fonts/yesos-8x16.txt` in the core):
  ASCII, the Latin-1 letters of Spanish and the Western languages' accented
  vowels, and €; anything else is drawn as `?`. The font comes from the
  lab's (its own drawing in the style of the VGA font, not a copy) with real
  descenders for g j p q y and the accented letters added.

```text
Display     display [status]   display test   display clear [rrggbb]   display mode <w> <h>
            display print <x> <y> <rrggbb> <text>
```

## Audio

- **Intel High Definition Audio**, found through the core's `drivers/pci.c`
  and driven by polling. The codec is discovered, not assumed: its output
  converter and pin are found by asking it, and the amplifier is set to the
  step the codec reports as 0 dB, so the output level is exact.
- One stream, 16-bit stereo, from a DMA ring of 16384 frames (341 ms at
  48 kHz), at any rate the codec reports among 8–192 kHz (QEMU's: 16, 22.05,
  32, 44.1, 48, 88.2 and 96 kHz). The ring is filled before the DMA starts
  and kept full of silence while a sound drains, so old samples are never
  replayed.
- **Tone generator:** a 32-bit phase accumulator reading a 1024-point Q15
  sine table (`tools/gen_sine_q15.py`). Integer only.
- **WAV files from RedSea**: 16-bit PCM, mono or stereo. At a rate the
  codec has, the samples reach it unchanged. At one it lacks (8 or 11.025
  kHz, 24 kHz, 12 345 Hz...) they are **resampled** to 48 kHz, or above 48
  kHz to the next rate up the codec has, with yesmath's 8-tap windowed sinc
  (`ym_resample_sinc8`, 256 phases, integer only), one channel at a time.
  Measured (`test_audio.py`, recorded at 48 kHz): an 11 025 Hz mono file and
  a 24 000 Hz stereo one come out bit for bit as the same resampler computes
  on the host; their tones at 1000.00 / 1000.01 / 3000.01 Hz, SINAD 57.5,
  62.5 and 54.5 dB. Only upwards: a file above every rate the codec has
  (192 kHz in QEMU) is refused, since going down needs a lower cut-off.
  Every chunk size is checked against the file size; what cannot be played
  is refused with a message.
- **In the background** (`audio start`, and the file browser): the main loop
  keeps the ring filled (it runs every millisecond), so the desktop keeps
  working while it plays. One sound at a time. If the main loop is held up
  for longer than the ring, the DMA plays old samples: that is detected from
  the clock and counted as an underrun. `audio play` and `audio tone` wait
  until they have played.
- **Pisano counter:** beside the ring runs the Fibonacci recurrence modulo
  the ring size, which wraps after exactly one Pisano period,
  π(2^14) = 3·2^13 = 24576 steps, verified at init. It is telemetry: the
  samples are placed linearly.

- **Pause and position** (`audio_pause`, `audio_paused`, `audio_position`): a
  paused background sound plays silence and does not advance (the ring holds
  ~341 ms, so the silence follows after that); the samples after it continue
  with no loss. The position is the part of the file read so far, 0..1000.
- **Services** (`src/svc_audio.c`, `src/svc_files.c`; `svc get|list|act <name>`
  on the console calls the same items a document does). `files.music` lists
  the `.WAV`/`.wav` files of `/MUSIC` by name (byte order, at most 64, names
  under 64 characters); the listing is cached and read again at most every 2 s,
  so the 10 Hz poll does no work. `audio.play <row>` copies that whole listing
  into the queue (independent of any window; later changes to `/MUSIC` do not
  alter it) and plays from the row (the row of the paused track, same file by
  name, resumes it instead); with no row it resumes, plays the queue's current
  row, or starts at row 0. A file that fails to start is reported on
  the console and skipped; `audio.next` on the last track stops, `audio.prev`
  on the first restarts it. A track's end is a flag set by the `done` callback;
  the next file is read from the main loop (`svc_audio_poll`). Nothing writes.

```text
Audio       audio [status]   audio tone <Hz> <ms> [level %]   audio play <file.wav>
            audio start <file.wav>   audio stop
Services    svc get <name>   svc list <name>   svc act <name> [arg]
```

## Tests

Every suite boots the real image in QEMU. Screens are compared **pixel for
pixel** with pictures computed by the test (`screendump`), sound **bit for
bit** with what was written (QEMU records the output to a WAV file), and
input is sent through QEMU's QMP socket as the window would send it. For
the newer suites, faults were put in on purpose to see them caught (below).

| Suite | Checks | What it covers |
|---|---:|---|
| `test_desktop.py` | 18 | boot with the PMP proven, the console, nothing on the network, a file across a reboot, UTF-8 input, fsck, yesmath's self-check |
| `test_audio.py` | 48 | tones (duration, frequency, level, SINAD), WAV files bit for bit, other rates resampled (bit for bit against the host, SINAD), bad files refused |
| `test_display.py` | 23 | modes, test pattern, text in four colours, clipping, no display |
| `test_input.py` | 35 | both layouts exactly, editing keys, the layout across a reboot, pointer, clicks, wheel, the console on the screen |
| `test_window.py` | 146 | one and several windows: drags, raise, focus, close, a covered console, at most 8; rounded frames, shadows and round buttons pixel for pixel; maximise by button and by command; the screen after `desktop bench`, its idle-poll line, and its drag-step line (the pixels composed stay within the two window rectangles grown by the shadow); eight windows all maximised under 512 MiB with `heap_used` reported, every window still drawn and a ninth refused |
| `test_files.py` | 30 | browser and viewer, keys to the focused window, WAV files in the background |
| `test_fileops.py` | 24 | copy, rename, delete, new folder, every refusal, fsck, the disk after a reboot |
| `test_resize.py` | 13 | the console shrunk and grown (by its grip) with its text kept, a plain window grown and clamped, the browser re-laid out, an app's window fixed; pixel for pixel |
| `test_dock.py` | 86 | the shell: the dock lists Console, Files and the apps in the menu's order with their sprites, the whole screen with the top bar and the dock pixel for pixel; the badges against `uptime`, `desktop heap` and the heap bounds printed at boot and the audio service through play, pause and stop, a changing badge repainting only its own pill (`doc status`); icons opening, raising and restoring (no second window), the dots; a generic icon after a separator for a window with no entry, gone with it; a new `/APPS` folder in the dock after the menu opens or `apps` scans, not before; the menu with no icon; the YesOS button raising a covered or minimised menu and closing only a focused one; the badges as buttons; a document on disk refused the shell's actions; the wheel over the dock scrolling nothing; the title cut, never wrapped, at 640x480, and no left panel at 464x320; `No audio` with no HD Audio; with 30 apps, the idle ones cut from the end while a running app and a minimised generic window keep their icons |
| `test_launcher.py` | 78 | four boots: a `/APPS` of good apps (a hostile title, a title over 31 characters, an unknown and a missing sprite) and four things that are not apps (each skipped with exactly one console line); the Start menu pixel for pixel against the model, Start again and Escape closing it, a folder written while running listed the next time it opens, choosing Console, Files and an app (and `open:` staying in the app's folder), names with `/`, `..` or `$$` refused, every window in use, seven windows plus the menu; the default About, Counter and Player apps on a disk with no `/APPS` rebooted with the user's edit kept; 35 apps cut to 32, a menu taller than the screen cut and scrolled with the wheel; a disk with no RedSea volume |
| `test_player.py` | 82 | the player (the sound studio), end to end by clicks and keys through QMP: its document in `src/launcher_apps.c` equal to the one built from the grammar, no other file in `src/` or `include/` naming it; Start then Player; the window pixel for pixel (stopped, a row selected, paused with the bar at the held position, after a close and reopen, restored from minimised, at the end of a run); Play on the selected row, Pause toggling, Enter, Next, Prev, Stop; the progress growing; the window closed while a track plays (the sound goes on, no fault, the reopened window shows the same track); minimised (playback continues, `dd_repaints` stops); a track deleted after the queue was made (a console message, the next one plays); the last track ending (stopped, no title); `desktop bench` with the player open and nothing changing (idle poll: 0 repaints, 0 pixels); the codec playing 48 kHz at 40 000 to 56 000 frames per wall second; the injector procedure for a disk that already has `/APPS`; a player that does not open is a FAIL line; 4 drags of the window during playback with 0 underruns (QEMU's HD Audio model, not real hardware); Play on the paused track's row resuming it and on another row playing that row; one hart under `-icount`, a document of 4 000 lists of 1 024 rows within 800 000 instructions a pass and a `/MUSIC` over 128 entries reported once; the sound studio on a 1 kHz tone: format and length true, at most 20 frames a second each repainting only the three boxes, the spectrum on screen lighting the 1 kHz band at -6 dB with the far bands dark, the scope spanning the tone's amplitude, the XY scope a vertical line, 0 underruns, no frame when stopped or minimised, the idle studio pixel for pixel |
| `test_doldoc.py` | 74 | DolDoc windows pixel for pixel against a model of the layout and painting: `doc open` and Enter in the browser, checkbox and tree clicks, `open:` loading and its refusals (`..`, `/`, empty, sub-folders), scrolling with keys and the wheel (three lines a notch, clamped at both ends, a short document stays), clicks after scrolling and after dragging the grip, a binary file, memory given back on close; the bitmap icons at several sizes (and in a box under 16) and cut by the window edge, the sprite marks, justified paragraphs and their reflow |
| `test_services.py` | 57 | live elements pixel for pixel: markers for unknown services, repaint within 200 ms of exactly the element's rectangle, a value cut to its box, nothing repainted or composed for 3 s, BAR clamped (0, 500, 1000, over, negative, text), LIST by click and arrows with its ends, the selected row as an argument, Enter, an unknown action, a minimised window not polled and right when restored, `doc set` limits |
| `test_player_audio.py` | 44 | the audio and files services: `files.music` (only WAV files, sorted, an empty list with no `/MUSIC`, a deleted file gone within 2.5 s), the queue played in order bit for bit in the recording, a corrupt and a deleted file reported and skipped, pause inserting silence with no sample lost and the position held, stop, next on the last track, prev on the first and on others, bad and out-of-range rows, services that cannot write |
| `test_studio_host.py` | 16 | the sound studio on the host (ASan, UBSan): `studio_fft` against numpy at every size 2..1024 (worst 0.003% of full scale) and bit for bit against an integer model, cosines landing in their bin; `studio_power`, `studio_edge`, `studio_log2`, `studio_level` and `studio_bands` against their rules; 20 tones from 60 Hz to 15 kHz at 22 050, 44 100 and 48 000 Hz in their band at their level within 3 dB; 120 spectra and scopes (waveform and XY) pixel for pixel the model, nothing outside the surface; `dd_scope_take` and `dd_spectrum_step`; no `float` or `double`. Mutations caught: a twiddle off by one, the Nyquist test, the window's scale, the log2 correction, the colour thresholds, the trigger, the peak's fall, the side's sign, the channels' order |
| `test_widgets.py` | 34 | the widgets: `src/dd_widget.c` on the host (ASan, UBSan) against the clock and gauge model, 160 drawings pixel for pixel, nothing outside the surface; in QEMU the whole screen with the column and the dock's plate pixel for pixel, a gauge per hart (H2 reserved, H3 busy while an app runs and idle after), truth: `sys.time` and the clock against the host's UTC within 2 s (no `-icount`), the time badge, `sys.uptime` against `uptime`, `sys.ram.*` against the heap's boot line and `desktop heap`, hart 0's load low when idle and high under console commands; the clock repainting once a second and only its rectangle, nothing else composed; 800x600 and 640x400 (the hart panel hidden) |
| `test_doldoc_host.py` | 445 | the DolDoc parser, layout, line breaker and sprites, and the audio queue and music listing over a fake volume, built on the host with AddressSanitizer and UBSan: the 64 live elements of a document, a queue where no track starts stopping after one pass, Play before the poll saw a track end, resuming by name, the rescan at row 0; 20 000 fuzzed documents with out-of-memory injection, `dd_justify` against a brute force over every set of breaks, justified layout from the rules, `surf_line` and `dd_sprite` on surfaces ringed by guard words (clipping equals drawing on a larger canvas, any size or position is safe), the icons at 32 and 16 and in boxes under 16 against the bitmap model, `counter` and `info` names and `cross` refused, `src/dd_icons.c` regenerated identically when `rsvg-convert` is there |
| `test_app_logic.py` | 89 | logic in apps: the seeded Counter pixel for pixel through Add and Reset (one and two digits), a second app that needs the busy cell refused with a message and nothing opened while a plain document app still opens, close frees the cell; the events a cell reads exactly (`0x40000000 \| n`, n up to 0x3FFFFFFF, an n over it an error marker); a numeric button with no cell; a hostile cell's `doc_set` with pointers into the kernel, into its code, wrapping the address space, null, an empty name, 64-byte strings (all refused, once on the console, the kernel up), a value that looks like markup shown as plain text with no button, service names that run nothing, another document's VAL of the same name untouched; the 17th name refused once; a tight `doc_set` loop with the console answering within 0.3 s and the repaints and composed pixels bounded by the 10 Hz poll; a cell that finished or faulted leaving its window with frozen values, a canvas app and a second document on the same cell unable to write into the older one, and closing the older window not stopping the newer app; a BAR driven by `doc_set` ("500", a non-number, a negative); `open:` to another page with the cell running (values kept, a numeric button still reaching the cell); a `MAIN.HQ` that does not compile; the Start menu coming back with the reason when the cell is busy, pixel for pixel; a name filling the last bytes of the cell's arena refused; a `MAIN.HQ` that used to stop hart 0 while it compiled (a token nothing consumes, 3000 parentheses, 66 locals) ending in a compile error and a console that answers |
| `test_apps.py` | 19 | apps in cells: input events exactly, the window pixel for pixel, the console free while an app sleeps, close stops it, the PMP stops a hostile app |

Faults put in on purpose in the player's suite (each makes its check fail and was
restored): a button's action misspelled in the document and the word
"player" in another source file and in a comment of the table outside its
entry (the three source checks); Enter doing nothing (the Enter check and, with
the selection kept, Next and Prev after it); a minimised document still polled
(`dd_repaints` keeps growing); closing a document window stopping the audio
(the sound-goes-on and reopen checks); `desktop bench` reporting one repaint (the
idle-poll check of `test_window.py`); a busy loop of 600 000 iterations in
`compose` (the underrun check: 13, QEMU's model); an idle poll that repaints every element (the bench check: 64 repaints, 1 495 040 pixels); frames played counted twice in `hda_pump` (the rate check: 95 987 a second); a title of the app changed (a FAIL line, no traceback). The same loop with 6 000 000
iterations made the system too slow to finish the run at all.

<details>
<summary><b>Audio</b>: measured tones and WAV files</summary>

| Tone | Duration | Frequency | Level | SINAD |
|---|---|---|---|---|
| 1000 Hz, 50 % | 1500.0 ms (asked 1500) | 1000.00 Hz | −9.03 dBFS (expected −9.03) | 55.6 dB |
| 440 Hz, 25 % | 1000.0 ms (asked 1000) | 440.00 Hz | −15.05 dBFS (expected −15.05) | 55.0 dB |

Both channels are identical and there are no underruns. A SINAD (signal
against noise and distortion) of about 55 dB is what a 1024-point table read
without interpolation gives.

| File | Result |
|---|---|
| 48 kHz stereo, 0.5 s (a tone with noise on the left, full-range noise on the right, both extremes) | all 24000 frames bit for bit |
| 44.1 kHz mono, 0.5 s (a sweep and both extremes), in a second run recorded at 44.1 kHz | all 22050 frames bit for bit, on both channels |
| a text file; an 8-bit WAV; a chunk longer than the file; 12345 Hz; a missing file | each refused with its reason, no kernel fault |

</details>

<details>
<summary><b>Display</b>: what is drawn and compared</summary>

The black screen, the test pattern at 1024x768, 800x600 and 1280x720, a
solid colour, and Spanish text in four colours with a missing glyph (→) and
a line clipped at the right edge, all pixel for pixel. A 9000x9000 mode is
refused; without a display device the system boots, says so, and the
commands refuse cleanly.

</details>

<details>
<summary><b>Input</b>: what is sent and what arrives</summary>

| What is sent | Result |
|---|---|
| US layout: letters, shifted symbols, digits | the shell receives exactly the typed line |
| backspace, caps lock (and shift with it), Ctrl+H, Alt+H, keypad | `qq abcDEFg12+3*4-/.` |
| Spanish layout: ñ Ñ ¡ ¿, dead keys with vowels and with space, ç º ª, shifted digits, AltGr | `ñÑ¡¿?áÉüÜòî´´nçÇºª"·/=@#\|€[]{}+*<>-_;:ÑA`, exact |
| backspace after á and ñ | each removed whole |
| left, Home, End, Delete, up/down | the line edited as expected; history recalled |
| `input layout es`, reboot on the same disk | the boot says `layout es`; ñ and ó type as Spanish |
| tablet at 4 positions, corners included | the pixel expected from the axis range |
| clicks (left twice, right, middle), wheel 3 up 1 down | counted, at the pointer, all released; wheel 2 |
| pointer over a plain colour, moved, in the corner, text drawn across it | arrow on top, old place repainted, clipped |
| typed text, command output, two `help` (the screen scrolls) | the screen equals the serial stream replayed by the test's own terminal |

</details>

<details>
<summary><b>Windows</b>: the two stages and the faults it catches</summary>

| Stage | What is checked |
|---|---|
| 1 | the console's window at boot, dragged, moved from the console with text typed at the new place, small overlapping moves; presses outside the title bar move nothing; a drag past the edge stops with the window whole; `desktop off`/`on`; 800x600 |
| 2 | three windows, the newest on top and focused; a press on the console brings it over the others; `window front`; a window dragged over the console; text typed into the console under another window; the close box; the console's window cannot be closed; at most 8 windows; all closed again |

Faults put in on purpose (the newest: a drag step that composes the whole screen, a maximised window not drawn, a window surface twice the size: each fails its check): a background band left unpainted after a move
(3 comparisons fail, 98 350 pixels); window contents drawn straight onto
the screen instead of composed (4 064 pixels); the grey of a title bar one
step off (5 comparisons fail).

</details>

<details>
<summary><b>Files</b>: browser, viewer, background sound, file operations</summary>

`test_files.py` puts a text file (tab, UTF-8, a control character, a long
line, 60 lines), a binary file and WAV files on the disk and drives
everything with keys and the tablet: `docs/` entered with Enter, `hola.txt`
opened, the viewer closed by its box, Backspace back to `/`, `LONG.TXT`
opened with a double click and scrolled — each screen pixel for pixel. Keys
typed with the browser focused do not reach the console, and do after a
press on the console; `BIN.DAT` is refused as not text; `TONE.WAV` comes out
bit for bit. A 3-second WAV is started from the browser and, while it still
plays, the browser answers two keys (the screen is compared); it ends with
no underrun and comes out bit for bit; `audio stop` stops it early. With the
browser waiting while it plays, six checks fail; a tab width of 4 in the
viewer is caught (636 pixels).

`test_fileops.py` copies, renames and deletes with the keys and checks the
listing and the files' contents after each step; a name that exists, a name
with `/` for a rename, Delete then Esc, a folder that is not empty and
renaming a folder are refused; a copy into a new folder, the folder emptied
and deleted; the question in the status line pixel for pixel; `fsck` clean;
after a reboot the disk holds what it should. A rename that keeps the old
name makes 5 checks fail.

</details>

## Honest limits

- **Tested with QEMU's devices only**; a real board would need its own
  display, input and audio drivers.
- The console is the only window that takes text input as a command line.
- The dock holds (width - 136) / 40 icons (28 at 1280x720, 16 at 800x600; past that the idle entries
  are cut), the badges are fixed: the top bar is not configurable.
- The browser lists at most 64 entries per directory, and does not copy or
  rename folders; the viewer does not wrap lines.
- Timings in the tests include the console harness, which types 0.1 s per
  character, so a `svc get` takes about 2.5 s: a 6 s track really is over after
  a few of them. The codec's rate was checked against the wall clock under QEMU
  (48 kHz stream: 47 997 frames played per second; 44.1 kHz: 44 106) and
  `test_player.py` asserts it within 40 000 to 56 000.
- One sound at a time; a WAV file is read into memory whole (heap 128 MiB).
- A WAV started from the file browser or with `audio start` while the queue plays leaves the Player showing `stopped`; its Stop button still stops the sound.
- `files.music` looks at the first 128 entries of `/MUSIC` and lists at most 64 files; past 128 a console line says so, once.
- Widgets: time is UTC only (there is no time zone setting); the no-RTC path (a reading before 2020: no
  clock panel, the uptime badge) cannot be reached under QEMU virt, which always has its RTC, so it is not
  tested. `sys.ram.*` are the kernel heap (what every allocation comes from), not the machine's RAM: the
  core does not read the RAM size from the device tree. Hart 0's load counts the first millisecond of
  every gap between loop passes as waiting, so it is a lower bound; a synchronous cell run
  (`cell_run_program`) shows its hart idle, since hart 0 is blocked then and nothing repaints.
- A document keeps 64 live elements (VAL, BAR, LIST, CLOCK, GAUGE); the rest are red `[too many live elements]` markers. A LIST longer than the window is compared only for the rows that fit, so a change off screen shows when those rows come into view.
- "Repaint within 200 ms" in `test_services.py` proves that the poll fired: the harness reads the repaint count over the console, which takes longer than that, so it is not a measure of the latency.
- A document app's cell has a watchdog of 10 minutes (`APPS_TIMEOUT_MS`), like a canvas app's: its program is stopped then and the window stays with its values frozen.
- Size: the image's `.text` (268 KiB) and `.rodata` (113 KiB) are 381 KiB as `make` prints them (the ELF is 771 432 bytes); the core's README quoted 343 KiB, which was measured before the file browser, documents and apps existed. Logic in apps added about 5 KiB.
- Logic in apps: a cell has no formatting call and no memory access but its own data (numbers become text by hand, as the Counter does); an app with a `MAIN.HQ` needs a free cell, so under QEMU's 4 harts only one such app runs at a time; the cell's `doc_set` values are text, 16 names per document, and there is no way to read a value back or to change a document's layout from the cell.
- Apps: one per cell hart, so one at a time under QEMU's 4 harts (harts 0-2 are the kernel, a helper and the key hart); no sound from an app (its beeps go to the console speaker), no app windows larger than the 320x240 canvas.
- Only the boot hart draws on the screen; output of the other harts reaches
  the serial port only (counted as "dropped" by `term`). No scrollback.
- No Ctrl shortcuts, no keyboard LEDs; the font has no glyphs beyond
  Latin-1 and €.

## A note on "EML" audio

The audio processing in `yesos-lab` labelled "EML" (resampler, dither,
limiter) turned out to be conventional fixed-point code: it uses none of the
EML number system. It was brought over and measured once (yesos-desktop
commit `d900e40`) and then taken out again. The EML number system itself
(`eml64_t`, logarithmic) is evaluated in `yesos-lab` first, for accuracy and
instruction cost; it comes here only if it measures as worth having.

## Support YesOS

YesOS is developed in the open and funded by donations. They pay for
development time and for real RISC-V boards, so the missing storage and
network drivers can be written and tested outside the emulator.

[Donate on Liberapay](https://liberapay.com/yesos-project/donate)

## License

MIT. In memory of Terry A. Davis (1969–2018).

YesOS is inspired by his TempleOS (its HolyC became HolyQ here, and the
RedSea filesystem) and is not affiliated with it.
