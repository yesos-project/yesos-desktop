#ifndef SURFACE_H
#define SURFACE_H

#include "types.h"

// A rectangle of 32-bit pixels (0x00RRGGBB) to draw on: the framebuffer, a
// window's own contents kept off the screen, or a view into either. Every
// call clips to the surface, coordinates may be negative, and `damage` (if
// set) is told which part changed, so the desktop can show it.

typedef struct Surface Surface;
typedef U0 (*SurfaceDamageFn)(Surface* s, I32 x, I32 y, I32 w, I32 h);

struct Surface {
    U32*            px;
    I32             w, h;
    U32             pitch;              // in pixels
    SurfaceDamageFn damage;             // NULL: nobody to tell
    U0*             owner;              // for the damage callback
};

// A view of the part (x, y, w, h) of s, already clipped; no damage callback.
Surface surf_view(const Surface* s, I32 x, I32 y, I32 w, I32 h);
U0      surf_fill(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 rgb);
// One character of the core's font; bg painted when opaque.
U0      surf_glyph(Surface* s, I32 x, I32 y, U32 cp, U32 fg, U32 bg, Bool opaque);
// UTF-8 text on one line, transparent background. Returns the x after it.
I32     surf_text(Surface* s, I32 x, I32 y, const char* utf8, U32 fg);
// A line from (x0, y0) to (x1, y1), both ends included, one pixel per step of
// the longer side (the minor side rounded half up), clipped to the surface.
// Any I32 coordinates are fine: the visible part is found without walking the
// rest, in 64-bit integers.
U0      surf_line(Surface* s, I32 x0, I32 y0, I32 x1, I32 y1, U32 rgb);
// In (x, y, w, h), move the rows up by dy; the freed rows are painted bg.
U0      surf_scroll(Surface* s, I32 x, I32 y, I32 w, I32 h, I32 dy, U32 bg);
// Copy all of src to (x, y) on dst (different buffers).
U0      surf_blit(Surface* dst, I32 x, I32 y, const Surface* src);
// Blending: src over dst by a/255, per channel, (src * a + dst * (255 - a) + 127) / 255.
// Blend `rgb` over (x, y, w, h) with opacity alpha (0..255).
U0      surf_tint(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 rgb, U8 alpha);
// Fill (x, y, w, h) with a vertical gradient: row i of h is top + (bottom - top) * i / (h - 1)
// per channel, truncated toward zero (h == 1: top). The rows are those of the whole
// rectangle, so clipping does not change a row's colour.
U0      surf_gradient_v(Surface* s, I32 x, I32 y, I32 w, I32 h, U32 top, U32 bottom);
// Filled circle around the point (cx, cy), anti-aliased by 4x4 samples per pixel
// (a sample is inside when its squared distance is within r*r). r <= 0: nothing.
U0      surf_circle(Surface* s, I32 cx, I32 cy, I32 r, U32 rgb);
// One pixel wide circle around the pixel (cx, cy) (integer midpoint algorithm, each
// pixel once), blended with opacity alpha. r == 0 is the single pixel; r < 0 nothing.
U0      surf_ring(Surface* s, I32 cx, I32 cy, I32 r, U32 rgb, U8 alpha);
// Paint rgb at (x, y) through a w x h mask of opacities (rows mask_pitch bytes apart).
U0      surf_mask(Surface* dst, I32 x, I32 y, const U8* mask, I32 w, I32 h, U32 mask_pitch, U32 rgb);
// Like surf_blit, but each pixel of src is blended by the matching mask byte (src->w x src->h,
// rows mask_pitch bytes apart).
U0      surf_blit_masked(Surface* dst, I32 x, I32 y, const Surface* src, const U8* mask, U32 mask_pitch);

#endif // SURFACE_H
