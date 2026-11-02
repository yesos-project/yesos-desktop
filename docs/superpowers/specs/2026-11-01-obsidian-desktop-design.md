# Obsidian desktop: design

Date: 2026-11-01. Status: awaiting approval.

## Intent

YesOS Desktop works, but it looks flat. Reinaldo saw the interface of the old
tree at `/home/reinaldo/VMs/YesOS-source GUI RISC-V` ("the reference") and wants
that one: its dark colours, its icons, and everything it can show. He asked for
"a clean project, from less to more": written new rather than copied, and grown
in small steps that each leave a working desktop.

The reference looks good but is not built well. Its `doldoc/window.c` draws
every application by hand and repaints the whole screen, and some of what it
shows is invented. This project keeps its appearance and rebuilds it on the
DolDoc desktop, where an application is a folder and a document says what is on
screen.

A capture of the reference, booted from its prebuilt kernel, shows: a top bar
with status badges, a centred floating dock, dark windows with a gradient title
and three round buttons, a clock and a hart gauge on the right, faint rings on
the wallpaper, and a player with a 24-band spectrum and an oscilloscope.

## Goals

In order, from less to more:

1. The Obsidian look: colours, wallpaper, rounded windows with shadows, round
   buttons, 1280x720.
2. The shell: top bar and dock replace the task bar.
3. Desktop widgets: analog clock and hart gauge, with real values.
4. The player as a sound studio: spectrum and oscilloscope from the real audio.
5. Monitors for memory, disk and system, as ordinary applications.

Every phase ends with passing tests and a desktop that could be left that way.

## Non-goals

- Copying `window.c`, or any fixed window type.
- Wi-Fi, Bluetooth, NAS, audit, backup and cockpit windows.
- The lock screen and PIN: credentials need their own design.
- Top bar menus for the focused application.
- 3D, raymarching and games.
- MP3: still its own project.
- Other resolutions as a feature. The layout follows the screen size, but only
  1280x720 is tested.
- User themes or settings.

## Anti-goals: failure even if it works

- **Anything on screen that is not true.** The reference hardcodes its hart
  gauge (22, 78, 8, 15, 30 in `draw_desktop_background`) and shows badges and
  figures such as `EW:GUARD` and `THD+N < 0.0008%` that nothing measures. A value
  here is measured, or it is not shown.
- The new look brings back full-screen repaints, or repaints when nothing
  changed.
- Audio underruns while dragging a window or while the visualizers run.
- Adding an application needs a change to `desktop.c` or a rebuild, as before.
- A new kind of application window type appears in the window manager.
- A document on disk can crash, hang or corrupt the kernel, as before.
- Any of it reaches the NAS or Security images.

## Constraints

Everything in the DolDoc desktop design still applies: integer-only kernel,
parsing on hart 0 of untrusted files, services as the only route from a document
to the system, services that cannot write to disk, `WIN_MAX` 8, one cell in the
usual setup, English in the repos, tests under QEMU with no board, and new symbol
prefixes added to `FORBIDDEN_SYMBOLS` in NAS and Security.

Also:

- The core has no wall clock; timers are uptime only. QEMU's `virt` machine has a
  Goldfish RTC, which the reference read.
- The core font (8x16) stays. It descends from the reference's.
- Performance figures come from `desktop bench` and `-icount -smp 1`, like the
  current ones.

## What exists to build on

- `Window` with callbacks and its own `Surface`; composition by zones;
  `composed_px`; `desktop bench`.
- Surface primitives: fill, glyph, text, line, scroll, blit.
- DolDoc parse, layout and paint; `VAL`, `BAR`, `LIST`; services polled at about
  10 Hz only for visible documents; repaint per element.
- `launcher` scans `/APPS`; `dd_sprite`; `DESKTOP_BG`, `WIN_*`, `TASK_*` colours
  in `include/desktop.h`.
- `hda_state()` with `underruns`; the audio queue in `svc_audio.c`.
- `MemStats` in the core; per-hart `work_iterations`, `cycles_executed` and
  `state` in `HartControlBlock`.
- In the reference: palette in `include/graphics.h`, 26 vector icons in
  `doldoc/doldoc_bezier.c`, drawing recipes in `graphics/draw2d.c`, an
  integer-only visualizer in `kernel/audio_visualizer.c` and integer FFT in
  `eml/eml_fft.c` (no `float` or `double` in either).

## Design

### Principle

The window manager learns to draw better and to host panels. It learns nothing
about clocks, music or memory. Those are document elements fed by services.

### Phase 1: the look

**Palette.** The reference's Obsidian colours, as named constants in one header:
deep `0x080D1A`, card `0x0F172A`, raised `0x1E293B`, border `0x334155`, text
`0xE2E8F0`, muted `0x64748B`, accent cyan `0x38BDF8`, plus its ruby, amber and
emerald for the window buttons. DolDoc's default text and paper change with it,
and the document colour names map to values readable on dark.

**Screen.** 1280x720, positions derived from the screen size.

**New Surface primitives,** all integer: alpha fill, vertical gradient, filled
circle, rounded rectangle, and blitting through an alpha mask.

**Wallpaper.** Vertical gradient, three faint rings and a quiet watermark. It is
drawn once into its own surface and only blitted after that.

**Windows.** Radius 8, a soft shadow, a gradient title bar 26 pixels high, a thin
highlight line, a border brighter on the focused window, and round minimise,
maximise and close buttons on the right. Maximise is new and real: it fills the
area free of the bar and dock, and a second click restores. Consoles and the file
browser go dark too.

**The cost rule.** Shadows and corners never run a blur per frame. Masks are
computed once per radius and shadow size, and a window's frame is cut into
corners and edges, so composition is table lookups. The dirty zone of a window
grows by its shadow margin. Alpha is confined to the frame; contents stay opaque.

### Phase 2: the shell

**Panels.** A panel is a `Window` with a flag: no frame, anchored to the screen,
no focus by clicking on its background, not in the window count, below all
windows or above them according to the panel. Its contents are a DolDoc document
built into the image. This one addition serves the top bar, the dock and the
widgets. Panels are not read from disk in this project. They live in their own
small array and take no slot from `WIN_MAX`.

Panel surfaces stay opaque, like all contents. "Translucent" means painted once
against the wallpaper: a card is the wallpaper blended with a fixed tint and kept
in the panel's surface, so nothing is blended per repaint. Top bar and dock stay
above windows and windows never show through them, so the effect holds.

**Top bar.** From the left: a `YesOS` button that opens the existing start menu,
then the focused window's title. From the right: uptime or time, `RAM`, audio
state. Each badge is a `VAL` in its own outlined pill. Clicking one is an action
like any other button.

**Dock.** Centred at the bottom, floating, translucent over the wallpaper, one
icon for each built-in and each application from the `/APPS` scan, in menu order,
as many as fit. A dot marks what is running. A click opens the application or
raises its window, and restores it if minimised. A window with no entry, such as
a `.DD` opened from the browser, gets a generic icon after a separator. The task
bar is removed, since the dock now does its job, and the dock rescans whenever
the menu would.

**Icons.** The reference's icons are redrawn cleanly in `dd_sprite` as they are
needed, at 32x32, using the new primitives: terminal, files, audio, system,
clock, logo first. An application still chooses a built-in sprite by number in
`$$APP$$`, so existing numbers keep their meaning.

### Phase 3: widgets

A right-hand column of panels, below all windows.

- **`$$CLOCK$$` element:** an analog face with hands, repainted once a second.
  Time comes from the Goldfish RTC, read by a small driver in Desktop's `src/`.
  With no RTC, the panel is not shown. There is no time zone setting, so time is
  UTC and says so. The top bar shows that time when there is an RTC, and uptime
  otherwise.
- **`$$GAUGE,"name",size$$` element:** a ring for a value from 0 to 1000.
- **`sys` service,** read-only: `sys.time`, `sys.uptime`, `sys.ram.used`,
  `sys.ram.total`, `sys.hart.N`.

`sys.hart.N` must be measured. Hart 0's load is the share of time its main loop
spends working rather than waiting; a cell hart's is whether it is running a job.
Harts that do nothing are shown as such. If a hart cannot be measured honestly,
the gauge shows its state, not a percentage.

The gauge has one ring per hart that exists (the reference's four, with `-smp 4`).
The key hart is a ring marked reserved, with no activity figure: nothing about
what it does leaves it, and `sys.hart.N` reports only that role.

### Phase 4: the sound studio

`/APPS/PLAYER/APP.DD` is redesigned to look like the reference: track, progress,
transport buttons, tracks list, and two new elements.

- **`$$SPECTRUM,"name",bands$$`:** 24 logarithmic bands with peak marks.
- **`$$SCOPE,"name"$$`:** the waveform.

A new `audio.peek` source gives both the samples being heard, written from the
real ring. The analysis is a new integer FFT, written with the reference's as a
guide, on hart 0. It runs only while a track is playing and such an element is on
screen, at no more than 20 Hz, repainting only its own rectangle. The audio
service never waits for it: if there is no time, a frame is skipped.

The studio's technical lines are real values: format, rate, ring fill, underruns.
Its claims about distortion and jitter are not ported.

### Phase 5: monitors

`/APPS/MEMORY`, `/APPS/DISK`, `/APPS/SYSTEM`, each just a document on a service,
which is the proof that the model scales. One new element, `$$GRAPH,"name",w,h$$`,
keeps a short history of a value. `sys` gains the disk figures that RedSea
already knows. A network monitor needs a network Desktop may not have, and is out.

## Phases and order

Each phase is one plan, built and reviewed on its own, and the next starts only
after Reinaldo has seen the last one running. Stopping after any phase leaves a
finished desktop.

## Testing and measuring

- The pixel models in `test_window.py`, `test_taskbar.py`, `test_files.py`,
  `test_doldoc.py`, `test_launcher.py` and `test_player.py` are rewritten for the
  new look in the phase that changes it. They stay pixel for pixel, with their
  masks computed in Python from the same rules.
- `test_taskbar.py` is replaced by a dock suite in phase 2.
- Host tests under ASan and UBSan for the primitives and for the new elements and
  tags. FFT checked against a Python reference on known tones.
- A mutation for each new check, as before.
- **Repaint:** with nothing changing, `composed_px` stays flat, with panels on
  screen. The clock composes no more than its own rectangle, once a second. The
  visualizers compose no more than their rectangles.
- **Performance:** `desktop bench` reports idle cost, one drag step and, from
  phase 4, one visualizer frame. Each is compared with the figure before the
  phase, and the comparison goes in the README.
- **Memory:** eight maximised windows, the wallpaper, panels and masks all fit in
  the usual 512 MiB. This is measured in phase 1. If a window surface cannot be
  allocated, the window keeps its old size, as a failed resize must.
- **Audio:** `underruns` stays at 0 while dragging during playback, with the
  visualizers on, under QEMU, and the docs say so.
- **Truth:** a check that fails if a known value on screen differs from the
  kernel's figure: RAM, uptime, RTC time against the host, format and rate. The
  RTC check runs without `-icount`, with a tolerance of 2 seconds.
- All suites in all repos pass, no warnings, Z3 proof OK, forbidden symbols
  checked, sizes in the READMEs, a new `docs/screenshot.png`.

## Decisions made by the designer, not by Reinaldo

- "Clean" is read as written new on the existing DolDoc desktop, in `yesos-desktop`,
  not as a new repository. The work starts on a new branch from `doldoc-desktop`,
  whose merge is still Reinaldo's decision.
- Only true values. The reference's decorative badges are dropped.
- The dock replaces the task bar rather than sitting next to it.
- The maximise button is real, not decorative.
- Top bar, dock and widgets are built-in documents, not read from disk.
- The RTC driver stays in Desktop's `src/`, so the core does not change for it.
- 1280x720 becomes the default, up from 1024x768.
- Icons redrawn as needed, not all 26 at once.
- The visualizers run on hart 0, not on a dedicated hart, because audio already
  lives there. Hart 1 is the only other candidate, since hart 2 keeps the vault
  key and hart 3 is the cell. If phase 4's figures show this hurts, moving them to
  hart 1 is a change to that phase.
- Dock and widgets look translucent but are opaque, as described under Panels.
- Time is UTC, with no time zone setting.
- The key hart appears in the gauge as reserved, with no activity.
- The first plan covers phase 1 only. The panel and surface decisions above are
  fixed now so that phase 1 does not paint phases 2 to 4 into a corner.

## Left to the builder

Exact sizes and spacing not stated here, mask storage, the split of files, how
panels order against windows, how many dock icons fit, the wording of badges, the
FFT size, and how hart 0's load is sampled.
