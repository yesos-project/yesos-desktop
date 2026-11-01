#ifndef DOLDOC_H
#define DOLDOC_H

#include "types.h"

// DolDoc documents: text with $$TAG,args$$ markup, parsed to a list of
// entries. This is the parse step only (src/dd_parse.c); layout and paint
// come later. The source is untrusted: every size is bounded and a bad tag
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
} Dd;

// NULL only when out of memory or len > DD_MAX_SOURCE. src need not be
// NUL-terminated and may hold any bytes.
Dd* dd_parse(const char* src, size_t len);
U0  dd_free(Dd* d);

#endif // DOLDOC_H
