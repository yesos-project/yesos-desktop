// ============================================================================
// YesOS Desktop - the Goldfish RTC (see rtc.h): the wall clock, UTC, read
// from its two registers whenever a time is asked for. Integer only.
// ============================================================================

#include "rtc.h"
#include "kprintf.h"

static Bool s_present;

static U64 read_ns(U0) {
    volatile U32* r = (volatile U32*)RTC_BASE;
    U32 lo = r[RTC_TIME_LOW / 4];                   // latches TIME_HIGH
    U32 hi = r[RTC_TIME_HIGH / 4];
    return ((U64)hi << 32) | lo;
}

// Days since 1970-01-01 to a civil date (Howard Hinnant's days_from_civil, inverted), for days >= 0.
static U0 civil_from_days(U64 z, U32* y, U32* m, U32* d) {
    z += 719468;
    U64 era = z / 146097;
    U64 doe = z - era * 146097;                                      // [0, 146096]
    U64 yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;  // [0, 399]
    U64 yy = yoe + era * 400;
    U64 doy = doe - (365 * yoe + yoe / 4 - yoe / 100);                // [0, 365]
    U64 mp = (5 * doy + 2) / 153;                                    // [0, 11]
    *d = (U32)(doy - (153 * mp + 2) / 5 + 1);
    *m = (U32)(mp < 10 ? mp + 3 : mp - 9);
    *y = (U32)(yy + (*m <= 2 ? 1 : 0));
}

U0 rtc_civil(U64 secs, RtcTime* t) {
    U64 days = secs / 86400, rem = secs % 86400;
    civil_from_days(days, &t->year, &t->month, &t->day);
    t->hour = (U32)(rem / 3600);
    t->min = (U32)(rem / 60 % 60);
    t->sec = (U32)(rem % 60);
}

U0 rtc_init(U0) {
    RtcTime t;
    rtc_civil(read_ns() / 1000000000ULL, &t);
    s_present = t.year >= RTC_YEAR_MIN && t.year < RTC_YEAR_MAX;
    if (s_present) kprintf("[RTC] Goldfish RTC at 0x%x: %u-%02u-%02u %02u:%02u:%02u UTC\n", (U64)RTC_BASE, (U64)t.year,
                           (U64)t.month, (U64)t.day, (U64)t.hour, (U64)t.min, (U64)t.sec);
    else kprintf("[RTC] no usable RTC (read year %u): no wall clock, the top bar shows the uptime\n", (U64)t.year);
}

Bool rtc_present(U0) { return s_present; }

Bool rtc_seconds(U64* secs) {
    *secs = s_present ? read_ns() / 1000000000ULL : 0;
    return s_present;
}

Bool rtc_format(char* out, U32 max) {
    U64 s;
    if (!max) return FALSE;
    out[0] = '\0';
    if (!rtc_seconds(&s)) return FALSE;
    RtcTime t;
    rtc_civil(s, &t);
    ksnprintf(out, max, "%04u-%02u-%02u %02u:%02u:%02u UTC", (U64)t.year, (U64)t.month, (U64)t.day, (U64)t.hour,
              (U64)t.min, (U64)t.sec);
    return TRUE;
}
