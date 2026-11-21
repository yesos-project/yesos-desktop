#ifndef FRAME_H
#define FRAME_H

#include "types.h"
#include "surface.h"

// Window frames: rounded corners, a soft shadow and the title bar's ground. The corners and the shadow
// are masks computed once by wframe_init and drawn by table lookups; nothing is blurred per frame.
//
// Corner coverage: as surf_circle, 4 x 4 samples per pixel, a circle of radius FRAME_RADIUS round the
// point FRAME_RADIUS in from both edges. A pixel of a w x h rounded rectangle whose distances to the
// nearest vertical and horizontal edges, dx and dy, are both below FRAME_RADIUS takes the corner's
// coverage at (dx, dy); every other pixel is opaque.
//
// Shadow: black, offset 0. A pixel cx and cy pixels (along x and y) from the rectangle FRAME_RADIUS
// inside the window's is d = isqrt(cx^2 + cy^2) - FRAME_RADIUS (0 inside) from the rounded rectangle;
// below FRAME_SHADOW its opacity is FRAME_SHADOW_ALPHA * (FRAME_SHADOW - d)^2 / FRAME_SHADOW^2.
//
// Every call clips to the surface; positions may be anything, sizes below 2^30.

#define FRAME_RADIUS        8
#define FRAME_SHADOW        12
#define FRAME_SHADOW_ALPHA  130

// Computes the masks once. FALSE when there is no memory for them: then the corners are square and
// there is no shadow.
Bool wframe_init(U0);
// The four corner masks, FRAME_RADIUS x FRAME_RADIUS each, rows FRAME_RADIUS bytes apart, in the order
// top-left, top-right, bottom-left, bottom-right (all 255 if wframe_init had no memory). Panels use them.
const U8* wframe_corners(U0);
// The shadow of the window (x, y, w, h) on v. Inside the window only where the body is not opaque
// (its corners): the body is drawn over it.
U0   wframe_shadow(Surface* v, I32 x, I32 y, I32 w, I32 h);
// The border (WIN_BORDER wide) through the window's rounded rectangle and, inside it (the rectangle
// WIN_BORDER in, rounded the same), the title bar's gradient, WIN_TITLE_H high, and its highlight line;
// colours as focused or not. The contents area is left to wframe_contents.
U0   wframe_body(Surface* v, I32 x, I32 y, I32 w, I32 h, Bool focused);
// The contents c below the title bar of the window (x, y, w, h), its bottom corners rounded.
U0   wframe_contents(Surface* v, I32 x, I32 y, I32 w, I32 h, const Surface* c);

#endif // FRAME_H
