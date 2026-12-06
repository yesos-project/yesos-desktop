#ifndef DESKTOP_H
#define DESKTOP_H

#include "types.h"
#include "surface.h"
#include "theme.h"

// The desktop: the wallpaper, windows that overlap and panels. Window 0 holds
// the console (the on-screen terminal) and cannot be closed; others are
// made with `window new`. Each window keeps its contents in its own buffer
// off the screen; the screen is composed from them, only where something
// changed: wallpaper, the panels below the windows, the windows (shadow, frame, contents) from the
// bottom up, the panels above the windows, the pointer on top.
// A press on a window brings it to the front and gives it the focus; its
// title bar drags it; the round button at the right of the title bar closes it.
// Windows always stay whole on the screen and never go above the top margin (the top bar's strip).
// Keys go to the focused window
// if it has a program that takes them (the file browser), else to the
// console. A resizable window has a grip in the bottom-right corner of its
// contents: dragging it (or `window size`) changes its size in whole
// characters; the pixels that still fit are kept and its program re-lays
// itself out (on_resize). The button left of the maximise button minimises a window; the maximise
// button (not shown on a window that cannot resize) makes it fill the work area (the screen between the
// top and bottom margins) from its top-left corner, in whole characters, and a second press puts it back;
// dragging or resizing it clears that. Windows have rounded corners and a shadow (frame.h).
//
// Panels: a panel is a Window with `panel` set, kept in its own small array (PANEL_MAX, not counted in
// WIN_MAX or `count`, never listed, never focused). It has no frame: its contents are its whole
// rectangle, anchored where its owner places it. It sits below every window or above them all. Its
// ground is the wallpaper under it blended once with a tint (built when it is placed, so again on a mode
// change), and its contents start as a copy of the ground; with a radius its corners are cut by the
// frame's corner masks (FRAME_RADIUS) when it is composed. A press on a panel goes to its on_click and
// changes no focus; the wheel and keys never reach it. The margins keep a strip at the top (no window
// goes there) and one at the bottom (only maximise keeps out of it), set by whoever provides the panels.

#define WIN_BORDER          1
#define WIN_TITLE_H         26
#define WIN_BORDER_RGB      THEME_BORDER    // focused (frame.c)
#define WIN_BORDER_OFF_RGB  0x141C2E        // not focused
#define WIN_TITLE_TOP       THEME_RAISED    // the title bar's gradient, focused: top to bottom
#define WIN_TITLE_BOTTOM    THEME_CARD
#define WIN_TITLE_OFF_TOP   0x141C2E        // not focused
#define WIN_TITLE_OFF_BOTTOM 0x0A0F1D
#define WIN_TITLE_TEXT      0xFFFFFF
#define WIN_TITLE_OFF_TEXT  THEME_MUTED
#define WIN_HILITE_RGB      0xFFFFFF        // one line along the title bar's top
#define WIN_HILITE_ALPHA    40
#define WIN_HILITE_INSET    8               // from the window's left and right edges
#define WIN_TITLE_X         10              // the title text, from the window's left edge
// The title bar's round buttons, left to right: minimise, maximise, close (if the window has one).
#define WIN_BTN_R           6
#define WIN_BTN_STEP        18              // between their centres
#define WIN_BTN_RIGHT       20              // the last centre from the window's right edge
#define WIN_BTN_HIT         14              // the hit box: a square this wide round the centre
#define WIN_MIN_RGB         THEME_EMERALD
#define WIN_MAX_RGB         THEME_AMBER
#define WIN_CLOSE_RGB       THEME_RUBY
#define WIN_GLYPH_RGB       THEME_DEEP      // the small dark glyph on each
#define WIN_PAPER           THEME_CARD      // contents of a new window
#define WIN_TITLE_MAX       40
#define WIN_MAX             8
#define WIN_TITLE           "YesOS Console"
#define WIN_COLS            100             // console size wanted; less if the mode is small
#define WIN_ROWS            40
#define WIN_X0              40              // the console's first position
#define WIN_Y0              40
#define WIN_GRIP            12              // the resize grip: the contents' last 12 x 12 pixels
#define WIN_GRIP_INSET      2               // its diagonals start this far in, clear of the rounded corner
#define WIN_TAG_MAX         32
#define PANEL_MAX           6
#define WIN_MIN_COLS        16
#define WIN_MIN_ROWS        3

// Keys for window programs: Unicode code points, or these.
#define WKEY_ENTER      0x110001
#define WKEY_BACKSPACE  0x110002
#define WKEY_UP         0x110003
#define WKEY_DOWN       0x110004
#define WKEY_LEFT       0x110005
#define WKEY_RIGHT      0x110006
#define WKEY_HOME       0x110007
#define WKEY_END        0x110008
#define WKEY_DELETE     0x110009
#define WKEY_PAGEUP     0x11000A
#define WKEY_PAGEDOWN   0x11000B
#define WKEY_ESCAPE     0x11000C
#define WKEY_F2         0x11000D
#define WKEY_F5         0x11000E
#define WKEY_F7         0x11000F

#define DOUBLE_CLICK_MS 400

typedef struct Window Window;
struct Window {
    Bool    used;
    U32     id;
    I32     x, y;                           // outer top-left corner
    U32     w, h;                           // outer size: 2*border + text, + title bar
    U32     cols, rows;                     // text area in characters
    Bool    closable;
    Bool    resizable;
    Bool    minimized;                      // not drawn, no presses; its dock icon restores it
    Bool    maximized;                      // fills the work area; kept while minimised
    I32     rx, ry;                         // where it was before it was maximised
    U32     rcols, rrows;                   // and how large
    U32     paper;                          // colour of contents newly exposed by a resize
    char    title[WIN_TITLE_MAX];
    Surface content;                        // cols*8 x rows*16 pixels, off the screen
    // The window's program (all optional):
    Bool  (*on_key)(Window* w, U32 key);    // TRUE: taken
    U0    (*on_click)(Window* w, I32 x, I32 y, Bool double_click);   // in the contents
    U0    (*on_wheel)(Window* w, I32 steps);   // wheel notches over the window: > 0 up (away from the user)
    U0    (*on_close)(Window* w);           // free what `data` holds
    // cols/rows/content changed (content filled with `paper`): redraw, taking
    // what it wants from `old`. Without it the old pixels are kept top-left.
    U0    (*on_resize)(Window* w, const Surface* old);
    U0*     data;
    char    tag[WIN_TAG_MAX];               // what it belongs to, for the dock ("" : nothing); desktop_set_tag
    // Panels only:
    Bool    panel;
    Bool    above;                          // above every window (else below them all)
    Bool    rounded;                        // corners cut by the frame's masks
    Bool    placed;                         // has a rectangle and surfaces
    U32     tint;
    U8      tint_alpha;
    Surface ground;                         // the wallpaper under it blended with the tint, w x h
};

typedef struct {
    Bool on;
    U32  count;                             // windows open
    U32  focus;                             // id of the focused window
    Bool dragging, resizing;
    U32  drag_id;
    I32  grab_dx, grab_dy;                  // pointer - corner when the drag started
    U64  moves, drags, resizes, composed_px;   // composed_px: pixels composed onto the screen
    U32  con_cols, con_rows;                // the console's size, as last chosen
    U32  next_id, created;
} DesktopState;

U0            desktop_init(U0);             // after terminal_init; on if the display is ready
DesktopState* desktop_state(U0);
U0            desktop_enable(Bool on);      // off: the console takes the whole screen
Window*       desktop_window(U32 id);       // NULL if there is none
Window*       desktop_new_window(U32 cols, U32 rows, const char* title);
Bool          desktop_close(U32 id);        // FALSE for the console or an unknown id
U0            desktop_front(U32 id);        // to the top, focused
U0            desktop_move(U32 id, I32 x, I32 y);   // clamped so it stays on the screen
Bool          desktop_resize(U32 id, U32 cols, U32 rows);   // FALSE if not resizable; sizes clamped
Bool          desktop_maximize(U32 id);     // toggles; FALSE if not resizable or out of memory (nothing changes)
Bool          desktop_minimize(U32 id);     // FALSE if there is no such window
Bool          desktop_restore(U32 id);      // shown again, in front, focused
U0            desktop_pointer(I32 x, I32 y, U32 buttons);   // from the input driver
U0            desktop_wheel(I32 x, I32 y, I32 steps);   // to the window under (x, y); none: nothing
Bool          desktop_key(U32 key);         // TRUE if the focused window's program took it
U0            desktop_show(Window* w);      // its contents were redrawn: compose them
U0            desktop_show_rect(Window* w, I32 x, I32 y, I32 rw, I32 rh);   // only that part of its contents (clipped to them)
U0            desktop_set_title(Window* w, const char* title);
// Called by the action that opens the start menu (NULL: nothing happens). Set by whatever provides
// the menu; the desktop does not know what it is.
extern U0   (*desktop_on_start)(U0);
// Called after a window opened or closed or its tag changed (NULL: nothing), and after a mode change
// once the wallpaper is built and before the screen is composed (so panels can be placed again).
extern U0   (*desktop_on_windows)(U0);
extern U0   (*desktop_on_mode)(U0);
U0            desktop_set_tag(Window* w, const char* tag);
// The strips at the top (no window goes there) and at the bottom (maximise stays out of it), in pixels.
U0            desktop_set_margins(U32 top, U32 bottom);
U32           desktop_top(U0);
// Panels. desktop_new_panel: a free slot, not yet placed (NULL: none). desktop_panel_place gives it the
// rectangle (x, y, w, h), builds its ground and fills its contents with it; FALSE (nothing changed) when
// there is no memory. A placed panel's contents are drawn on through w->content as for any window and
// shown with desktop_show / desktop_show_rect. desktop_panel_hide takes a placed panel off the screen
// (not drawn, takes no presses) until it is placed again.
Window*       desktop_new_panel(Bool above, U32 tint, U8 tint_alpha, Bool rounded);
Bool          desktop_panel_place(Window* p, I32 x, I32 y, U32 w, U32 h);
U0            desktop_panel_hide(Window* p);
Window*       desktop_panel(U32 k);         // slot k (0..PANEL_MAX-1) if it is in use, else NULL
// Windows in the order they were opened (at most WIN_MAX); returns how many.
U32           desktop_windows(Window** out);
U0            desktop_shell_register(U0);

#endif // DESKTOP_H
