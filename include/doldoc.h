#ifndef DOLDOC_H
#define DOLDOC_H

#include "types.h"
#include "surface.h"
#include "desktop.h"
#include "svc.h"

// DolDoc documents: text with $$TAG,args$$ markup, parsed to a list of
// entries (src/dd_parse.c), laid out by src/dd_layout.c and painted by src/dd_paint.c. The source is
// untrusted: every size is bounded and a bad tag becomes a visible DD_ERROR entry, never silence and never a crash.
//
// Tags: RED GREEN BLUE YELLOW CYAN MAGENTA WHITE GOLD EMERALD (text colour),
// JU,0 / JU,1 (justify), BT,"label","action" or BT,"label",n (n: 0..0x3FFFFFFF, an
// event for the document's cell, see apps.h), LK,"label","action",
// CB,"label",id[,0|1], TR,"title", SP,"name"[,w,h[,"action"]] (name: counter, torus,
// terminal, files, audio, system, clock, logo, generic or info; any other name is an error; with an action
// the sprite is clickable and runs it like a button),
// APP,"title"[,sprite] (document metadata, no entry),
// VAL,"name"[,chars[,"action"]] (with an action: a badge, the value centred in an outlined pill
// (chars + 2) cells wide, clickable like a button), BAR,"name",width, LIST,"name",rows,
// CLOCK[,size] (an analog clock of the RTC's UTC time, sys.time: a face `size` pixels across, default
// DD_CLOCK_DEFAULT, DD_WIDGET_MIN..DD_CLOCK_MAX; repainted when the second changes), GAUGE,"name",size[,"label"]
// (a ring `size` pixels across, DD_WIDGET_MIN..DD_GAUGE_MAX, for a value 0..1000: the arc that far round
// and the value / 10 as a percentage under it; a value that is not a number is a state, shown as text
// under an empty ring; the label, at most DD_GAUGE_LABEL characters, in the ring's middle). CLOCK and
// GAUGE are live elements like VAL (src/dd_widget.c draws them).
// SPECTRUM,"name",bands[,h] (bands: STUDIO_BANDS_MIN..STUDIO_BANDS_MAX log-spaced bands of the
// sound source `name`, as wide as the line, h pixels high, default DD_SPECTRUM_H, DD_SPECTRUM_H_MIN..DD_VIZ_MAX)
// and SCOPE,"name"[,w,h[,"xy"]] (the waveform of both channels, w x h, w 0 or absent: as wide as the line, else
// DD_SCOPE_MIN..DD_SCOPE_W_MAX, h default DD_SCOPE_H, DD_SCOPE_MIN..DD_VIZ_MAX; "xy": the mid/side picture instead) are the studio's
// elements (src/dd_studio.c draws them): at most DD_MAX_VIZ a document, the rest are DD_ERROR. They show a
// sample source (svc.h) only while it plays and the element is on screen (src/dd_window.c).

#define DD_MAX_SOURCE   (256 * 1024)   // bytes of source accepted
#define DD_MAX_ENTRIES  4096           // entries kept; the last one is DD_ERROR if cut
#define DD_MAX_LIVE     64             // VAL, BAR, LIST and the other live elements per document (each costs every poll); the rest are DD_ERROR
#define DD_TAG_MAX      256            // characters between the $$ pair
#define DD_TEXT_MAX     256            // characters in one text entry
#define DD_TITLE_MAX    32             // APP title, with its NUL
#define DD_ACTION_MAX   128            // action string, with its NUL
#define DD_NUM_MAX      2147483647     // largest number in a tag
#define DD_ACTION_NUM_MAX 0x3FFFFFFF   // largest n of BT,"label",n: below CELL_IN_ACTION
#define DD_VAL_DEFAULT  24             // characters a VAL reserves unless its tag says (1..DD_TEXT_MAX)

typedef enum {
    DD_TEXT, DD_NEWLINE, DD_BUTTON, DD_LINK, DD_CHECK, DD_TREE,
    DD_SPRITE, DD_VALUE, DD_BAR, DD_LIST, DD_ERROR, DD_CLOCK, DD_GAUGE, DD_SPECTRUM, DD_SCOPE
} DdKind;

#define DD_CLOCK_DEFAULT 96            // CLOCK's face, pixels across
#define DD_WIDGET_MIN    24            // smallest CLOCK or GAUGE
#define DD_CLOCK_MAX     256
#define DD_GAUGE_MAX     128           // a ring costs 16 samples a pixel when its value changes
#define DD_GAUGE_LABEL   8
#define DD_GAUGE_W_MIN   64            // a gauge's box is at least this wide: room for 8 characters under it
#define DD_GAUGE_TEXT_H  18            // the line under the ring
#define DD_CLOCK_SOURCE  "sys.time"    // the service a CLOCK binds to
#define DD_MAX_VIZ       4             // SPECTRUM and SCOPE elements a document may have
#define DD_VIZ_MAX       256           // the tallest studio element
#define DD_SCOPE_W_MAX   1024          // the widest SCOPE asked
#define DD_SPECTRUM_H    112
#define DD_SPECTRUM_H_MIN 48
#define DD_SPECTRUM_W_MIN 64
#define DD_SCOPE_H       96
#define DD_SCOPE_MIN     32            // a SCOPE's smallest side
#define DD_SCOPE_FRAMES  512           // frames a SCOPE shows (from the first rising zero crossing of L)
#define DD_VIZ_MS        50            // the studio's frames: at most 20 a second
#define DD_BAR_FALL      80            // a bar falls at most this much a frame (of 1000)
#define DD_PEAK_HOLD     10            // frames a peak mark holds before it falls
#define DD_PEAK_FALL     20            // and how far it then falls a frame

typedef struct {
    DdKind kind;
    char   text[DD_TEXT_MAX + 1];      // text, label, title, name or sprite name
    char   action[DD_ACTION_MAX];      // BT and LK: the action string; SP and VAL: "" or their action; GAUGE: its label
    U32    fg, bg;                     // bg 0: transparent
    I32    num;                        // CB: id; BAR: width; LIST: rows; SP: DD_SP_* id; VAL: characters; numeric BT: n;
                                       // CLOCK, GAUGE: size (pixels across)
    Bool   checked;                    // CB: initial state
    Bool   collapsed;                  // TR: folded
    Bool   numeric;                    // BT,"label",n: no action string, num is n (an event for the cell)
    I32    x, y, w, h;                 // layout; SP: the size asked for (24 x 24 default)
    U32    seg0, segn;                 // layout: a TEXT in a justified paragraph is segn
                                       // pieces d->segs[seg0..], painted where they say
    U32    live;                       // VAL, BAR, LIST, CLOCK, GAUGE, SPECTRUM, SCOPE: 1 + index in d->live once bound
                                       // (src/dd_window.c), else 0
    I32    aw, ah;                     // SPECTRUM, SCOPE: the size asked (aw 0: the line's width)
    Bool   xy;                         // SCOPE: the XY picture
} DdEntry;

// What a SPECTRUM or SCOPE shows (src/dd_window.c keeps it; idle: the picture with no sound).
typedef struct {
    Bool active;                       // showing a sound that plays
    I16  level[32], peak[32], hold[32];   // SPECTRUM: per band, 0..1000 (hold: frames left)
    U32  frames;                       // SCOPE: frames in samples
    I16  samples[2 * DD_SCOPE_FRAMES];
} DdViz;

// What a bound VAL, BAR or LIST shows (src/dd_window.c fills it, dd_paint draws it).
typedef struct {
    U32            entry;              // index in d->e
    const SvcItem* item;               // NULL: no such service (a marker is drawn)
    char           text[DD_TEXT_MAX + 1];   // VAL: the value shown, cut to e->num bytes; CLOCK, GAUGE: the value
    I32            level;              // BAR: 0..1000
    I32            sel, top;           // LIST: selected row (-1: none), first row shown
    U32            sig;                // LIST: a hash of the rows shown
    Bool           cell;               // VAL, BAR: the value is the document's cell's (text), not a service's
    const SvcSource* src;              // SPECTRUM, SCOPE: the sample source, NULL until found
    DdViz*         viz;                // SPECTRUM, SCOPE: what it shows (NULL: out of memory, nothing drawn)
} DdLive;

// Sprite ids (SP entries, and the CB and TR marks). 0 and unknown ids draw nothing.
enum {
    DD_SP_NONE = 0, DD_SP_COUNTER, DD_SP_TORUS, DD_SP_CHECK_ON, DD_SP_CHECK_OFF,
    DD_SP_TREE_OPEN, DD_SP_TREE_SHUT, DD_SP_TERMINAL, DD_SP_FILES, DD_SP_AUDIO,
    DD_SP_SYSTEM, DD_SP_CLOCK, DD_SP_LOGO, DD_SP_GENERIC, DD_SP_INFO
};
#define DD_SP_LAST  DD_SP_INFO
// The app icons (counter, terminal, files, audio, system, clock, logo, generic, info) are bitmaps
// (dd_icons.h): the DD_ICON x DD_ICON one in a box at least that big, else the 16 x 16 one, centred in
// the box and cut to it. Torus and the checkbox and tree marks are line drawings scaled to the box.
#define DD_ICON     32

// A run of characters of one TEXT entry that justification placed: text[off..off+len)
// at x,y (document coordinates). A word that spans two entries is two pieces.
typedef struct {
    U32 entry;
    U16 off, len;
    I32 x, y;
} DdSeg;

#define DD_MAX_WORDS  512              // words in a paragraph that is justified
#define DD_MAX_SEGS   8192             // pieces in a document that is justified

typedef struct {
    U32      count;
    DdEntry* e;                        // NULL when count is 0
    Bool     justify;                  // JU,1 seen last
    char     title[DD_TITLE_MAX];      // APP metadata; empty if none
    U32      sprite;                   // APP metadata
    I32      height;                   // dd_layout: content height in pixels
    DdSeg*   segs;                     // dd_layout: the pieces of justified text, or NULL
    U32      nsegs, capsegs;           // used, allocated
    DdLive*  live;                     // src/dd_window.c: one per VAL, BAR and LIST, or NULL
    U32      nlive;
    const Surface* ground;             // NULL: live elements are painted on WIN_PAPER; else on this
    I32      gx, gy;                   //   surface's pixels, the document's (0, 0) being its (gx, gy) (panels)
} Dd;

// NULL only when out of memory or len > DD_MAX_SOURCE. src need not be
// NUL-terminated and may hold any bytes.
Dd* dd_parse(const char* src, size_t len);
// The grammar of the APP tag, used by dd_parse and by the launcher: t, len is the
// tag without its $$ (`APP,"Title"` or `APP,"Title",sprite`). TRUE with the title
// (at most title_max - 1 characters, cleaned) and the sprite number (0 if absent,
// at most DD_NUM_MAX). Anything else, or text after it, is FALSE.
Bool dd_app_line(const char* t, size_t len, char* title, U32 title_max, I32* sprite);
U0  dd_free(Dd* d);

// Positions every entry from 0,0 in document coordinates for a window
// `width` pixels wide (below 8 counts as 8) and sets d->height. Cells are
// 8x16, a line is 18 high (taller if an entry is). Entries inside a
// collapsed tree (up to the next tree) get x,y,w,h = 0 (a sprite keeps its
// asked size). TEXT, ERROR and VAL wider than the window become a block that
// breaks at the width; any other single element wider than the window sits
// at x = 0 and overflows. Run again after dd_toggle says so.
//
// With d->justify, a paragraph (consecutive TEXT entries that start a line,
// up to a NEWLINE or any other entry) is set by dd_justify: words are runs
// of non-space characters (a colour change inside a word does not split it),
// the lines break where dd_justify says, the spare pixels of every line but
// the last go to its first gaps, and the last line is left-aligned with plain
// one-cell spaces. The entries stay as they are (their x,y,w,h the box of
// their pieces); the pieces are d->segs. A paragraph is wrapped as before,
// not justified, if it starts after another entry on its line, has a word wider
// than the window, more than DD_MAX_WORDS words,
// or the document has more than DD_MAX_SEGS pieces or no memory for them.
// Without justify nothing changes.
U0 dd_layout(Dd* d, I32 width);

// Breaks n words (word_w: widths in pixels) into lines of `width` pixels with
// `space` between words, minimising the total of a per-line cost (the lab's
// Knuth-Plass demerits: cubic in the spare room as a percentage of the width,
// a flat 10 for the last line; a line that does not fit, which only a single
// word can be, costs 100000). Writes the index one past the last word of
// each line to line_end (room for n) and returns the number of lines. 0 if n
// is 0 or over DD_MAX_WORDS. Of equal costs the setting with the shortest last
// line wins. Time O(n * words per line). Not re-entrant.
U32 dd_justify(const U16* word_w, U32 n, I32 width, I32 space, U16* line_end);

// Draws sprite `id` (DD_SP_*) in the box x,y,w,h: the line drawings in
// colour fg, the icons from their bitmaps (fg unused); never outside the box.
// Nothing for an unknown id, a w or h under 1 or a box off the surface; sides
// over 4096 count as 4096.
U0 dd_sprite(Surface* s, U32 id, I32 x, I32 y, I32 w, I32 h, U32 fg);
// The first clickable entry (BUTTON, LINK, CHECK, TREE header) whose box
// holds the point, or NULL. Pure: changes nothing. Entries inside a
// collapsed tree are never returned.
DdEntry* dd_hit(Dd* d, I32 x, I32 y);
// Flips a tree (folded or not) or a checkbox. TRUE if the layout must run
// again (a tree); FALSE for a checkbox, another kind, or an entry not of d.
Bool dd_toggle(Dd* d, DdEntry* e);

// The value of a BAR as shown: decimal text read as 0..1000. Anything that
// is not wholly an optional sign and digits is 0, a negative is 0, over 1000
// is 1000.
I32  dd_bar_value(const char* text);
// Splits an action `name` or `name arg` at the first space: name (up to
// nmax - 1 characters) and arg (the rest after the spaces, up to amax - 1).
// FALSE, with both empty, if there is no name (empty, or starts with a space).
Bool dd_split_action(const char* action, char* name, U32 nmax, char* arg, U32 amax);

// Draws the entries onto s, the document scrolled up by scroll_y pixels (the
// caller clears s first and runs dd_layout). Kinds: text in its colour; a
// button with a bevel; a link underlined; a checkbox as "[X] " or "[ ] " and
// a tree as "[-] " or "[+] " before the text; a sprite as an outline of its
// size until sprites are drawn; an error in dark red. A bound VAL
// is its value on paper in its box, a BAR a dark outline with the level
// filled in the text colour, a LIST its rows from d->live[].top, the
// selected one white on blue; an unbound service is a dark red
// `[no service NAME]` cut to the box. Unbound documents paint nothing for them. Wide TEXT and ERROR break at w / 8 characters as the
// layout made them; wide buttons, links and checkboxes are cut by s.
U0 dd_paint(Dd* d, Surface* s, I32 scroll_y);
// Row r of a bound LIST into out (DD_TEXT_MAX + 1 bytes; empty if none): non-zero
// if the row exists. 0 when the service is missing or has no list.
U32 dd_list_row(const DdLive* l, U32 r, char* out);
// Entry i alone, as dd_paint draws it, with the document point (dx, dy) at the
// surface's top-left (dd_paint is dd_paint_at(d, i, s, 0, scroll_y) for all i).
U0 dd_paint_at(Dd* d, U32 i, Surface* s, I32 dx, I32 dy);

// Document windows (src/dd_window.c): 72 x 24 characters, resizable, the
// last row a status line. The window owns the Dd and frees it on close.
// Up/Down scroll a line, PageUp/PageDown a view, Home/End the ends. A click
// on a checkbox flips it, on a tree folds it, on a button or link runs its
// action: `open:NAME` loads NAME from the document's folder in the same
// window (a plain name only: no '/', no "..", not empty; refused with a
// message in the status line and on the console), any other action is a
// service action, or a console line if there is no such service. NULL (and why)
// if the file cannot be read, is over DD_MAX_SOURCE, or there is no memory or window.
Window* dd_open(const char* path, char* why, U32 why_max);
// src need not outlive the call. base_dir (NULL: none, so open: is refused)
// is the folder `open:` names are looked up in.
Window* dd_open_source(const char* src, size_t len, const char* base_dir, const char* title);
Bool    dd_plain_name(const char* name);    // the rule open: applies; the launcher applies it to app names too
U0      dd_shell_register(U0);              // doc open <file.DD>, doc status, doc set <name> <value>

// Live elements (VAL, BAR, LIST): a document window finds each one's service
// item when it is opened. Called from product_poll: at most every 100 ms it
// reads the values of the bound windows that are not minimised and repaints
// (only the element, only the part on screen) what changed. A service that
// does not exist yet is looked up again at every poll. A LIST longer than the
// window is read only for the rows that fit, so at most DD_MAX_LIVE elements of
// that size bound a pass; a change in rows off screen is seen when they come in.
U0 dd_poll(U0);

// Logic in a cell (src/apps.c starts the cell, see apps.h). A document can have one cell: BT,"label",n
// sends it the event CELL_IN_ACTION | n, and its doc_set(name, value) calls store values (at most 16
// names of 63 characters, values of 63, in the window's own table) that VAL and BAR show before they
// look for a service of that name. Only that document sees them. A value is text and nothing else: it
// is never parsed as markup and never runs an action. Storing does not repaint; the 10 Hz poll does.
Bool dd_is_doc(const Window* w);
U0   dd_cell_attach(Window* w, U32 cell, U32 gen);        // gen: cell_app_generation of the job
Bool dd_cell_set(Window* w, U32 cell, U32 gen, const char* name, const char* value);   // FALSE: refused
U0   dd_set_status(Window* w, const char* msg);          // the status line of a document window (a menu too)
U0   dd_cell_ended(Window* w, const char* how);            // status line: the values are frozen
U0 dd_poll_now(U0);                        // the same pass with no 100 ms limit (desktop bench)
// The studio's frame (dd_poll runs it every DD_VIZ_MS while a document has a SPECTRUM or SCOPE): for the ones on
// screen, the source read once (the FFT once if a SPECTRUM is shown), each moved on and repainted over its box;
// back to the idle picture once when the source stops playing; nothing at all, counted in dd_viz_skipped, when
// the source says the sound needs the time. TRUE if a frame was analysed (desktop bench calls it directly).
Bool dd_viz_now(U0);

// Panels (desktop.h) hold built-in documents: no status line, no scrolling, no keys; the document starts
// (padx, pady) into the panel and its live elements are painted on the panel's ground. dd_panel_set
// gives panel p the document src (parsed now, bound, replacing the one it had; FALSE: out of memory,
// nothing changed); overlay is drawn after every full paint, on_live after a live element is repainted
// (either may be NULL). Nothing is drawn until dd_panel_draw, which lays the document out for the
// panel's width less 2 * padx and paints it whole. dd_panel_measure lays it out for `width` and gives
// the extent of its entries. Clicks run actions as in a window; dd_poll reads its live elements.
Bool dd_panel_set(Window* p, const char* src, size_t len, I32 padx, I32 pady, U0 (*overlay)(Window* w),
                  U0 (*on_live)(Window* w));
U0   dd_panel_measure(Window* p, I32 width, I32* w, I32* h);
U0   dd_panel_draw(Window* p);
Dd*  dd_panel_doc(Window* p);              // its document, or NULL
extern U64 dd_repaints;                     // element repaints since boot
extern U64 dd_repaint_px;                   // the pixels they showed: each one its element's visible box
extern U64 dd_panel_repaints;               // the same two for the panels' documents (top bar, dock), apart
extern U64 dd_panel_px;
extern U64 dd_widget_repaints;              // the same two for CLOCK and GAUGE elements, wherever they are, apart
extern U64 dd_widget_px;                    //   from both (a clock repaints every second)
extern U64 dd_viz_repaints;                 // the same two for SPECTRUM and SCOPE elements, apart from all three
extern U64 dd_viz_px;
extern U64 dd_viz_frames;                   // studio frames analysed (a source read, the FFT run if a SPECTRUM is shown)
extern U64 dd_viz_skipped;                  // frames skipped because the sound's ring was low (the audio comes first)

// The widgets' drawing (src/dd_widget.c), on the ground already painted, clipped to s. dd_clock_draw: a face
// d pixels across in the box (x, y, d, d), "UTC" in it and, if text holds a time ("... HH:MM:SS ..." as
// sys.time gives it), the hands. dd_gauge_draw: in the box (x, y, w, d + DD_GAUGE_TEXT_H), the ring d across
// centred at the top, the label in its middle and the value under it (see GAUGE above).
U0   dd_clock_draw(Surface* s, I32 x, I32 y, I32 d, const char* text);
U0   dd_gauge_draw(Surface* s, I32 x, I32 y, I32 w, I32 d, const char* label, const char* value);
// The time in sys.time's text "YYYY-MM-DD HH:MM:SS UTC": FALSE if it is not one.
Bool dd_clock_hms(const char* text, I32* h, I32* m, I32* sec);
// A gauge's value: decimal digits only, 0..1000 (more is 1000); -1 for anything else (a state).
I32  dd_gauge_number(const char* text);

// The studio's drawing (src/dd_studio.c), whole inside the box (x, y, w, h), clipped to s. dd_spectrum_draw: a
// panel with "SPECTRUM", the bands as columns of 3-pixel segments (2 lit), lit up to level (cyan, amber above
// 60% of the height, red above 85%), the segment at peak in the text colour, frequency labels under them where
// those frequencies fall. Nothing if w < DD_SPECTRUM_W_MIN, h < DD_SPECTRUM_H_MIN or bands out of range.
// dd_scope_draw: the waveform of `frames` stereo frames (L cyan over R amber) on a graticule, or a flat line
// with fewer than 2; xy: each frame a dot at (side, mid) in a ring, a centre dot with none. Nothing if a side
// is under DD_SCOPE_MIN. dd_scope_take copies at most DD_SCOPE_FRAMES frames from the first rising zero crossing
// of L in the first half of `frames` (or from 0) to out; the number copied. dd_spectrum_step moves the bars and
// peaks a frame on toward `now` (NULL: silence): a bar rises at once and falls DD_BAR_FALL at most; a peak
// follows a rise, holds DD_PEAK_HOLD frames, then falls DD_PEAK_FALL a frame, never below its bar.
U0   dd_spectrum_draw(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 bands, const I16* level, const I16* peak);
U0   dd_scope_draw(Surface* s, I32 x, I32 y, I32 w, I32 h, Bool xy, const I16* stereo, U32 frames);
U32  dd_scope_take(const I16* stereo, U32 frames, I16* out);
U0   dd_spectrum_step(I16* level, I16* peak, I16* hold, const I16* now, U32 bands);

#endif // DOLDOC_H
