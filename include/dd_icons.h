#ifndef DD_ICONS_H
#define DD_ICONS_H

#include "types.h"
#include "doldoc.h"

// The app icons as bitmaps, made from the SVG sources in art/icons/ by
// tools/gen_icons.py into the generated src/dd_icons.c (rsvg-convert is only
// needed to regenerate it, not to build). Each icon comes in two sizes,
// DD_ICON_BIG and DD_ICON_SMALL squares, as packed RGB (0x00RRGGBB, straight)
// and an alpha mask (0 transparent .. 255 opaque), row by row, no padding.
// dd_sprite draws them with surf_blit_masked.

#define DD_ICON_BIG    32
#define DD_ICON_SMALL  16
#define DD_ICON_COUNT  10

typedef struct {
    U32        id;                      // DD_SP_*
    const U32* rgb32;                   // DD_ICON_BIG x DD_ICON_BIG
    const U8*  a32;
    const U32* rgb16;                   // DD_ICON_SMALL x DD_ICON_SMALL
    const U8*  a16;
} DdIcon;

extern const DdIcon dd_icons[DD_ICON_COUNT];

#endif // DD_ICONS_H
