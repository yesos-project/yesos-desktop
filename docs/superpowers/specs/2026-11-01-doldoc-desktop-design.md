# DolDoc desktop: design

Date: 2026-11-01. Status: awaiting approval.

## Intent

YesOS Desktop should become a desktop that is usable like any other, and
adding an application to it should be easy. Reinaldo's meaning of "scalable"
is exactly that: easy to add applications, not adapting to other screens or
machines.

Today an application is a HolyQ program that draws pixel by pixel on a fixed
320x240 canvas, so every button, list and menu is written by hand. The old
desktop in `yesos-lab` had a different problem: `doldoc/window.c` (7 321 lines)
has 17 fixed window types, each with hand-written drawing, so a new application
meant changing the window manager. It also repaints the whole screen on every
`wm_render`, with no record of what changed.

The design keeps the lab's good ideas and leaves out `window.c`: the DolDoc
engine becomes the way interfaces are built, on top of the windows Desktop
already has. An application is a folder on disk. The first real application is
the media player, rebuilt in this model, as the proof that the model works.

## Goals

1. A DolDoc engine in Desktop that draws on a window's `Surface` and repaints
   only when something changed.
2. An application is a folder under `/APPS`; putting one there makes it appear
   in a start menu with no rebuild.
3. DolDoc documents can show live values, progress bars and lists, and their
   buttons can trigger actions.
4. A media player that is an application folder, not code in the window
   manager: playlist, play/pause/stop, progress bar, using the audio that
   Desktop already has (WAV).
5. Applications that need logic can have it in HolyQ, isolated in a cell.

## Non-goals

- Porting `doldoc/window.c`, or its HUDs, sentinels, lock screen or cockpit.
- Video: the lab's Audio Studio plays audio only.
- Porting the lab's audio visualizer in this project.
- Adapting to other resolutions or hardware beyond what Desktop does now.
- Custom icon files: applications pick a built-in sprite.
- Installing `.ypk` packages into `/APPS` (possible later; see Decisions).
- MP3. It is a separate project; see Constraints.

## Anti-goals: failure even if it works

- Applications need to be compiled into the image, or need changes to
  `desktop.c`, to appear in the menu.
- A document or application on disk can crash, hang or corrupt the kernel.
- Desktop repaints when nothing changed, or the repaint work brings back the
  lab's full-screen cost.
- Any desktop code reaches the NAS or Security images.
- Anything is documented as done without a test. Simulations are labelled as
  such, and performance figures are measured, not assumed.

## Constraints

- **Integer-only kernel, checked at every build.** The lab's player uses
  `minimp3`, which uses floating point, so it cannot be ported as it is. MP3
  needs a fixed-point decoder, which is why it is its own project.
- **One cell in the usual QEMU setup.** With `-smp 4` only hart 3 is a cell, so
  only one HolyQ application runs at a time. Documents without logic must
  therefore not need a cell, and the player must be such a document.
- **`WIN_MAX` is 8.** Unchanged in this project.
- **Cell canvas and memory are fixed:** 320x240, 512 KiB per cell (64 KiB code).
- **All parsing of `.DD` files happens on hart 0, with full privileges.** Files
  on disk are untrusted input.
- **Everything in the repos is in English.** Changes to the core are made in
  `yesos-core`, then the submodule moves in all three products.
- **NAS and Security stay free of it:** new symbol prefixes join
  `FORBIDDEN_SYMBOLS` in both Makefiles. Code that lives in the core must be an
  optional module.
- **No RISC-V board:** everything is tested under QEMU, and the docs say so.

## What already exists

- Desktop: `Window` with `on_key`, `on_click`, `on_close`, `on_resize`; its own
  off-screen `Surface`; `desktop_show`; composition only where something
  changed; `composed_px` counter; `desktop bench`; task bar; file browser
  (Enter on a `.HQ` runs it, `src/files.c:193`); `audio_start_file`, `hda_cancel`,
  `hda_state()->underruns`; the wheel is read in `src/input.c` but not delivered
  to window programs.
- Surfaces offer fill, glyph, text, scroll and blit, but no lines or circles.
- RedSea paths go up to 223 characters and directories exist, so `/APPS/NAME/`
  is fine.
- Lab engine: `doldoc.c` (490 lines), `doldoc_knuth_plass.c` (215),
  `doldoc_bezier.c` (789).

## Known defects in the lab engine

The port is a rewrite guided by the lab code, not a copy:

- `doldoc_render` mixes layout with drawing and calls global `gfx_*`.
- Justification is not wired in: `$$JU,1$$` sets a flag nothing reads, and
  `kp_tropical_justify` is never called from the renderer.
- `doldoc_check_click` changes state and plays sounds during the hit test.
- Tags are cut at 63 characters without warning, checkbox ids are one digit,
  and unknown tags vanish silently.
- There is no scrolling: drawing stops at the bottom of the window.
- `doldoc_bezier.c` holds desktop icons, a clock and gauges unrelated to
  documents, and depends on `gfx_*` line and circle primitives.

## Design

### Engine (`src/doldoc.c`, prefix `dd_`)

Three separate steps:

- **Parse:** `.DD` text to a list of entries. Keeps the lab's `$$...$$` syntax
  and its tags: colours, `BT`, `LK`, `CB`, `TR`, `SP`, `JU`. Bounded in document
  size, entry count, tag length and nesting. A malformed tag shows as a visible
  error marker rather than vanishing.
- **Layout:** positions from the window width. Runs on load, on resize and when
  a tree folds. Knows the document's full height.
- **Paint:** draws the visible range into the window's `Surface`, then
  `desktop_show`. Never runs on a timer by itself.

Hit testing is a pure lookup. State changes happen in the click handler, which
then repaints. The window program plugs in through the existing `Window`
callbacks, so `desktop.c` gains no document knowledge. Scrolling uses the
keyboard (arrows, PageUp, PageDown) and the wheel, which means delivering wheel
events to window programs. Resizing reflows through `on_resize`.

A new Surface primitive for lines is added as the sprites need it. Only the
sprites used by documents and the menu are ported.

Justification with Knuth-Plass is wired in for real, as the last step of the
engine phase. It stays opt-in: off by default, on with `$$JU,1$$`.

### New document elements

- `$$VAL,"name"$$`: text bound to a named value.
- `$$BAR,"name",width$$`: progress bar bound to a named value, 0..1000.
- `$$LIST,"name",rows$$`: selectable list bound to a named provider.
- A button or link has an action string. Clickable targets are `open:FILE.DD`
  (another document in the same application folder; absolute paths and `..` are
  rejected) or a service action such as `audio.pause`.

### Services

A service is a table in Desktop that names its values, list providers and
actions. It is the only route from a document to the system.

Values are polled at about 10 Hz only for documents on screen, and a document
is repainted only if a bound value differs from what it shows, and then only
that element. A minimised window is not polled.

Version 1 has two services, and neither can change or delete anything on disk:

- `audio`: `audio.title`, `audio.state`, `audio.pos` values; `audio.play`,
  `audio.pause`, `audio.stop`, `audio.next`, `audio.prev` actions.
- `files`: a read-only list provider of files in a folder by extension.

Pausing needs new work in Desktop's audio, which today has only start and stop.
Seeking is not in version 1: the bar shows progress and clicks on it do nothing.

### Applications (`src/launcher.c`, prefix `launcher_`)

```
/APPS/PLAYER/
    APP.DD      required: interface, and metadata on its first line
    MAIN.HQ     optional: logic, runs in a cell
```

The first line of `APP.DD` is `$$APP,"Player",sprite$$`. Folders are scanned at
boot and whenever the start menu opens; a folder with no valid `APP.DD` is
skipped and reported on the console.

The start button sits at the left of the task bar. The menu is itself a DolDoc
document generated from the scan, so the menu proves the engine too, and it also
lists built-ins: console and file browser. Enter on a `.DD` in the file browser
opens it in a document window. Default applications are written to `/APPS` on
first boot if the folder does not exist.

### HolyQ logic

An application with `MAIN.HQ` runs in a cell, and its document stays on hart 0.
Two additions to the core, in the existing RPC mechanism:

- A new `CELL_RPC_DOC_SET`: the cell sets a named value in its document,
  through a product hook like the frame hook. Names and sizes are bounded and
  copied out of cell memory before use.
- A new `CELL_IN_ACTION | n` input event for `$$BT,"label",n$$`, read with the
  existing `input()`.

The cell cannot reach services; only documents can. If the one cell is busy,
launching such an application shows a clear message in the status of the menu.

### The player

`/APPS/PLAYER/APP.DD` with no `MAIN.HQ`: a list of `.WAV` files from `/MUSIC`,
title, state, progress bar, and buttons, all through the `audio` and `files`
services. `audio.play` plays the list's selected row, and the audio service
keeps the list it was started from, so `audio.next` and `audio.prev` work
without the window. When a track ends, the next one starts; after the last one
it stops. Audio keeps playing when the window is minimised or closed; stopping
is an explicit action.

## Phases

Each phase ends with passing tests and is usable on its own.

1. **Engine:** parse, layout, paint, clicks, trees, scrolling, resizing,
   `.DD` from the file browser, justification.
2. **Elements and services:** `VAL`, `BAR`, `LIST`, actions, polling; pause.
3. **Applications:** `/APPS`, scan, start menu, default apps.
4. **Player.**
5. **HolyQ logic:** the core additions and one example application.

MP3 in fixed point comes after, with its own design.

## Testing and measuring

The project's habits apply:

- `tools/test_doldoc.py` under QEMU, pixel for pixel against a Python model,
  like `test_window.py`, with events injected by QMP. Further suites for the
  menu and the player. `test_taskbar.py` and its model change with the start
  button.
- Host fuzzing of the parser and layout with ASan and UBSan traps, like
  `test_memops.py`, including the action path checks.
- Each new check gets a mutation that makes it fail, and any mutation that
  fails to fail is recorded.
- **Repaint checks:** with a document open and nothing changing, `composed_px`
  stays flat over a set time. A progress change composes no more than the
  bar's area.
- **Performance:** an idle-repaint figure from `desktop bench` under `-icount
  -smp 1` (`minstret` is only meaningful with one hart), and the same for the
  lab's `wm_render`, so the comparison with `window.c` is measured.
- **Audio:** `hda_state()->underruns` stays at 0 while dragging a window during
  playback. This is QEMU, and the docs must say so.
- All suites in all repos pass, build has no warnings, Z3 proof OK, forbidden
  symbols checked, sizes reported in the READMEs.

## Decisions made by the designer, not by Reinaldo

- `.DD` keeps the lab's `$$...$$` syntax rather than TempleOS's single `$`.
- Desktop gets its own `launcher` instead of the core's `packages` module:
  `app_registry` caps at 8 apps, is console-oriented, always launches into a
  cell and is not in Desktop's `CORE_MODULES`. `.ypk` could unpack into `/APPS`
  later.
- Documents without logic need no cell. That is what makes the player possible
  next to a HolyQ application with one cell.
- Services are read-only towards the disk in version 1, because a document is
  untrusted and clicking it should not be able to destroy data.
- The audio engine stays in Desktop's `src/`, in the kernel.
- Player music folder `/MUSIC`; polling at about 10 Hz; audio keeps playing
  after the window closes.
- Priority over the cell verifier hardening was Reinaldo's call in conversation,
  but phase 5 widens what cells can ask for, so that hardening should come
  before or along with phase 5.

## Left to the builder

Exact limits for documents, the file split inside `src/`, the entry structure,
the wheel event plumbing, menu look, the text of error markers, and which
sprites to port beyond those the first documents use.
