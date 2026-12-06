#ifndef SVC_H
#define SVC_H

#include "types.h"

// Services: the only route from a document to the system. A service is a
// table of items; each names (like `audio.title`) a value, a list provider
// and an action, any of which may be NULL. Documents bind to items by name.
//
//   value(out, max): writes the value as text, always NUL-terminated.
//   list(row, out, max): writes the text of row `row` (0-based) and returns
//       non-zero, or returns 0 when there is no such row (out is then empty).
//       Rows past the end must return 0 so a caller can find the end.
//   act(arg): runs the action; arg is never NULL ("" for none).
//
// An item whose name ends with ':' (and has more than that) is a prefix item:
// svc_find and svc_act match any name that starts with it (after the exact
// names), and svc_act hands act() what follows the prefix, in place of the
// caller's arg. Only registered items are looked at, SVC_MAX_ITEMS at most.
// The action decides what the rest of the name may be.
//
// The tables must outlive the program (static const). Version 1 holds at most
// SVC_MAX_ITEMS items in all.

#define SVC_MAX_ITEMS   48
#define SVC_SHELL_SLOTS 16             // `doc set`: values named shell.<name>
#define SVC_SHELL_NAME  40             // longest <name>
#define SVC_SHELL_VALUE 63             // longest value

typedef struct {
    const char* name;
    U0  (*value)(char* out, U32 max);
    U32 (*list)(U32 row, char* out, U32 max);
    U0  (*act)(const char* arg);
} SvcItem;

// Adds the items of a table. FALSE (and a console line) if they would not fit
// in SVC_MAX_ITEMS or the table is NULL; nothing is added then.
Bool svc_register(const SvcItem* table, U32 count);
// The item called name, or NULL. `shell.<name>` values set by `doc set` are
// found here too.
const SvcItem* svc_find(const char* name);
// Runs action `name` with arg ("" if NULL). FALSE if there is no such item or
// it has no action; nothing is changed then.
Bool svc_act(const char* action, const char* arg);

// The audio and files services (svc_audio.c, svc_files.c): audio.title,
// audio.state, audio.pos, audio.list and the actions audio.play (arg: a row
// of files.music), audio.pause, audio.stop, audio.next, audio.prev; files.music.
// They only read: nothing here writes, deletes or links anything on disk.
U0 svc_audio_register(U0);
U0 svc_files_register(U0);
U0 svc_audio_poll(U0);                 // from the main loop: moves the queue on when a track ends

// files.music: the .WAV/.wav files in /MUSIC, sorted by name (case as stored,
// byte order), at most SVC_MUSIC_MAX; names of SVC_MUSIC_NAME characters or
// more are left out. The listing is cached and read again at most every
// 2 s (a list() call does no work in between).
#define SVC_MUSIC_MAX  64
#define SVC_MUSIC_NAME 64
U32  svc_files_music_scan(U0);         // reads /MUSIC now; returns the number of files
Bool svc_files_music_name(U32 row, char* out, U32 max);   // row of the cached listing

// The sys service (svc_sys.c), read-only and measured: sys.time (the RTC, UTC), sys.uptime, sys.ram.used
// and sys.ram.total (the kernel heap, KiB), sys.hart.N (hart 0: load 0..1000 over the last second; the
// worker and cell harts: busy or idle; the key hart: reserved; offline). The main loop brackets
// product_poll with svc_sys_loop_enter / svc_sys_loop_leave: that is what hart 0's load measures.
U0  svc_sys_register(U0);
U0  svc_sys_loop_enter(U0);
U0  svc_sys_loop_leave(U0);
I32 svc_sys_hart0_load(U0);            // permille over the last whole second, -1 before the first
U0  svc_sys_hart(U32 hart, char* out, U32 max);   // the text of sys.hart.N

// Sample sources: what SPECTRUM and SCOPE elements show, found by name like items. peek(out, frames, rate)
// copies at most `frames` stereo frames (interleaved I16) of what is being heard now into out, sets *rate
// (frames a second) and returns how many; 0: nothing is playing (or it is paused); -1: not now (the sound
// needs the time: the caller skips this frame and asks again later). It never waits and changes nothing that
// is heard. audio.peek (svc_audio.c) is the one there is: the HD Audio ring from the DMA position on.
typedef struct {
    const char* name;
    I32 (*peek)(I16* out, U32 frames, U32* rate);
} SvcSource;
#define SVC_MAX_SOURCES 4
Bool svc_source_register(const SvcSource* src);   // FALSE (and a console line) when full or NULL
const SvcSource* svc_source_find(const char* name);

U0 svc_init(U0);                       // registers the shell.* test items
// `doc set <name> <value>`: args is the text after "doc set".
U0 svc_doc_set(const char* args);

#endif // SVC_H
