#ifndef RTC_H
#define RTC_H

#include "types.h"

// The wall clock: QEMU virt's Goldfish RTC (DTB node rtc@101000, compatible "google,goldfish-rtc"),
// read-only, UTC. Nanoseconds since 1970-01-01 00:00:00 UTC in two 32-bit registers: reading TIME_LOW
// latches TIME_HIGH. There is no time zone setting: every time shown is UTC and says so.
//
// rtc_init reads it once at boot: a reading before RTC_YEAR_MIN or from RTC_YEAR_MAX on (a missing
// device reads 0) means there is no RTC, and nothing shows a time. Desktop only (the NAS and Security
// images refuse the rtc_ symbols).

#define RTC_BASE        0x00101000ULL
#define RTC_TIME_LOW    0x00
#define RTC_TIME_HIGH   0x04
#define RTC_YEAR_MIN    2020
#define RTC_YEAR_MAX    2200

typedef struct {
    U32 year, month, day;               // month 1..12, day 1..31
    U32 hour, min, sec;
} RtcTime;

U0   rtc_init(U0);
Bool rtc_present(U0);
// Seconds since the epoch, now. FALSE (and 0) with no RTC.
Bool rtc_seconds(U64* secs);
// The civil date and time (proleptic Gregorian, UTC) of a count of seconds since the epoch.
U0   rtc_civil(U64 secs, RtcTime* t);
// "YYYY-MM-DD HH:MM:SS UTC" now into out (at least 24 bytes); FALSE (out "") with no RTC.
Bool rtc_format(char* out, U32 max);

#endif // RTC_H
