// ============================================================================
// YesOS Desktop - the top bar (see shellbar.h): two panels holding built-in
// documents, and the services their elements read. Every value shown is
// read from the kernel when the document polls it: the focused window's
// title, the uptime (CLINT mtime), the heap in use and the heap's size (MemStats:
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

volatile ShellProbe topbar_probe;

static const char s_left_src[] =
    "$$BT,\"YesOS\",\"topbar.start\"$$$$VAL,\"topbar.title\",36$$";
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

static U0 val_uptime(char* out, U32 max) {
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
    if (!hda_state()->ready || !it || !it->value) { StrNCpy(out, "Audio off", max); out[max - 1] = '\0'; return; }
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
    kprintf("[TOPBAR] uptime %u.%03u s; heap in use %u of %u bytes (%u allocations)\n", ms / 1000, ms % 1000,
            m.heap_used, m.heap_end - m.heap_start, m.num_allocations);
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

// The probe's values: the texts the documents' live elements hold, which are what is painted.
static U0 probe(Window* w) {
    (U0)w;
    U32 k = 0;
    Window* ps[2] = { s_left, s_right };
    for (U32 i = 0; i < 2; i++) {
        Dd* d = dd_panel_doc(ps[i]);
        for (U32 j = 0; d && d->live && j < d->nlive && k < TOPBAR_VALS; j++, k++) {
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

U0 topbar_place(U0) {
    DisplayState* d = display_state();
    if (!d->ready || !s_left || !s_right) return;
    I32 cw, ch;
    dd_panel_measure(s_right, (I32)d->width, &cw, &ch);
    U32 rw = (U32)cw + 2 * TOPBAR_PADX;
    if (rw > d->width) rw = d->width;
    if (desktop_panel_place(s_right, (I32)(d->width - rw), 0, rw, TOPBAR_H)) dd_panel_draw(s_right);
    if (d->width > rw && desktop_panel_place(s_left, 0, 0, d->width - rw, TOPBAR_H)) dd_panel_draw(s_left);
}

U0 topbar_init(U0) {
    topbar_probe.magic = SHELL_PROBE_MAGIC;
    topbar_probe.sep = -1;
    svc_register(s_items, sizeof(s_items) / sizeof(s_items[0]));
    s_left = desktop_new_panel(TRUE, THEME_CARD, TOPBAR_ALPHA, FALSE);
    s_right = desktop_new_panel(TRUE, THEME_CARD, TOPBAR_ALPHA, FALSE);
    if (!s_left || !s_right ||
        !dd_panel_set(s_left, s_left_src, sizeof(s_left_src) - 1, TOPBAR_PADX, TOPBAR_PADY_L, overlay, probe) ||
        !dd_panel_set(s_right, s_right_src, sizeof(s_right_src) - 1, TOPBAR_PADX, TOPBAR_PADY_R, overlay, probe)) {
        kprintf("topbar: no memory for the top bar\n");
        return;
    }
    topbar_place();
}
