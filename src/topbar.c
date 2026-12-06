// ============================================================================
// YesOS Desktop - the top bar (see shellbar.h): two panels holding built-in
// documents, and the services their elements read. Every value shown is
// read from the kernel when the document polls it: the focused window's
// title, the wall clock (the Goldfish RTC, UTC) or with no RTC the uptime (CLINT mtime), the heap in use and the heap's size (MemStats:
// heap_used over heap_end - heap_start), the audio state (the audio service,
// or no HD Audio).
// ============================================================================

#include "shellbar.h"
#include "doldoc.h"
#include "display.h"
#include "hda.h"
#include "kprintf.h"
#include "memory.h"
#include "svc.h"
#include "timer.h"
#include "rtc.h"

volatile ShellProbe topbar_probe;

// The left panel's document is made for the width it gets: the title's VAL reserves the characters that
// fit after the button (at most TITLE_CHARS), so it never wraps; none fit: no title; no room for the
// button: the panel is not placed.
#define TITLE_CHARS  36
#define BUTTON_W     ((5 + 2) * 8)                  // BT "YesOS": the label and a cell each side
#define TITLE_X      (TOPBAR_PADX + BUTTON_W + 8)   // the gap after a button
#define LEFT_MIN     (2 * TOPBAR_PADX + BUTTON_W)
static char s_left_src[96];
static I32  s_title_chars = -1;                     // the VAL's characters in s_left_src; -1: none set
static const char s_right_src[] =
    "$$VAL,\"topbar.uptime\",12,\"topbar.report\"$$"
    "$$VAL,\"topbar.heap\",16,\"topbar.report\"$$"
    "$$VAL,\"topbar.audio\",13,\"dock.open @9\"$$";            // @9: the app with the audio sprite

static Window* s_left;
static Window* s_right;

// ---- services --------------------------------------------------------------------------

static U0 val_title(char* out, U32 max) {
    Window* w = desktop_window(desktop_state()->focus);
    StrNCpy(out, w ? w->title : "", max);
    out[max - 1] = '\0';
}

// The wall clock when there is an RTC ("14:05 UTC", whole minutes), else the uptime.
static U0 val_uptime(char* out, U32 max) {
    U64 secs;
    if (rtc_seconds(&secs)) {
        RtcTime t;
        rtc_civil(secs, &t);
        ksnprintf(out, max, "%02u:%02u UTC", (U64)t.hour, (U64)t.min);
        return;
    }
    U64 min = timer_get_uptime_ms() / 60000;
    ksnprintf(out, max, "Up %uh %02um", min / 60, min % 60);
}

#define MIB (1024 * 1024)

// The heap in use, rounded to MiB, over the heap's size: the kernel's bounds, the ceiling of every Malloc.
static U0 val_heap(char* out, U32 max) {
    MemStats m = mem_get_stats();
    ksnprintf(out, max, "Heap %u/%u MiB", (m.heap_used + MIB / 2) / MIB, (m.heap_end - m.heap_start) / MIB);
}

static U0 val_audio(char* out, U32 max) {
    char st[16];
    const SvcItem* it = svc_find("audio.state");
    if (!hda_state()->ready || !it || !it->value) { StrNCpy(out, "No audio", max); out[max - 1] = '\0'; return; }
    it->value(st, sizeof(st));
    st[sizeof(st) - 1] = '\0';
    ksnprintf(out, max, "Audio %s", st);
}

static U0 act_start(const char* arg) {
    (U0)arg;
    if (desktop_on_start) desktop_on_start();
}

// The figures behind the badges, in full, on the console.
static U0 act_report(const char* arg) {
    (U0)arg;
    MemStats m = mem_get_stats();
    U64 ms = timer_get_uptime_ms();
    char now[32];
    if (!rtc_format(now, sizeof(now))) StrNCpy(now, "no RTC", sizeof(now));
    kprintf("[TOPBAR] uptime %u.%03u s; heap in use %u of %u bytes (%u allocations); time %s\n", ms / 1000, ms % 1000,
            m.heap_used, m.heap_end - m.heap_start, m.num_allocations, now);
    desktop_front(0);
}

static const SvcItem s_items[] = {
    { "topbar.title",  val_title,  NULL, NULL },
    { "topbar.uptime", val_uptime, NULL, NULL },
    { "topbar.heap",   val_heap,   NULL, NULL },
    { "topbar.audio",  val_audio,  NULL, NULL },
    { "topbar.start",  NULL, NULL, act_start },
    { "topbar.report", NULL, NULL, act_report },
};

// ---- the panels --------------------------------------------------------------------------

// The probe's values: the texts the documents' live elements hold (cut to their boxes), which are what is
// painted: the title (or "" if the left panel shows none) and the badges.
static U0 probe(Window* w) {
    (U0)w;
    Window* ps[2] = { s_left, s_right };
    for (U32 k = 0; k < TOPBAR_VALS; k++) topbar_probe.val[k][0] = '\0';
    for (U32 i = 0; i < 2; i++) {
        Dd* d = dd_panel_doc(ps[i]);
        if (!d || !ps[i]->placed) continue;
        for (U32 j = 0, k = i == 0 ? 0 : 1; d->live && j < d->nlive && k < TOPBAR_VALS; j++, k++) {
            U32 n = 0;
            for (; d->live[j].text[n] && n < TOPBAR_VAL_MAX - 1; n++) topbar_probe.val[k][n] = d->live[j].text[n];
            topbar_probe.val[k][n] = '\0';
        }
    }
    topbar_probe.seq++;
}

// A line along the bar's bottom row.
static U0 overlay(Window* w) {
    surf_fill(&w->content, 0, w->content.h - 1, w->content.w, 1, TOPBAR_LINE);
    probe(w);
}

// The left panel's document with a title of `chars` characters (0: none). FALSE: out of memory.
static Bool set_left(I32 chars) {
    if (chars == s_title_chars) return TRUE;
    if (chars > 0)
        ksnprintf(s_left_src, sizeof(s_left_src), "$$BT,\"YesOS\",\"topbar.start\"$$$$VAL,\"topbar.title\",%u$$", (U64)chars);
    else
        ksnprintf(s_left_src, sizeof(s_left_src), "$$BT,\"YesOS\",\"topbar.start\"$$");
    if (!dd_panel_set(s_left, s_left_src, StrLen(s_left_src), TOPBAR_PADX, TOPBAR_PADY_L, overlay, probe)) return FALSE;
    s_title_chars = chars;
    return TRUE;
}

U0 topbar_place(U0) {
    DisplayState* d = display_state();
    if (!d->ready || !s_left || !s_right) return;
    I32 cw, ch;
    dd_panel_measure(s_right, (I32)d->width, &cw, &ch);
    U32 rw = (U32)cw + 2 * TOPBAR_PADX;
    if (rw > d->width) rw = d->width;
    if (desktop_panel_place(s_right, (I32)(d->width - rw), 0, rw, TOPBAR_H)) dd_panel_draw(s_right);
    I32 lw = (I32)(d->width - rw), chars = (lw - TITLE_X - TOPBAR_PADX) / 8;
    if (chars > TITLE_CHARS) chars = TITLE_CHARS;
    if (chars < 0) chars = 0;
    if (lw < LEFT_MIN || !set_left(chars)) { desktop_panel_hide(s_left); probe(s_left); return; }
    if (desktop_panel_place(s_left, 0, 0, (U32)lw, TOPBAR_H)) dd_panel_draw(s_left);
}

U0 topbar_init(U0) {
    topbar_probe.magic = SHELL_PROBE_MAGIC;
    topbar_probe.sep = -1;
    svc_register(s_items, sizeof(s_items) / sizeof(s_items[0]));
    s_left = desktop_new_panel(TRUE, THEME_CARD, TOPBAR_ALPHA, FALSE);
    s_right = desktop_new_panel(TRUE, THEME_CARD, TOPBAR_ALPHA, FALSE);
    if (!s_left || !s_right ||
        !set_left(TITLE_CHARS) ||
        !dd_panel_set(s_right, s_right_src, sizeof(s_right_src) - 1, TOPBAR_PADX, TOPBAR_PADY_R, overlay, probe)) {
        kprintf("topbar: no memory for the top bar\n");
        return;
    }
    topbar_place();
}
