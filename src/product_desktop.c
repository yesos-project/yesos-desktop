// ============================================================================
// YesOS Desktop - product glue: the YesOS core, its serial console and, one
// feature at a time, the desktop (today: audio output, a framebuffer with
// the console on it, keyboard and pointer). No network services
// and no optional modules.
// ============================================================================

#include "product.h"
#include "kprintf.h"
#include "hda.h"
#include "display.h"
#include "terminal.h"
#include "input.h"
#include "desktop.h"
#include "files.h"
#include "apps.h"
#include "doldoc.h"
#include "svc.h"
#include "launcher.h"
#include "shellbar.h"
#include "rtc.h"
#include "widgets.h"

const char* const PRODUCT_NAME = "YesOS Desktop";

U0 product_early_init(U0) {
}

static U0 on_mode(U0) {
    topbar_place();
    dock_rebuild();
    widgets_place();
}

U0 product_init(U0) {
    rtc_init();
    hda_init();
    audio_shell_register();
    display_init();
    display_shell_register();
    terminal_init();
    terminal_shell_register();
    desktop_set_margins(TOPBAR_H, DOCK_STRIP);   // the top bar's strip and the dock's
    desktop_init();
    if (desktop_window(0)) desktop_set_tag(desktop_window(0), ":console");   // the dock's Console icon
    desktop_shell_register();
    files_shell_register();
    svc_init();
    svc_audio_register();
    svc_files_register();
    svc_sys_register();
    dd_shell_register();
    apps_init();
    launcher_init();
    launcher_seed();                    // /APPS on the first boot (the disk is mounted by now)
    launcher_scan();                    // and the first report of what is there
    topbar_init();                      // the shell: top bar and dock, panels over the windows
    dock_init();
    widgets_init();                     // the right-hand column below the windows: clock, harts
    desktop_on_windows = dock_rebuild;
    desktop_on_mode = on_mode;
    launcher_on_scan = dock_rebuild;
    input_init();
    input_shell_register();
}

U0 product_boot_summary(U0) {
    kprintf(" [ OK ] DESKTOP          : core + serial console (no network services)\n");
    HdaState* a = hda_state();
    if (a->ready) kprintf(" [ OK ] AUDIO            : HD Audio, 48 kHz 16-bit stereo (codec %u)\n", a->cad);
    else kprintf(" [ -- ] AUDIO            : %s\n", a->present ? "HD Audio controller not usable" : "no HD Audio controller");
    DisplayState* d = display_state();
    if (d->ready) kprintf(" [ OK ] DISPLAY          : bochs-display, %ux%u, 32 bpp\n", d->width, d->height);
    else kprintf(" [ -- ] DISPLAY          : %s\n", d->present ? "bochs-display not usable" : "no display");
    if (terminal_state()->on) kprintf(" [ OK ] TERMINAL         : console on the screen, %ux%u characters\n",
                                      (U64)terminal_state()->cols, (U64)terminal_state()->rows);
    if (desktop_state()->on) kprintf(" [ OK ] WINDOWS          : desktop, the console in a window at %d,%d\n",
                                     (I64)desktop_window(0)->x, (I64)desktop_window(0)->y);
    InputState* in = input_state();
    if (in->devices) kprintf(" [ OK ] INPUT            : virtio-input, %u keyboard(s), %u pointer(s), layout %s\n",
                             (U64)in->keyboards, (U64)in->pointers, in->layout == LAYOUT_ES ? "es" : "us");
    else kprintf(" [ -- ] INPUT            : no virtio-input devices (keyboard: the serial console)\n");
}

U0 product_poll(U0) {
    svc_sys_loop_enter();               // hart 0's load: the time from here to the end is work
    hda_service();                      // keep a background sound's ring filled
    svc_audio_poll();                   // the play queue: next track when one has ended
    input_poll();
    dd_poll();                          // live document elements, 10 Hz
    svc_sys_loop_leave();
}
