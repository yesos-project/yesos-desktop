// ============================================================================
// YesOS Desktop - the widgets' column (see widgets.h): two panels below the
// windows holding built-in documents, a clock and a gauge per hart. Their
// values come from the sys service; nothing here measures or invents one.
// ============================================================================

#include "widgets.h"
#include "shellbar.h"
#include "doldoc.h"
#include "display.h"
#include "kprintf.h"
#include "rtc.h"
#include "smp.h"
#include "memory.h"

#define CLOCK_PADX  ((WIDGETS_W - WIDGET_CLOCK_D) / 2)
#define HARTS_PADX  ((WIDGETS_W - (WIDGET_HARTS_ROW * DD_GAUGE_W_MIN + (WIDGET_HARTS_ROW - 1) * 8)) / 2)

static Window* s_clock;
static Window* s_harts;
static char    s_clock_src[32];
static char    s_harts_src[16 + WIDGET_HARTS * 48];

static U0 copy_text(volatile char* out, U32 max, const char* in) {
    U32 n = 0;
    for (; in[n] && n + 1 < max; n++) out[n] = in[n];
    out[n] = '\0';
}

// The probe: what the two documents' live elements hold, which is what is painted.
static U0 probe(Window* w) {
    (U0)w;
    Dd* c = dd_panel_doc(s_clock);
    Dd* h = dd_panel_doc(s_harts);
    topbar_probe.clock_on = s_clock && s_clock->placed ? 1 : 0;
    topbar_probe.harts_on = s_harts && s_harts->placed ? 1 : 0;
    topbar_probe.clock[0] = '\0';
    if (c && c->live && c->nlive) copy_text(topbar_probe.clock, WIDGET_CLOCK_MAX, c->live[0].text);
    U32 n = 0;
    for (U32 i = 0; h && h->live && i < h->nlive && n < WIDGET_HARTS; i++) {
        const DdEntry* e = &h->e[h->live[i].entry];
        if (e->kind != DD_GAUGE) continue;
        copy_text(topbar_probe.hart[n], WIDGET_HART_MAX, h->live[i].text);
        topbar_probe.hart_id[n] = (U8)(e->action[1] - '0');     // the label: H<n>
        n++;
    }
    topbar_probe.nharts = (U8)n;
    topbar_probe.seq++;
}

// Places p at (x, *y) if it fits above the dock's strip, else hides it; *y moves past it.
static U0 place(Window* p, I32 padx, I32 pady, I32* y) {
    DisplayState* d = display_state();
    if (!p) return;
    I32 cw, ch;
    dd_panel_measure(p, WIDGETS_W - 2 * padx, &cw, &ch);
    I32 h = ch + 2 * pady, x = (I32)d->width - WIDGETS_MARGIN - WIDGETS_W;
    if (x < 0 || *y + h > (I32)d->height - DOCK_STRIP) { desktop_panel_hide(p); return; }
    if (desktop_panel_place(p, x, *y, WIDGETS_W, (U32)h)) dd_panel_draw(p);
    *y += h + WIDGETS_GAP;
}

U0 widgets_place(U0) {
    DisplayState* d = display_state();
    if (!d->ready || !desktop_state()->on) return;
    I32 y = TOPBAR_H + WIDGETS_MARGIN;
    place(s_clock, CLOCK_PADX, WIDGET_CLOCK_PADY, &y);
    place(s_harts, HARTS_PADX, WIDGET_HARTS_PADY, &y);
    probe(NULL);
}

U0 widgets_init(U0) {
    if (rtc_present()) {
        s_clock = desktop_new_panel(FALSE, THEME_CARD, WIDGET_ALPHA, TRUE);
        ksnprintf(s_clock_src, sizeof(s_clock_src), "$$CLOCK,%u$$", (U64)WIDGET_CLOCK_D);
        if (!s_clock || !dd_panel_set(s_clock, s_clock_src, StrLen(s_clock_src), CLOCK_PADX, WIDGET_CLOCK_PADY, probe, probe)) {
            kprintf("widgets: no room for the clock panel\n");
            s_clock = NULL;
        }
    }
    U32 len = (U32)ksnprintf(s_harts_src, sizeof(s_harts_src), "Harts\n");
    for (U32 h = 0, n = 0; h < SMP_MAX_HARTS && n < WIDGET_HARTS; h++) {
        if (!smp_is_hart_online(h)) continue;
        len += (U32)ksnprintf(s_harts_src + len, sizeof(s_harts_src) - len, "$$GAUGE,\"sys.hart.%u\",%u,\"H%u\"$$",
                              (U64)h, (U64)WIDGET_GAUGE_D, (U64)h);
        n++;
    }
    s_harts = desktop_new_panel(FALSE, THEME_CARD, WIDGET_ALPHA, TRUE);
    if (!s_harts || !dd_panel_set(s_harts, s_harts_src, len, HARTS_PADX, WIDGET_HARTS_PADY, probe, probe)) {
        kprintf("widgets: no room for the hart panel\n");
        s_harts = NULL;
    }
    widgets_place();
}
