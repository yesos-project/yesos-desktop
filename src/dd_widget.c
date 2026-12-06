// ============================================================================
// YesOS Desktop - the DolDoc widgets (see doldoc.h): CLOCK, an analog face,
// and GAUGE, a ring for a value 0..1000. Integer only: angles are indices
// into the 1024-point sine table (src/sine_q15.c), points are rounded from
// Q15 products, the ring's edge is anti-aliased with 4 x 4 samples a pixel
// as surf_circle does. Everything clips to the surface. The pixel model of
// every rule here is in tools/test_widgets.py.
// ============================================================================

#include "doldoc.h"
#include "theme.h"
#include "surface.h"

extern const I16 g_sine_q15[1024];

#define DD_CW            8
#define DD_CH            16
#define CLOCK_FACE       THEME_DEEP
#define CLOCK_RIM        THEME_BORDER
#define CLOCK_BEZEL      THEME_RAISED
#define DD_CLOCK_NUMERALS 96            // numerals and minute ticks from this size
#define CLOCK_TICK       THEME_MUTED
#define CLOCK_TICK_MAJOR THEME_TEXT     // 12, 3, 6 and 9
#define CLOCK_HAND       THEME_TEXT
#define CLOCK_SECOND     THEME_ACCENT
#define CLOCK_LABEL      THEME_TEXT
#define GAUGE_TRACK      THEME_RAISED
#define GAUGE_ARC        THEME_ACCENT
#define GAUGE_TEXT       THEME_TEXT

static I32 sin_q(U32 a) { return g_sine_q15[a & 1023]; }
static I32 cos_q(U32 a) { return g_sine_q15[(a + 256) & 1023]; }
static I32 q15(I64 v) { return (I32)((v + 16384) >> 15); }       // rounded, half up (arithmetic shift)

// t pixels from (cx, cy) at angle a (1024ths of a turn, clockwise from 12): one dot of side `th`
// centred on that point (th / 2 to its left and above).
static U0 dot(Surface* s, I32 cx, I32 cy, I32 t, U32 a, I32 th, U32 rgb) {
    surf_fill(s, cx + q15((I64)t * sin_q(a)) - th / 2, cy - q15((I64)t * cos_q(a)) - th / 2, th, th, rgb);
}

// A ray from r0 to r1 pixels out (both included; r0 < 0 is a tail behind the centre).
static U0 ray(Surface* s, I32 cx, I32 cy, I32 r0, I32 r1, U32 a, I32 th, U32 rgb) {
    for (I32 t = r0; t <= r1; t++) dot(s, cx, cy, t, a, th, rgb);
}

static Bool digits2(const char* p, I32* v) {
    if (p[0] < '0' || p[0] > '9' || p[1] < '0' || p[1] > '9') return FALSE;
    *v = (p[0] - '0') * 10 + (p[1] - '0');
    return TRUE;
}

Bool dd_clock_hms(const char* t, I32* h, I32* m, I32* sec) {
    if (!t) return FALSE;
    U32 n = 0;
    while (n < 20 && t[n]) n++;
    if (n < 19 || t[10] != ' ' || t[13] != ':' || t[16] != ':') return FALSE;   // YYYY-MM-DD HH:MM:SS
    if (!digits2(t + 11, h) || !digits2(t + 14, m) || !digits2(t + 17, sec)) return FALSE;
    return *h < 24 && *m < 60 && *sec < 60;
}

static U0 text_at(Surface* s, I32 x, I32 y, const char* t, I32 n, U32 rgb) {
    for (I32 k = 0; k < n; k++) surf_glyph(s, x + k * DD_CW, y, (U32)(U8)t[k], rgb, 0, FALSE);
}

// The face: a bezel, a tick a minute and a longer one an hour (longest at 12, 3, 6 and 9), the
// numerals 12, 3, 6 and 9 when the face is at least DD_CLOCK_NUMERALS across, "UTC" above the
// centre; then the hour, minute and second hands (the second with a tail) and the hub.
U0 dd_clock_draw(Surface* s, I32 x, I32 y, I32 d, const char* text) {
    if (d < DD_WIDGET_MIN) return;
    I32 cx = x + d / 2, cy = y + d / 2, r = d / 2 - 1;
    surf_circle(s, cx, cy, r, CLOCK_RIM);
    surf_circle(s, cx, cy, r - 2, CLOCK_FACE);
    surf_ring(s, cx, cy, r - 2, CLOCK_BEZEL, 255);
    for (U32 k = 0; k < 60; k++) {
        U32 a = k * 256 / 15;
        if (k % 15 == 0)     ray(s, cx, cy, r - 12, r - 5, a, 2, CLOCK_TICK_MAJOR);
        else if (k % 5 == 0) ray(s, cx, cy, r - 9, r - 5, a, 2, CLOCK_TICK_MAJOR);
        else if (d >= DD_CLOCK_NUMERALS) ray(s, cx, cy, r - 6, r - 5, a, 1, CLOCK_TICK);
    }
    if (d >= DD_CLOCK_NUMERALS) {
        I32 n = r - 22;
        text_at(s, cx - DD_CW, cy - n - 8, "12", 2, CLOCK_LABEL);
        text_at(s, cx + n - DD_CW / 2, cy - 8, "3", 1, CLOCK_LABEL);
        text_at(s, cx - DD_CW / 2, cy + n - 8, "6", 1, CLOCK_LABEL);
        text_at(s, cx - n - DD_CW / 2, cy - 8, "9", 1, CLOCK_LABEL);
        text_at(s, cx - 3 * DD_CW / 2, cy - r * 3 / 10 - 12, "UTC", 3, CLOCK_TICK);
    }
    I32 h, m, sec;
    if (!dd_clock_hms(text, &h, &m, &sec)) return;     // no time: the face alone
    ray(s, cx, cy, -3, r * 5 / 10, (U32)(((h % 12) * 60 + m) * 1024 / 720), 3, CLOCK_HAND);
    ray(s, cx, cy, -3, r * 75 / 100, (U32)((m * 60 + sec) * 1024 / 3600), 2, CLOCK_HAND);
    ray(s, cx, cy, -(r / 5), r - 8, (U32)(sec * 1024 / 60), 1, CLOCK_SECOND);
    surf_circle(s, cx, cy, 4, CLOCK_HAND);
    surf_circle(s, cx, cy, 2, CLOCK_SECOND);
}

I32 dd_gauge_number(const char* t) {
    if (!t || !*t) return -1;
    I32 v = 0;
    for (; *t; t++) {
        if (*t < '0' || *t > '9') return -1;
        if (v <= 1000) v = v * 10 + (*t - '0');
    }
    return v > 1000 ? 1000 : v;
}

// Is the sample (X, Y) (from the ring's centre, y down) within the arc from 12 o'clock clockwise to v / 1000
// of a turn? The arc's end is E = (sin a, -cos a), a = v * 1024 / 1000; cross products decide the side.
static Bool in_arc(I64 X, I64 Y, I32 v, I64 ex, I64 ey, U32 a) {
    if (v >= 1000) return TRUE;
    if (v <= 0) return FALSE;
    if (a <= 512) return (X > 0 || (X == 0 && Y < 0)) && X * ey - Y * ex >= 0;
    return !(X < 0 && ex * Y - ey * X > 0);
}

U0 dd_gauge_draw(Surface* s, I32 x, I32 y, I32 w, I32 d, const char* label, const char* value) {
    if (d < DD_WIDGET_MIN) return;
    I32 sx = x + (w - d) / 2, sy = y, th = d / 8;
    I32 v = dd_gauge_number(value);
    U32 a = v > 0 ? (U32)(v * 1024 / 1000) : 0;
    I64 ex = sin_q(a), ey = -cos_q(a);
    I64 ro2 = 16 * (I64)d * d, ri2 = 16 * (I64)(d - 2 * th) * (d - 2 * th);   // in eighths of a pixel, squared
    for (I32 py = 0; py < d; py++) {
        if (sy + py < 0 || sy + py >= s->h) continue;
        for (I32 px = 0; px < d; px++) {
            if (sx + px < 0 || sx + px >= s->w) continue;
            U32 nt = 0, na = 0;
            for (I32 j = 0; j < 4; j++) {
                I64 Y = 8 * py + 2 * j + 1 - 4 * d;
                for (I32 i = 0; i < 4; i++) {
                    I64 X = 8 * px + 2 * i + 1 - 4 * d, r2 = X * X + Y * Y;
                    if (r2 >= ro2 || r2 < ri2) continue;
                    nt++;
                    if (in_arc(X, Y, v, ex, ey, a)) na++;
                }
            }
            if (nt) surf_tint(s, sx + px, sy + py, 1, 1, GAUGE_TRACK, (U8)(nt * 255 / 16));
            if (na) surf_tint(s, sx + px, sy + py, 1, 1, GAUGE_ARC, (U8)(na * 255 / 16));
        }
    }
    I32 n = 0, room = (d - 2 * th) / DD_CW;
    while (label && label[n] && n < DD_GAUGE_LABEL) n++;
    if (n > room) n = room;
    text_at(s, sx + d / 2 - n * DD_CW / 2, sy + d / 2 - DD_CH / 2, label, n, GAUGE_TEXT);
    char buf[DD_TEXT_MAX + 1];
    const char* t = value ? value : "";
    if (v >= 0) {                                       // a percentage: v / 10, whole
        I32 p = v / 10, k = 0;
        char tmp[4];
        I32 q = 0;
        do { tmp[q++] = (char)('0' + p % 10); p /= 10; } while (p && q < 4);
        while (q) buf[k++] = tmp[--q];
        buf[k++] = '%';
        buf[k] = '\0';
        t = buf;
    }
    I32 len = 0, cols = w / DD_CW;
    while (t[len] && len < DD_TEXT_MAX) len++;
    if (len > cols) len = cols;
    text_at(s, x + (w - len * DD_CW) / 2, y + d + 1, t, len, GAUGE_TEXT);
}
