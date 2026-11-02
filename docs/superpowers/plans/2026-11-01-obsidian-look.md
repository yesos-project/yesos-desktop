# Obsidian look (phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** YesOS Desktop gets the Obsidian look at 1280x720: dark colours, wallpaper, rounded windows with shadows, round buttons and a real maximise, with no new repaint cost when idle.

**Architecture:** New integer primitives in `src/surface.c`; every colour moves to `include/theme.h`; `src/desktop.c` composes wallpaper, shadows and frames by zones from masks computed once in the new `src/frame.c`. The task bar stays, restyled, until phase 2 replaces it.

**Tech Stack:** C (freestanding, integer-only kernel), RISC-V, QEMU, Python tests with numpy pixel models, host tests under ASan and UBSan.

**Spec:** `docs/superpowers/specs/2026-11-01-obsidian-desktop-design.md` (phase 1).

## Global Constraints

- Branch `obsidian-desktop`. Commit only as `yesos-project <334793934+yesos-project@users.noreply.github.com>`, with the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No push.
- Integer-only kernel; no `float` or `double`.
- Everything in the repo is in English.
- No change to the core submodule in this plan.
- `WIN_MAX` stays 8.
- Nothing shown may be untrue: the watermark says only `YesOS Desktop`, with no version or claim.
- Idle: `composed_px` stays flat and `desktop bench` reports 0 repaints.
- Every check is pixel for pixel against a Python model that derives its masks from the same rules, and every new check gets a mutation that makes it fail; a mutation that does not fail is recorded.
- `make` gives no warnings; NAS and Security images stay free of this code (the existing `FORBIDDEN_SYMBOLS` check).
- All results are from QEMU, and the docs say so.

## Review Focus

1. A window dragged partly off the screen: shadow and corners clip, nothing is written outside the framebuffer.
2. Overlapping windows: the front window's shadow falls on the back window's contents, and closing or moving it restores those pixels exactly.
3. A window at minimum size: title text stops before the buttons, and the three buttons do not overlap each other or the corners.
4. Maximise followed by minimise, restore, close, or `desktop off` then `desktop on`: the window comes back as it was, and a window that cannot resize offers no maximise.
5. Text on dark: all document colour names, ANSI colours in the console and the `desktop off` full-screen console stay readable, and a cell's canvas keeps its own pixels.

---

### Task 1: Surface primitives

**Files:**
- Modify: `include/surface.h`, `src/surface.c`
- Create: `tools/test_surface_host.py`
- Modify: `Makefile` (`TESTS`)

**Interfaces:**
- Produces, in `include/surface.h`:
  - `U0 surf_tint(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 rgb, U8 alpha);`
  - `U0 surf_gradient_v(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 top, U32 bottom);`
  - `U0 surf_circle(Surface* s, I32 cx, I32 cy, I32 r, U32 rgb);` (filled, anti-aliased)
  - `U0 surf_ring(Surface* s, I32 cx, I32 cy, I32 r, U32 rgb, U8 alpha);` (one pixel wide)
  - `U0 surf_mask(Surface* dst, I32 x, I32 y, const U8* mask, I32 w, I32 h, U32 mask_pitch, U32 rgb);`
  - `U0 surf_blit_masked(Surface* dst, I32 x, I32 y, const Surface* src, const U8* mask, U32 mask_pitch);`
- Rules, identical in C and Python:
  - Blend per channel: `(src * a + dst * (255 - a) + 127) / 255`.
  - Gradient row `i` of `h`, per channel: `top + (bottom - top) * i / (h - 1)` truncated toward zero, `h == 1` gives `top`.
  - Circle coverage: 4x4 samples per pixel at sub-pixel centres, a sample is inside when its squared distance from `(cx, cy)` is within `r²`; `a = inside * 255 / 16`.
  - Ring: integer midpoint circle, each pixel once.

- [ ] **Step 1: Write `tools/test_surface_host.py`** following `tools/test_doldoc_host.py`: compile `src/surface.c` with a host shim under ASan and UBSan traps, with guard words around the buffers, and compare every primitive with the numpy model, on a grid of positions including off-surface, negative, `I32` extremes, zero and negative sizes, `alpha` 0 and 255, `r` 0.
- [ ] **Step 2: Run** `python3 tools/test_surface_host.py`. Expected: FAIL, undefined symbols.
- [ ] **Step 3: Implement the six primitives.** All clip like the existing ones and report damage.
- [ ] **Step 4: Run it.** Expected: `All checks passed`.
- [ ] **Step 5: Mutate** the blend rounding, gradient divisor, clip bound and sample count; each must fail.
- [ ] **Step 6: Add it to `TESTS` and commit.**

### Task 2: One palette, dark everywhere

**Files:**
- Create: `include/theme.h`
- Modify: `include/desktop.h`, `src/dd_paint.c`, `src/dd_window.c`, `src/files.c`, `src/terminal.c`, `src/launcher.c`, and the document colour table in `src/dd_*.c`
- Test: `tools/test_window.py` (constants at lines 32-39), `tools/test_doldoc.py`, `tools/test_doldoc_host.py`, `tools/test_files.py`, `tools/test_display.py` as they need

**Interfaces:**
- Produces in `include/theme.h`: `THEME_DEEP 0x080D1A`, `THEME_CARD 0x0F172A`, `THEME_RAISED 0x1E293B`, `THEME_BORDER 0x334155`, `THEME_TEXT 0xE2E8F0`, `THEME_MUTED 0x64748B`, `THEME_ACCENT 0x38BDF8`, `THEME_RUBY 0xEF4444`, `THEME_AMBER 0xF59E0B`, `THEME_EMERALD 0x10B981`.
- Every colour in `include/desktop.h` and each `DD_*` colour is defined from these. `WIN_PAPER` is `THEME_CARD`.

- [ ] **Step 1: Add the host check** `readable_on_card`: for each document colour name, the contrast ratio against `THEME_CARD` by the WCAG formula, computed in Python, is at least 4.5; expected values come from reading the table out of the source.
- [ ] **Step 2: Run it.** Expected: FAIL for the colours chosen for the old paper.
- [ ] **Step 3: Create the header, move every colour, remap document colours** to pass. Keep names and tag syntax. Files and documents use light text on `THEME_CARD`; the selected list row uses `THEME_ACCENT` on `THEME_RAISED`. Console background, default foreground and ANSI colours are checked by the same rule, in the window and with `desktop off`.
- [ ] **Step 4: Update the Python constants.** A cell's canvas is not themed: the test that compares it keeps its expected pixels.
- [ ] **Step 5: Run** `make test`. Expected: all suites pass, shapes unchanged.
- [ ] **Step 6: Mutate** one colour in `theme.h` and one document colour; each must fail. Commit.

### Task 3: 1280x720

**Files:**
- Modify: `include/display.h` (`DISPLAY_DEFAULT_W`, `DISPLAY_DEFAULT_H`), `src/desktop.c`, `tools/test_display.py`, other tools that assume 1024x768

**Interfaces:**
- Produces: the figures at the old size, in the task report, used by Task 7.

- [ ] **Step 1: Before changing anything,** run `tools/bench_idle.py` and `desktop bench`, and put the idle, compose and scroll figures in the task report.
- [ ] **Step 2: Change the test expectations** to 1280x720 in `tools/test_display.py`. Run. Expected: FAIL.
- [ ] **Step 3: Change the constants.** Confirm the framebuffer size handling, the refused-mode path in `display`, and that positions derive from `display_state()`. A resolution given by `display` still works.
- [ ] **Step 4: Run** `make test`. Expected: all pass; models take the size from the kernel, or are corrected.
- [ ] **Step 5: Commit.**

### Task 4: Wallpaper

**Files:**
- Modify: `src/desktop.c`, `include/desktop.h` (remove `DESKTOP_BG`)
- Test: `tools/test_window.py`

**Interfaces:**
- Consumes: `surf_gradient_v`, `surf_ring`, `surf_text`.
- Produces: `static Surface s_wall` in `desktop.c`, full screen, built by `static U0 build_wallpaper(U0)` in `desktop_enable`, and on a mode change. Malloc failure falls back to a flat `THEME_DEEP`, with one console line.
- Rules: gradient `THEME_DEEP` to `THEME_CARD`, rings of radius 160, 320, 480 at the screen centre in `0x14243B`, alpha 255, `YesOS Desktop` in `THEME_BORDER` centred 40 pixels below the centre.

- [ ] **Step 1: Add** `wallpaper()` to the model in `tools/test_window.py`, used wherever the model paints `BG`. Run. Expected: FAIL.
- [ ] **Step 2: Implement.** `compose` blits the zone from `s_wall` instead of filling.
- [ ] **Step 3: Run** `make test`. Expected: all pass.
- [ ] **Step 4: Check the repaint:** the wallpaper is built once; with nothing changing `composed_px` is flat. Mutate the ring radius and the gradient end; both fail. Commit.

### Task 5: Windows with corners, shadows and round buttons; task bar restyled

**Files:**
- Create: `src/frame.c`, `include/frame.h`
- Modify: `src/desktop.c`, `include/desktop.h`, `Makefile`
- Test: `tools/test_window.py`, `tools/test_taskbar.py`, `tools/test_resize.py`

**Interfaces:**
- Consumes: `surf_tint`, `surf_gradient_v`, `surf_circle`, `surf_mask`, `surf_blit_masked`.
- Produces in `include/frame.h`:
  - `Bool wframe_init(U0);` computes the masks once.
  - `U0 wframe_shadow(Surface* v, I32 x, I32 y, I32 w, I32 h);`
  - `U0 wframe_body(Surface* v, I32 x, I32 y, I32 w, I32 h, Bool focused);`
  - `#define FRAME_RADIUS 8`, `#define FRAME_SHADOW 12`, `#define FRAME_SHADOW_ALPHA 130`.
- Changes in `include/desktop.h`: `WIN_TITLE_H 26`, `WIN_BORDER 1`, button radius 6.
- Rules:
  - Corner coverage: as `surf_circle`, 4x4 samples, radius 8.
  - Shadow alpha at distance `d` (pixels, integer square root of the squared distance to the rounded rectangle, 0 inside) below 12: `130 * (12 - d) * (12 - d) / 144`; black; offset 0.
  - Title: gradient `THEME_RAISED` to `THEME_CARD` focused, `0x141C2E` to `0x0A0F1D` unfocused; one highlight line in white at alpha 40 inset 8 pixels; border `THEME_BORDER` focused, `0x141C2E` not; title text `0xFFFFFF` or `THEME_MUTED`.
  - Buttons at the right, from the left: minimise `THEME_EMERALD`, maximise `THEME_AMBER`, close `THEME_RUBY`, centres 18 pixels apart with the last 20 pixels from the right edge, each with a small dark glyph.
  - Dirty zone of any change to a window's position, size, order or focus grows by `FRAME_SHADOW`, clipped to the screen. Contents repaint (`desktop_show`) does not grow, and stays opaque.
  - Task bar: `THEME_DEEP` background, `THEME_RAISED` buttons, focused `THEME_ACCENT` text, Start in `THEME_ACCENT` outline.
  - Close and minimise hit boxes are a 14x14 square around the centre.

- [ ] **Step 1: Rewrite the frame model** in `tools/test_window.py` from the rules. Add checks for Review Focus 1 (dragged past each edge and corner, with the framebuffer's bounds checked by the host test of `wframe_shadow`), 2 (a front window's shadow over a back window, restored exactly after moving and after closing) and 3 (minimum size: title clipped before the buttons). Run. Expected: FAIL.
- [ ] **Step 2: Implement `frame.c`.** Corners and edges are masks, drawn with table lookups; there is no per-frame blur.
- [ ] **Step 3: Rework `compose`:** wallpaper, then for each window bottom to top that meets the zone, `wframe_shadow`, `wframe_body`, contents; then the task bar. A failed `wframe_init` falls back to square frames without shadows, with one console line.
- [ ] **Step 4: Run** `make test`. Expected: all pass, with hit tests in `test_window` and `test_resize` moved to the new geometry.
- [ ] **Step 5: Mutate** radius, shadow margin, dirty-zone growth and z order; each fails. A dropped dirty-zone growth must be caught by Review Focus 2's check.
- [ ] **Step 6: Add the prefix** `wframe_` to `FORBIDDEN_SYMBOLS` in the NAS and Security Makefiles, and commit in all three repos.

### Task 6: Real maximise

**Files:**
- Modify: `src/desktop.c`, `include/desktop.h`
- Test: `tools/test_window.py`, `tools/test_apps.py`

**Interfaces:**
- Consumes: `desktop_resize(U32 id, U32 cols, U32 rows)`, `desktop_move`.
- Produces: `Bool desktop_maximize(U32 id);` toggles. `Window` gains `Bool maximized` and `I32 rx, ry; U32 rcols, rrows;`. A console command `window maximize <id>`.
- Rules:
  - Fills the screen above the task bar, in whole characters, top left at `(0, 0)`.
  - A second press restores position and size.
  - A failed allocation returns FALSE, keeps the old size and leaves `maximized` false.
  - Dragging a maximised window clears `maximized` and keeps its current size.
  - Minimise and restore keep `maximized`.
  - A window that cannot resize (a cell's canvas) shows no maximise button, and the slot stays empty.

- [ ] **Step 1: Add checks** for each rule, by button and by console command, plus Review Focus 4: maximise then minimise and restore, then close, and `desktop off` then `desktop on`. Run. Expected: FAIL.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run** `make test`. Expected: all pass.
- [ ] **Step 4: Mutate** the restore position and the failure path; each fails. Commit.

### Task 7: Measure, document, close

**Files:**
- Modify: `src/desktop.c` (bench), `tools/bench_idle.py`, `tools/test_window.py`, `tools/test_player.py`, `README.md`, `docs/screenshot.png` via `tools/screenshot.py`

**Interfaces:**
- Produces: a `desktop bench` line for one drag step: `desktop bench: one drag step: N instructions, M pixels`.

- [ ] **Step 1: Add the drag line,** with a check in `tools/test_window.py` that it appears and that a drag step's `composed_px` is at most the two window rectangles grown by `FRAME_SHADOW`.
- [ ] **Step 2: Add the memory check:** eight windows open and maximised in turn under the usual 512 MiB, `heap_used` reported in the test, and every window still drawn. A ninth is refused as before.
- [ ] **Step 3: Check audio:** the existing drag test in `tools/test_player.py` keeps `underruns` at 0 with the new frames, under QEMU.
- [ ] **Step 4: Re-measure** with `tools/bench_idle.py` and `desktop bench`, in the same conditions as Task 3 step 1. Idle must be 0 repaints and 0 pixels. If the drag step's cost grows more than 10 times, stop and record why before going on.
- [ ] **Step 5: Update the README:** the new look, 1280x720, the before and after figures with screen size and window count beside each, no ratio across different sizes, and the QEMU note. Regenerate the screenshot and look at it.
- [ ] **Step 6: Run** `make test` in Desktop and rebuild NAS and Security. Expected: all pass, no warnings, forbidden symbols clean.
- [ ] **Step 7: Commit.**
