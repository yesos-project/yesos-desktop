# DolDoc Desktop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make DolDoc documents the way YesOS Desktop builds interfaces, so that an application is a folder in `/APPS`, proven by a WAV player built that way.

**Architecture:** A pure parser and layout (compiled on the host too, for fuzzing), a painter onto a window's `Surface`, and a window program using the existing `Window` callbacks. Documents reach the system only through a table of named services. Applications are found by scanning `/APPS`; optional HolyQ logic runs in a cell.

**Tech Stack:** C (freestanding, integer only), clang, QEMU `riscv64`, Python 3 with numpy for tests over QMP, clang ASan/UBSan on the host.

**Spec:** `docs/superpowers/specs/2026-11-01-doldoc-desktop-design.md`

## Global Constraints

- Integer-only kernel: no floating point anywhere in the image (checked at every build).
- All repo text in English: code, comments, console messages, tests, READMEs, commits.
- Commits only as `yesos-project <334793934+yesos-project@users.noreply.github.com>`; check `git log --format='%an <%ae>'` before any push.
- Core changes are made in `yesos-core`, committed there first, then `core` moves in NAS, Security and Desktop.
- New Desktop symbols use the prefixes `dd_`, `svc_`, `launcher_`; all three join `FORBIDDEN_SYMBOLS` in `yesos-nas/Makefile` and `yesos-security/Makefile`.
- No Spanish text and no emoji in repos. Nothing documented as done without a test. QEMU-only results are labelled so.
- Every new check gets a mutation that makes it fail; report the mutation in `yesos-contexto/BITACORA.md`.
- `minstret` figures only under `-icount` with `-smp 1`.
- Before starting: add `EN CURSO: DolDoc desktop — <who>` to `yesos-contexto/BITACORA.md`. After each phase: update `BITACORA.md`, `00-estado-actual.md`, the `README.md` figures, and the `TESTS` list in the Makefile.

## Review Focus

1. A `.DD` file that is empty, huge, binary, truncated in a tag, or all tags: it opens with error markers or a clear message and never crashes. Pinned in Task 1.
2. Clicking a document, then scrolling or resizing, then clicking again: the hit lands on what is visible now, not on old positions. Pinned in Task 4.
3. Closing a document window while a track plays, or while the poll is due: no use after free and the sound continues. Pinned in Task 9.
4. A bad folder in `/APPS` (no `APP.DD`, no metadata line, a file instead of a folder) or more folders than the menu shows: skipped or reported, others still listed. Pinned in Task 8.
5. A track ending, a deleted or corrupt WAV in the list, or pressing next on the last track: the player moves on or stops with a message. Pinned in Task 9.

---

## Phase 1: Engine

### Task 1: Parser, with host fuzzing

**Files:**
- Create: `include/doldoc.h`, `src/dd_parse.c`, `tools/test_doldoc_host.py`
- Modify: `Makefile` (`TESTS`), `../yesos-nas/Makefile`, `../yesos-security/Makefile` (`FORBIDDEN_SYMBOLS`)

**Interfaces:**
- Produces:
  - Limits: `DD_MAX_SOURCE` 256 KiB, `DD_MAX_ENTRIES` 4096, `DD_TAG_MAX` 256, `DD_TEXT_MAX` 256.
  - `typedef enum { DD_TEXT, DD_NEWLINE, DD_BUTTON, DD_LINK, DD_CHECK, DD_TREE, DD_SPRITE, DD_VALUE, DD_BAR, DD_LIST, DD_ERROR } DdKind;`
  - `DdEntry` with `kind`, `text`, `action`, `fg`, `bg`, `num` (id, width or rows), `checked`, `collapsed`, and layout fields `x, y, w, h`.
  - `Dd` with `U32 count; DdEntry* e; Bool justify; char title[32]; U32 sprite;`, where `APP` metadata sets `title` and `sprite`.
  - `Dd* dd_parse(const char* src, size_t len);` returns NULL only when out of memory or `len > DD_MAX_SOURCE`.
  - `U0 dd_free(Dd* d);`
- `dd_parse.c` includes only `types.h` and calls `Malloc`, `Free`, `MemCpy`, `StrCmp`; the host test supplies them, as `test_memops.py` does for its build.

- [ ] **Step 1: Write the failing test** `tools/test_doldoc_host.py`. It builds `dd_parse.c` with ctypes under `-fsanitize=address,undefined`, and exposes a small C shim that prints entries. Tests:

```python
assert kinds('Hello') == ['TEXT']
assert kinds('$$RED$$a$$WHITE$$b') == ['TEXT', 'TEXT']        # with different fg
assert entry('$$BT,"Go","open:A.DD"$$') == ('BUTTON', 'Go', 'open:A.DD')
assert entry('$$CB,"x",12,1$$').num == 12 and entry('$$CB,"x",12,1$$').checked
assert kinds('$$NOPE$$') == ['ERROR']
assert kinds('$$BT,"open') == ['ERROR']                       # unterminated
assert kinds('$$' + 'A' * 300 + '$$') == ['ERROR']            # over DD_TAG_MAX
assert count('a\n' * 10000) == DD_MAX_ENTRIES                 # capped, last is ERROR
assert kinds('') == []
assert title('$$APP,"Player",3$$\nx') == 'Player'
fuzz(seeds=20000)   # random bytes, and mutated valid documents; no sanitizer report
```

- [ ] **Step 2: Run it.** `python3 tools/test_doldoc_host.py`. Expected: FAIL, file not found.
- [ ] **Step 3: Implement `dd_parse` and `dd_free`.** Tags from the spec: colours and `JU`, `BT`, `LK`, `CB`, `TR`, `SP`, `APP`; `VAL`, `BAR`, `LIST` from Task 6 parse now but paint in Task 6. Text longer than `DD_TEXT_MAX` splits into several entries. Colours use the values of the lab's `COLOR_*` names as local constants.
- [ ] **Step 4: Run it.** Expected: all PASS, no sanitizer report.
- [ ] **Step 5: Mutation:** drop the `DD_MAX_ENTRIES` check; the test must fail under ASan or the count assertion. Restore.
- [ ] **Step 6: Add prefixes to `FORBIDDEN_SYMBOLS`, build all three products.** `make` in each. Expected: no warnings, Z3 OK.
- [ ] **Step 7: Commit** in each repo. Message: `DolDoc: parser, fuzzed on the host`.

### Task 2: Layout and hit test

**Files:**
- Create: `src/dd_layout.c`
- Modify: `include/doldoc.h`, `tools/test_doldoc_host.py`

**Interfaces:**
- Consumes: `Dd`, `DdEntry`.
- Produces:
  - `U0 dd_layout(Dd* d, I32 width);` sets entry positions from 0,0 and `d->height`.
  - `DdEntry* dd_hit(Dd* d, I32 x, I32 y);` pure lookup in document coordinates; skips entries inside a collapsed tree; returns only clickable kinds.
  - `Bool dd_toggle(Dd* d, DdEntry* e);` flips a tree or checkbox, TRUE if layout must rerun.

- [ ] **Step 1: Add failing tests** with font cells 8x16 and line height `FONT_HEIGHT + 2` as in the lab:

```python
d = layout('ab\ncd', 80);        assert pos(d, 2) == (0, 18)
d = layout('$$BT,"Go","x"$$', 80); assert dd_hit(d, 2, 2).kind == 'BUTTON'
assert dd_hit(d, 79, 40) is None
d = layout(long_words, 80);      assert all(e.x + e.w <= 80 for e in entries(d))
d = layout('$$TR,"T"$$\n$$BT,"a","x"$$', 200)
toggle(d, tree); assert dd_hit(d, *pos_before) is None
assert layout('w' * 200, 80)     # a word wider than the window breaks, no endless loop
```

- [ ] **Step 2: Run.** Expected: FAIL, `dd_layout` undefined.
- [ ] **Step 3: Implement.** A word wider than the width breaks at the width. `width < 8` is treated as 8.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Mutation:** ignore collapsed trees in `dd_hit`; test fails. Restore.
- [ ] **Step 6: Commit.** `DolDoc: layout and hit test`.

### Task 3: Window program and painting

**Files:**
- Create: `src/dd_paint.c`, `src/dd_window.c`, `tools/test_doldoc.py`
- Modify: `include/doldoc.h`, `src/files.c:190`, `include/files.h` comment, `src/product_desktop.c`, `Makefile`

**Interfaces:**
- Consumes: `dd_parse`, `dd_layout`, `dd_hit`, `surf_fill`, `surf_text`, `files_read`, `desktop_new_window`, `desktop_show`.
- Produces:
  - `U0 dd_paint(Dd* d, Surface* s, I32 scroll_y);`
  - `Window* dd_open(const char* path, char* why, U32 why_max);`, default 72x24 characters, resizable, paper `WIN_PAPER`.
  - `Window* dd_open_source(const char* src, size_t len, const char* base_dir, const char* title);` used by the menu in Task 8.
  - `U0 dd_shell_register(U0);` command `doc open <file.DD>`.
  - Files with `.dd` open with `dd_open` from the browser.

- [ ] **Step 1: Write `tools/test_doldoc.py`**, reusing `test_input` and `test_window` as `test_files.py` does, with a Python model drawing text, buttons and links via `tw.put_glyph`. Checks: document written to the disk with `redsea_injector`; `doc open` matches the model pixel for pixel; Enter on it in the browser opens the same; a missing file prints a clear message; a binary file does not crash and the console still answers; clicking a checkbox toggles it and matches the model; clicking `open:OTHER.DD` loads it; `open:../X.DD` and `open:/X.DD` show an error and load nothing.
- [ ] **Step 2: Run.** `python3 tools/test_doldoc.py`. Expected: FAIL on `doc` unknown.
- [ ] **Step 3: Implement painting and the window program.** `on_click` calls `dd_hit` with `y + scroll_y`, then acts, then repaints. Button look: the lab's bevel in `dd_paint`. A bare `CB` or `TR` sprite is drawn as `[X]`, `[ ]`, `[-]`, `[+]` text until Task 5.
- [ ] **Step 4: Run.** Expected: PASS. `make test`: all suites PASS.
- [ ] **Step 5: Mutation:** skip the `..` rejection; check fails. Restore.
- [ ] **Step 6: Commit.** `DolDoc: documents in windows`.

### Task 4: Scrolling, wheel, resizing

**Files:**
- Modify: `include/desktop.h` (`on_wheel`), `src/desktop.c`, `src/input.c:351`, `src/dd_window.c`, `tools/test_doldoc.py`

**Interfaces:**
- Produces: `U0 (*on_wheel)(Window* w, I32 steps);` in `Window`, called for the window under the pointer; `U0 desktop_wheel(I32 x, I32 y, I32 steps);`.

- [ ] **Step 1: Add failing checks:** arrows move 18 px, PageDown one window, wheel three lines; scroll stops at `height - content height`; a document shorter than the window does not scroll; drag the grip and the text reflows to the model; **after scrolling and after resizing, a click hits the entry now under the pointer, and the old position hits nothing**; wheel over a window without `on_wheel` does nothing.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Keep the existing `g.wheel` count; also call `desktop_wheel`. Use `surf_scroll` when the step is smaller than the window; repaint only the exposed rows.
- [ ] **Step 4: Run.** Expected: PASS; `make test` PASS.
- [ ] **Step 5: Mutation:** omit `scroll_y` in `on_click`; check fails. Restore.
- [ ] **Step 6: Commit.** `DolDoc: scrolling, wheel, reflow`.

### Task 5: Sprites and justification

**Files:**
- Create: `src/dd_sprite.c`, `src/dd_justify.c`
- Modify: `include/surface.h`, `src/surface.c`, `src/dd_paint.c`, `src/dd_layout.c`, both tests

**Interfaces:**
- Produces:
  - `U0 surf_line(Surface* s, I32 x0, I32 y0, I32 x1, I32 y1, U32 rgb);`, Bresenham, clipped.
  - `U0 dd_sprite(Surface* s, U32 id, I32 x, I32 y, I32 w, I32 h, U32 fg);` ids `DD_SP_CROSS`, `DD_SP_TORUS`, `DD_SP_CHECK_ON`, `DD_SP_CHECK_OFF`, `DD_SP_TREE_OPEN`, `DD_SP_TREE_SHUT`, `DD_SP_TERMINAL`, `DD_SP_FILES`, `DD_SP_AUDIO`.
  - `U32 dd_justify(const U16* word_w, U32 n, I32 width, I32 space, U16* line_end);` line count.

- [ ] **Step 1: Add failing tests.** Host: `dd_justify` against brute force over all break sets for 300 random paragraphs of up to 12 words, total cost equal; every line fits. QEMU: sprites and a `$$JU,1$$` paragraph match the model; a line out of the surface does not corrupt neighbouring memory (host check with guard words).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Port `kp_tropical_justify` from `yesos-lab/doldoc/doldoc_knuth_plass.c`, using the lab's cost and a plain integer `min`. Justification is off unless `$$JU,1$$`, and spare pixels go to the first gaps.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Mutation:** swap the cost to greedy; brute-force test fails. Restore.
- [ ] **Step 6: Report size in README and BITACORA; commit.** `DolDoc: sprites and justified text`.

## Phase 2: Elements and services

### Task 6: Live elements and the service table

**Files:**
- Create: `src/svc.c`, `include/svc.h`, `tools/test_services.py`
- Modify: `src/dd_paint.c`, `src/dd_window.c`, `src/product_desktop.c` (`product_poll`), `Makefile`

**Interfaces:**
- Produces:
  - `typedef struct { const char* name; U0 (*value)(char* out, U32 max); U32 (*list)(U32 row, char* out, U32 max); U0 (*act)(const char* arg); } SvcItem;` where `name` is like `audio.title`.
  - `Bool svc_register(const SvcItem* table, U32 count);`, `const SvcItem* svc_find(const char* name);`.
  - `Bool svc_act(const char* action, const char* arg);` FALSE if unknown.
  - `U0 dd_poll(U0);` called from `product_poll`, rate limited to 10 Hz; skips minimised windows and windows with no bound element.
  - `Window` data keeps the last text per bound element; `U64 dd_repaints` counter, shown by `doc status`.
  - Shell command `doc set <name> <value>` sets a value named `shell.<name>`, kept in `svc.c`. Tests drive live elements with it; it touches nothing else.

- [ ] **Step 1: Write `tools/test_services.py`.** Checks: `$$VAL$$` shows `shell.x`; changing it repaints within 200 ms and matches the model; **with no change for 3 s, `composed_px` and `dd_repaints` do not grow**; a change composes no more pixels than that element's rectangle; `$$BAR$$` at 0, 500, 1000 and an out-of-range or non-numeric value is clamped; `$$LIST$$` selects with click and arrows; unknown service shows a marker; a minimised window is not polled; a button with an unknown action changes nothing.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Repaint only the changed element: paint into a `surf_view` of its rectangle and `desktop_show`. Check whether `desktop_show` composes the whole window; if so add `desktop_show_rect(Window*, I32 x, I32 y, I32 w, I32 h)` and use it.
- [ ] **Step 4: Run.** Expected: PASS; `make test` PASS.
- [ ] **Step 5: Mutation:** repaint on every poll; the "no change" check fails. Restore.
- [ ] **Step 6: Commit.** `DolDoc: live values, bars, lists, services`.

### Task 7: Audio and files services

**Files:**
- Create: `src/svc_audio.c`, `src/svc_files.c`, `tools/test_player_audio.py`
- Modify: `src/audio_shell.c`, `include/hda.h`, `src/hda.c` if needed, `src/product_desktop.c`, `Makefile`

**Interfaces:**
- Consumes: `svc_register`, `audio_start_file`, `hda_cancel`.
- Produces:
  - `Bool audio_pause(Bool on);`, `Bool audio_paused(U0);`: while paused, `wav_fill` gives silence without advancing and does not count as finished.
  - `Bool audio_position(U32* pos_permille);`
  - `U0 svc_audio_register(U0);`: `audio.title`, `audio.state`, `audio.pos`, `audio.list`; actions `audio.play` (arg: row), `audio.pause`, `audio.stop`, `audio.next`, `audio.prev`.
  - `U0 svc_files_register(U0);`: `files.music` lists `.WAV`/`.wav` in `/MUSIC`, sorted by name.
  - A queue held by `svc_audio.c`, independent of any window.

- [ ] **Step 1: Write the test**, recording to WAV like `test_audio.py`. Checks: two files play in order and come out bit for bit; pause inserts silence and the samples after it continue with no loss (compare with the original with the silence removed); `stop`, then `next` on the last track stops; `prev` on the first restarts it; a corrupt or deleted WAV in the queue prints a message and skips to the next; `/MUSIC` missing gives an empty list. Note that these services cannot write to disk: grep in the test that `svc_*.c` calls no `write`, `delete`, `link` or `mkdir`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `done` callback advances the queue.
- [ ] **Step 4: Run.** Expected: PASS; `make test` PASS.
- [ ] **Step 5: Mutation:** advance the position while paused; check fails. Restore.
- [ ] **Step 6: Commit.** `Audio: pause, position, queue; audio and files services`.

## Phase 3: Applications

### Task 8: `/APPS`, start button, menu

**Files:**
- Create: `src/launcher.c`, `include/launcher.h`, `tools/test_launcher.py`
- Modify: `include/desktop.h`, `src/desktop.c` (task bar), `tools/test_window.py` (model), `tools/test_taskbar.py`, `src/product_desktop.c`, `Makefile`

**Interfaces:**
- Consumes: `dd_parse`, `dd_open_source`, `vfs_is_dir`, `vfs_read_file`, `vfs_mkdir`, `vfs_write_file`; the directory listing used by `src/files.c`.
- Produces:
  - `LAUNCHER_MAX` 32.
  - `U32 launcher_scan(U0);`, `Bool launcher_run(const char* name, char* why, U32 why_max);`, `U0 launcher_menu(U0);`, `U0 launcher_seed(U0);` (writes the default apps if `/APPS` is missing; run after mount).
  - Shell: `apps` lists, `apps run <name>`.
  - `START_BTN_W` 64: at the left of the task bar, label `Start`. `void (*desktop_on_start)(U0);` hook set by `launcher.c`, so `desktop.c` does not know the launcher.
  - Actions: `app:<NAME>` runs an app, `sys.console`, `sys.files`.

- [ ] **Step 1: Write the failing test.** Boot with folders injected: valid one; one with no `APP.DD`; one with `APP.DD` lacking the `APP` line; a plain file in `/APPS`; `LAUNCHER_MAX + 3` valid folders. Checks: a new folder written while running appears the next time the menu opens, with **no rebuild**; bad ones are skipped with one console line each and good ones still listed; over the limit, a console line says how many were left out; menu matches the model; clicking an entry opens the app; Start again or Escape closes the menu; task buttons are shifted and all still respond; no RedSea disk means an empty menu with the built-ins, no crash.
- [ ] **Step 2: Update the models** in `test_window.py` and `test_taskbar.py` for the start button. Run all: the updated suites FAIL.
- [ ] **Step 3: Implement.** The menu is a generated DolDoc source passed to `dd_open_source` in a small window just above the Start button. It closes when an entry is chosen, on Start again, or on Escape. Default documents are C strings in `src/launcher_apps.c`, written by `launcher_seed`.
- [ ] **Step 4: Run.** Expected: PASS; `make test` PASS.
- [ ] **Step 5: Mutation:** scan only at boot; the "new folder" check fails. Restore.
- [ ] **Step 6: Commit.** `Applications: folders in /APPS and a start menu`.

## Phase 4: Player

### Task 9: The player, and the measurements

**Files:**
- Create: `tools/test_player.py`
- Modify: `src/launcher_apps.c` (the player's `APP.DD`), `Makefile`, `README.md`

**Interfaces:**
- Consumes: `files.music`, `audio.*`, `launcher_seed`.
- Produces: `desktop bench` gains an idle-repaint line.

- [ ] **Step 1: Write the failing test.** End to end by QMP clicks: open Player from the menu; play, pause, next; the window matches the model; progress grows; **close the window while a track plays: sound continues, no fault, reopening shows the same track**; minimise: playback continues and `dd_repaints` stops; a track deleted from the disk after listing gives a message and moves on; the last track ends and the state returns to stopped; dragging a window during playback leaves `underruns` at 0 (labelled QEMU).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Write `APP.DD`** and the embedding. There must be no player code outside the document and the services.
- [ ] **Step 4: Run.** Expected: PASS; `make test` PASS.
- [ ] **Step 5: Measure** under `-icount -smp 1`: idle repaint in Desktop, and the lab's `wm_render` by reusing `yesos-lab/tools/hartprof`. Record both in `README.md` and `BITACORA.md`.
- [ ] **Step 6: Commit.** `Player: an application made of a document and services`.

## Phase 5: HolyQ logic

### Task 10: Reject FP opcodes in the cell verifier (prerequisite)

**Files:**
- Modify: `../yesos-core/kernel/cell.c:187`, the self-test near `cell.c:858`, `../yesos-core/README.md:66-67`

- [ ] **Step 1: Add a failing self-test** near `cell.c:858`: `fadd.d` word `0x02000053`, and `flw`/`fld` (0x07 major) if currently accepted. Expected from `tools/test_cells.py`: FAIL.
- [ ] **Step 2: Remove the FP majors from `opcode_allowed`,** with reason `floating point in a cell`. Update the README note.
- [ ] **Step 3: Run** `make test` in core, NAS, Security, Desktop. Expected: all PASS.
- [ ] **Step 4: Mutation:** allow 0x53 again; the self-test fails. Restore.
- [ ] **Step 5: Commit** in core, then move `core` in the three products. `Cells: floating-point opcodes rejected by the verifier`.

### Task 11: Logic in cells

**Files:**
- Modify: `../yesos-core/include/cell.h`, `../yesos-core/kernel/cell.c`, `../yesos-core/kernel/holyq_rv64_compiler.c`, `src/apps.c`, `src/dd_window.c`, `src/launcher.c`, `src/launcher_apps.c` (the COUNTER example)
- Create: `tools/test_app_logic.py`

**Interfaces:**
- Produces in the core:
  - `CELL_RPC_DOC_SET` 7: a0 = name, a1 = value, both NUL-terminated in cell data; each at most 63 bytes, copied before use.
  - `#define CELL_IN_ACTION 0x40000000u`, event `CELL_IN_ACTION | n`.
  - `typedef U0 (*CellDocFn)(U32 cell, const char* name, const char* value);`, `U0 cell_set_doc_hook(CellDocFn fn);`.
  - HolyQ builtin `doc_set(name, value)`.
- Produces in Desktop: bound names resolve first to the cell's values for an app's document; `launcher_run` starts `MAIN.HQ` with `cell_app_start` next to the document window; closing the window stops the cell.

- [ ] **Step 1: Write the failing test.** The counter app: a button increments, `doc_set` updates the value, the window matches the model. A cell passing pointers outside its data, or unterminated strings, faults or is rejected and the kernel stays up. A second cell app, with the one cell busy, shows a message. A plain document app still opens while the cell is busy. Closing frees the cell. A cell cannot call a service: an action name sent via `doc_set` does nothing.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement in the core** behind the `gfx` module, with a no-op when no hook is set. Validate pointers as `CELL_RPC_TEXT` does.
- [ ] **Step 4: Implement in Desktop.**
- [ ] **Step 5: Run** all suites in core, NAS, Security, Desktop. Expected: all PASS, and NAS and Security images unchanged in behaviour.
- [ ] **Step 6: Mutation:** skip the pointer check; the test fails. Restore.
- [ ] **Step 7: Commit** core first, then the products. Close the `EN CURSO` line; update context files.
