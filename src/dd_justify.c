// ============================================================================
// YesOS Desktop - DolDoc line breaking (see doldoc.h, dd_justify). The lab's
// Knuth-Plass "tropical" dynamic program (yesos-lab/doldoc/doldoc_knuth_plass.c,
// kp_tropical_justify): C_j = min over i < j of C_i + d(i, j), the cost of a
// line being the lab's demerits, all integer already:
//   fits, not the last line: (1 + b)^2 with b = (spare * 100 / width)^3 / 10000
//   fits, last line:         10
//   does not fit:            only a single word may stand alone, 100000
// Two changes from the lab, both for a layout that has to fit: spaces do not
// shrink (a line wider than the width is never chosen), and the lookback is
// not cut at 32 words but stops where the words no longer fit, so the time is
// O(n * words per line). Nothing from the kernel; the host test builds it.
// ============================================================================

#include "doldoc.h"

#define KP_INF      ((I64)1 << 60)
#define KP_OVERFULL 100000

static I64 demerit(I64 spare, I64 width, Bool last) {
    if (spare < 0) return KP_OVERFULL;
    if (last) return 10;
    I64 ratio = spare * 100 / width;
    I64 bad = ratio * ratio * ratio / 10000;
    return (1 + bad) * (1 + bad);
}

U32 dd_justify(const U16* word_w, U32 n, I32 width, I32 space, U16* line_end) {
    static I64 cum[DD_MAX_WORDS + 1];            // widths of the first j words
    static I64 cost[DD_MAX_WORDS + 1];           // best cost of setting the first j words
    static U16 from[DD_MAX_WORDS + 1];           // where the last line of that best setting starts
    if (!word_w || !line_end || n == 0 || n > DD_MAX_WORDS) return 0;
    if (space < 0) space = 0;
    if (width <= 0) {                            // nothing fits: a line a word
        for (U32 i = 0; i < n; i++) line_end[i] = (U16)(i + 1);
        return n;
    }
    cum[0] = 0;
    for (U32 i = 0; i < n; i++) cum[i + 1] = cum[i] + word_w[i];
    cost[0] = 0;
    for (U32 j = 1; j <= n; j++) {
        cost[j] = KP_INF;
        from[j] = (U16)(j - 1);
        for (U32 i = j; i-- > 0;) {              // the line is words i .. j-1, widest last
            I64 natural = cum[j] - cum[i] + (I64)(j - 1 - i) * space;
            if (natural > width && i + 1 < j) break;     // wider still for every smaller i
            I64 c = cost[i] + demerit(width - natural, width, j == n);
            if (c < cost[j]) { cost[j] = c; from[j] = (U16)i; }
        }
    }
    U32 lines = 0;
    for (U32 j = n; j > 0; j = from[j]) lines++;
    U32 k = lines;
    for (U32 j = n; j > 0; j = from[j]) line_end[--k] = (U16)j;
    return lines;
}
