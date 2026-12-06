#ifndef WIDGETS_H
#define WIDGETS_H

#include "types.h"

// The widgets (src/widgets.c): a right-hand column of panels (desktop.h) below every window, each a
// built-in DolDoc document on the wallpaper tinted with THEME_CARD at WIDGET_ALPHA, rounded. From the
// top, WIDGETS_MARGIN below the top bar and WIDGETS_MARGIN from the right edge, WIDGETS_W wide,
// WIDGETS_GAP apart:
//   - the clock panel: a $$CLOCK$$ of WIDGET_CLOCK_D pixels (the RTC's UTC time), shown only with an RTC;
//   - the hart panel: "Harts" and one $$GAUGE$$ of WIDGET_GAUGE_D pixels per hart online, labelled H<n>,
//     bound to sys.hart.<n> (svc.h: hart 0's load, busy or idle, reserved, offline).
// A panel whose bottom would pass the dock's strip is not shown (800x600 keeps what fits). Placed again
// on every mode change. What they paint is mirrored in topbar_probe (shellbar.h) for the tests.
// Desktop only (the NAS and Security images refuse the widgets_ symbols).

#define WIDGETS_W        200
#define WIDGETS_MARGIN   16
#define WIDGETS_GAP      12
#define WIDGET_ALPHA     200
#define WIDGET_CLOCK_D   120
#define WIDGET_CLOCK_PADY 12
#define WIDGET_GAUGE_D   56
#define WIDGET_HARTS_PADY 10
#define WIDGET_HARTS_ROW 2              // gauges a row: (WIDGETS_W - 2 * padx) holds two DD_GAUGE_W_MIN boxes

U0 widgets_init(U0);
U0 widgets_place(U0);

#endif // WIDGETS_H
