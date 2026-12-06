#ifndef SHELLBAR_H
#define SHELLBAR_H

#include "types.h"
#include "desktop.h"

// The shell: the top bar and the dock, panels (desktop.h) whose contents are built-in DolDoc
// documents. Desktop only (the NAS and Security images refuse the topbar_ and dock_ symbols).
//
// Top bar (src/topbar.c): the full width of the screen, TOPBAR_H high, translucent (the wallpaper with
// THEME_CARD blended at TOPBAR_ALPHA), above every window, a line of THEME_RAISED along its bottom. Two
// panels side by side: on the left a `YesOS` button (the start menu) and the focused window's title;
// on the right, as wide as they need, three badges, each a VAL in its own pill: the UTC time in whole
// minutes from the RTC ("14:05 UTC"; with no RTC the uptime in whole minutes), the heap in use over the heap's size, the audio state. Every one is read from the kernel when shown
// (10 Hz, repainted only when it changes). Clicking the uptime or heap badge prints the figures in full
// on the console; clicking the audio badge opens or raises the first app whose APP line chose the
// audio sprite (9), so no app is named here.
//
// Dock (src/dock.c): centred at the bottom, DOCK_BOTTOM above the screen's edge, translucent, rounded,
// above every window. One 32 x 32 icon per built-in (Console, Files) and per /APPS app, in the start
// menu's order, then, after a separator, a generic icon per window that has no entry (a document opened
// from the file browser, the viewer, a cell's window), in the order they were opened; as many as fit in
// the screen's width less 2 * DOCK_MARGIN. When they do not all fit, the entries that do not run are
// cut from the end: an icon that stands for an open window is kept. A dot under an icon marks a running entry (a
// window of it is open, minimised or not). A click opens the app, or brings its newest window to the
// front, restoring it if minimised; a generic icon brings its window to the front. The dock is rebuilt
// when a window opens or closes and whenever the launcher scans /APPS (at boot and when the menu opens).
// Its actions: dock.open TAG (":console", ":files", an app's folder, or @N: the first app whose sprite
// is N) and dock.win ID. Windows are tagged by whoever opens them (desktop_set_tag); the start menu's
// tag, ":menu", has no icon.

#define TOPBAR_H        28
#define TOPBAR_ALPHA    200
#define TOPBAR_PADX     8
#define TOPBAR_PADY_L   4               // the button (20 rows high) and the title
#define TOPBAR_PADY_R   5               // the badges (17 rows high)
#define TOPBAR_LINE     THEME_RAISED
#define TOPBAR_VALS     4               // title, uptime, heap, audio
#define TOPBAR_VAL_MAX  40

#define DOCK_ICON       32
#define DOCK_PADX       8
#define DOCK_PADY       6
#define DOCK_H          48
#define DOCK_BOTTOM     8
#define DOCK_STRIP      (DOCK_H + DOCK_BOTTOM)   // the bottom margin: maximise stays above it
#define DOCK_MARGIN     64
#define DOCK_ALPHA      200
#define DOCK_DOT_R      2
#define DOCK_DOT_DY     5               // the dot's centre below the icon's last row
#define DOCK_SEP_H      24
#define DOCK_MAX        40
// The dock's backdrop plate (dock.c plate): a gradient blended over its ground, an outline, a highlight.
#define DOCK_PLATE_TOP      THEME_RAISED
#define DOCK_PLATE_BOTTOM   THEME_CARD
#define DOCK_PLATE_ALPHA    110
#define DOCK_PLATE_EDGE     THEME_BORDER
#define DOCK_PLATE_HILITE   0xFFFFFF
#define DOCK_PLATE_HILITE_A 40

// What the panels show, mirrored for the tests (which read it from memory through QEMU's pmemsave):
// kept equal to what is painted.
#define WIDGET_CLOCK_MAX 24
#define WIDGET_HARTS     8
#define WIDGET_HART_MAX  12
#define SHELL_PROBE_MAGIC 0x53484C50u   // "SHLP"
typedef struct {
    U32  magic;
    U32  seq;                           // bumped at every change
    char val[TOPBAR_VALS][TOPBAR_VAL_MAX];   // the texts painted: title, uptime, heap, audio
    U32  ndock;                         // icons shown
    I32  sep;                           // index of the first generic icon, -1 if none
    U8   sprite[DOCK_MAX];              // DD_SP_* of each icon
    U8   run[DOCK_MAX];                 // 1: the dot is drawn
    // The widgets' column (widgets.h):
    U8   clock_on;                      // the clock panel is placed
    U8   harts_on;                      // the hart panel is placed
    U8   nharts;                        // its gauges
    U8   pad0;
    char clock[WIDGET_CLOCK_MAX];       // the clock's text as painted (sys.time)
    char hart[WIDGET_HARTS][WIDGET_HART_MAX];   // each gauge's value as painted (sys.hart.N)
    U8   hart_id[WIDGET_HARTS];         // the hart of each gauge
} ShellProbe;
extern volatile ShellProbe topbar_probe;

U0 topbar_init(U0);                     // the services and the two panels
U0 topbar_place(U0);                    // for the current mode
U0 dock_init(U0);                       // the services and the panel
U0 dock_rebuild(U0);                    // from the last scan and the windows open

#endif // SHELLBAR_H
