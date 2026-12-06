// ============================================================================
// YesOS Desktop - the sys service (see svc.h): read-only figures of the
// machine, every one measured when it is read.
//
//   sys.time       the Goldfish RTC, "YYYY-MM-DD HH:MM:SS UTC"; "no RTC" without one
//   sys.uptime     CLINT mtime since boot, "H:MM:SS"
//   sys.ram.used   the kernel heap in use, in KiB ("N KiB"): the memory every allocation comes from
//   sys.ram.total  the kernel heap's size, in KiB (heap_end - heap_start)
//   sys.hart.N     hart N (0..SMP_MAX_HARTS - 1):
//                    hart 0: its load over the last whole second, 0..1000 (see below)
//                    the worker hart and the cell harts: "busy" while running a job, else "idle"
//                    the key hart: "reserved" (nothing about what it does leaves it)
//                    a hart that is not online: "offline"
//
// Hart 0's load: the main loop calls svc_sys_loop_enter and svc_sys_loop_leave around product_poll
// (the desktop's part of every pass: audio, input, the document polls, composing). Work is the time
// inside product_poll, plus whatever a gap between two passes lasts beyond one timer tick: the loop
// ends each pass in wfi and the 1 ms CLINT tick wakes it, so a longer gap is hart 0 working elsewhere
// (a console command, a cell's RPC). Over each whole second of mtime, load = work * 1000 / elapsed.
// Until the first second has passed it is not known and sys.hart.0 says "measuring".
// ============================================================================

#include "svc.h"
#include "rtc.h"
#include "memory.h"
#include "timer.h"
#include "clint.h"
#include "smp.h"
#include "cell.h"
#include "keyhart.h"
#include "kprintf.h"

#define KIB 1024

static U64 s_in, s_out, s_win, s_busy;
static I32 s_load = -1;                 // permille over the last whole second; -1: not yet measured

U0 svc_sys_loop_enter(U0) {
    U64 now = *CLINT_MTIME;
    if (s_out && now - s_out > CLINT_TICKS_PER_MS) s_busy += now - s_out - CLINT_TICKS_PER_MS;
    if (!s_win) s_win = now;
    if (now - s_win >= CLINT_TIMEBASE_HZ) {
        U64 el = now - s_win, b = s_busy > el ? el : s_busy;
        s_load = (I32)(b * 1000 / el);
        s_busy = 0;
        s_win = now;
    }
    s_in = now;
}

U0 svc_sys_loop_leave(U0) {
    U64 now = *CLINT_MTIME;
    s_busy += now - s_in;
    s_out = now;
}

I32 svc_sys_hart0_load(U0) { return s_load; }

static U0 val_time(char* out, U32 max) {
    if (!rtc_format(out, max)) { StrNCpy(out, "no RTC", max); out[max - 1] = '\0'; }
}

static U0 val_uptime(char* out, U32 max) {
    U64 s = timer_get_uptime_ms() / 1000;
    ksnprintf(out, max, "%u:%02u:%02u", s / 3600, s / 60 % 60, s % 60);
}

static U0 val_used(char* out, U32 max) {
    MemStats m = mem_get_stats();
    ksnprintf(out, max, "%u KiB", m.heap_used / KIB);
}

static U0 val_total(char* out, U32 max) {
    MemStats m = mem_get_stats();
    ksnprintf(out, max, "%u KiB", (m.heap_end - m.heap_start) / KIB);
}

U0 svc_sys_hart(U32 h, char* out, U32 max) {
    const char* st;
    if (h >= SMP_MAX_HARTS || !smp_is_hart_online(h)) st = "offline";
    else if (h == 0) {
        if (s_load < 0) st = "measuring";
        else { ksnprintf(out, max, "%u", (U64)s_load); return; }
    } else if (h == KEYHART_ID) st = "reserved";
    else if (cell_is_cell_hart(h)) st = cell_app_running(h - CELL_FIRST_HART) ? "busy" : "idle";
    else st = smp_is_task_running(h) ? "busy" : "idle";
    StrNCpy(out, st, max);
    out[max - 1] = '\0';
}

#define HART_FN(n) static U0 val_hart##n(char* out, U32 max) { svc_sys_hart(n, out, max); }
HART_FN(0) HART_FN(1) HART_FN(2) HART_FN(3) HART_FN(4) HART_FN(5) HART_FN(6) HART_FN(7)

static const SvcItem s_items[] = {
    { "sys.time",      val_time,   NULL, NULL },
    { "sys.uptime",    val_uptime, NULL, NULL },
    { "sys.ram.used",  val_used,   NULL, NULL },
    { "sys.ram.total", val_total,  NULL, NULL },
    { "sys.hart.0", val_hart0, NULL, NULL }, { "sys.hart.1", val_hart1, NULL, NULL },
    { "sys.hart.2", val_hart2, NULL, NULL }, { "sys.hart.3", val_hart3, NULL, NULL },
    { "sys.hart.4", val_hart4, NULL, NULL }, { "sys.hart.5", val_hart5, NULL, NULL },
    { "sys.hart.6", val_hart6, NULL, NULL }, { "sys.hart.7", val_hart7, NULL, NULL },
};

U0 svc_sys_register(U0) {
    svc_register(s_items, sizeof(s_items) / sizeof(s_items[0]));
}
