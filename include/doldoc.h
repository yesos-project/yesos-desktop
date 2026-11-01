#ifndef DOLDOC_H
#define DOLDOC_H

#include "types.h"
#include "surface.h"
#include "desktop.h"

// DolDoc documents: text with $$TAG,args$$ markup, parsed to a list of
// entries (src/dd_parse.c), laid out by src/dd_layout.c; paint comes later. The source is untrusted: every size is bounded and a bad tag
// becomes a visible DD_ERROR entry, never silence and never a crash.
//
// Tags: RED GREEN BLUE YELLOW CYAN MAGENTA WHITE GOLD EMERALD (text colour),
// JU,0 / JU,1 (justify), BT,"label","action", LK,"label","action",
// CB,"label",id[,0|1], TR,"title", SP,"name"[,w[,h]],
// APP,"title",sprite (document metadata, no entry),
// VAL,"name", BAR,"name",width, LIST,"name",rows.

#define DD_MAX_SOURCE   (256 * 1024)   // bytes of source accepted
#define DD_MAX_ENTRIES  4096           // entries kept; the last one is DD_ERROR if cut
#define DD_TAG_MAX      256            // characters between the $$ pair
#define DD_TEXT_MAX     256            // characters in one text entry
#define DD_TITLE_MAX    32             // APP title, with its NUL
#define DD_ACTION_MAX   128            // action string, with its NUL
#define DD_NUM_MAX      2147483647     // largest number in a tag

typedef enum {
    DD_TEXT, DD_NEWLINE, DD_BUTTON, DD_LINK, DD_CHECK, DD_TREE,
    DD_SPRITE, DD_VALUE, DD_BAR, DD_LIST, DD_ERROR
} DdKind;

typedef struct {
    DdKind kind;
    char   text[DD_TEXT_MAX + 1];      // text, label, title, name or sprite name
    char   action[DD_ACTION_MAX];      // BT and LK: the action string
    U32    fg, bg;                     // bg 0: transparent
    I32    num;                        // CB: id; BAR: width; LIST: rows
    Bool   checked;                    // CB: initial state
    Bool   collapsed;                  // TR: folded
    I32    x, y, w, h;                 // layout; SP: the size asked for (24 x 24 default)
} DdEntry;

typedef struct {
    U32      count;
    DdEntry* e;                        // NULL when count is 0
    Bool     justify;                  // JU,1 seen last
    char     title[DD_TITLE_MAX];      // APP metadata; empty if none
    U32      sprite;                   // APP metadata
    I32      height;                   // dd_layout: content height in pixels
} Dd;

// NULL only when out of memory or len > DD_MAX_SOURCE. src need not be
// NUL-terminated and may hold any bytes.
Dd* dd_parse(const char* src, size_t len);
U0  dd_free(Dd* d);

// Positions every entry from 0,0 in document coordinates for a window
// `width` pixels wide (below 8 counts as 8) and sets d->height. Cells are
// 8x16, a line is 18 high (taller if an entry is). Entries inside a
// collapsed tree (up to the next tree) get x,y,w,h = 0 (a sprite keeps its
// asked size). TEXT, ERROR and VAL wider than the window become a block that
// breaks at the width; any other single element wider than the window sits
// at x = 0 and overflows. Run again after dd_toggle says so.
U0 dd_layout(Dd* d, I32 width);
// The first clickable entry (BUTTON, LINK, CHECK, TREE header) whose box
// holds the point, or NULL. Pure: changes nothing. Entries inside a
// collapsed tree are never returned.
DdEntry* dd_hit(Dd* d, I32 x, I32 y);
// Flips a tree (folded or not) or a checkbox. TRUE if the layout must run
// again (a tree); FALSE for a checkbox, another kind, or an entry not of d.
Bool dd_toggle(Dd* d, DdEntry* e);

// Draws the entries onto s, the document scrolled up by scroll_y pixels (the
// caller clears s first and runs dd_layout). Kinds: text in its colour; a
// button with a bevel; a link underlined; a checkbox as "[X] " or "[ ] " and
// a tree as "[-] " or "[+] " before the text; a sprite as an outline of its
// size until sprites are drawn; an error in dark red. VAL, BAR and LIST
// paint nothing yet. Wide TEXT and ERROR break at w / 8 characters as the
// layout made them; wide buttons, links and checkboxes are cut by s.
U0 dd_paint(Dd* d, Surface* s, I32 scroll_y);

// Document windows (src/dd_window.c): 72 x 24 characters, resizable, the
// last row a status line. The window owns the Dd and frees it on close.
// Up/Down scroll a line, PageUp/PageDown a view, Home/End the ends. A click
// on a checkbox flips it, on a tree folds it, on a button or link runs its
// action: `open:NAME` loads NAME from the document's folder in the same
// window (a plain name only: no '/', no "..", not empty; refused with a
// message in the status line and on the console), any other action prints a
// console line and does nothing yet. NULL (and why) if the file cannot be
// read, is over DD_MAX_SOURCE, or there is no memory or window.
Window* dd_open(const char* path, char* why, U32 why_max);
// src need not outlive the call. base_dir (NULL: none, so open: is refused)
// is the folder `open:` names are looked up in.
Window* dd_open_source(const char* src, size_t len, const char* base_dir, const char* title);
U0      dd_shell_register(U0);              // doc open <file.DD>, doc status

#endif // DOLDOC_H
