// ============================================================================
// YesOS Desktop - the audio service (see svc.h): a play queue, independent of
// any window, over the background sound of audio_shell.c.
//
//   audio.title  file name of the current track, "" when stopped
//   audio.state  stopped | playing | paused
//   audio.pos    0..1000 through the current track, 0 when stopped
//   audio.list   the queue
//   audio.time   "m:ss / m:ss": heard so far (audio_clock) and the track's length; "0:00 / 0:00" when stopped
//   audio.format the track's format (audio_format), "" when stopped
//   audio.ring   the HD Audio ring: "<queued> / <size> frames, <ms> ms" while a track plays, else "idle"
//   audio.underruns  hda_state()->underruns since boot, a number
//   audio.peek   a sample source (svc.h), not an item: the ring from the DMA position, only while a queue
//                track plays and is not paused
//   audio.play   arg: a row of files.music. The whole listing is copied into
//                the queue (64 names, no pointers into the file cache) and
//                play starts at that row; if that row is the paused current
//                track, it resumes instead of restarting. No arg: resume if paused, play the
//                queue's current row if stopped, else row 0 of files.music.
//   audio.pause  toggles pause (only while a track plays)
//   audio.stop   stops; the queue and its current row stay
//   audio.next   next track; on the last one it stops
//   audio.prev   previous track; on the first one it restarts it
//
// A file that cannot be started is reported on the console and skipped, in the
// direction of travel; after one pass with none starting, playback stops.
// The end of a track is noticed in the `done` callback (called by hda_service
// or hda_cancel) which only sets a flag: the next track is read from disk in
// svc_audio_poll, called from the main loop. Nothing here writes to disk.
// ============================================================================

#include "svc.h"
#include "hda.h"
#include "kprintf.h"
#include "memory.h"

#define MUSIC_PREFIX "/MUSIC/"

static char  s_q[SVC_MUSIC_MAX][SVC_MUSIC_NAME];
static U32   s_qn;                      // names in the queue
static U32   s_cur;                     // current row (meaningful when s_qn > 0)
static Bool  s_playing;                 // a queue track is playing (or paused)
static U32   s_gen;                     // changes whenever we start or stop a sound: older `done`s are ignored
static Bool  s_advance;                 // the current track ended: poll starts the next

static U0 on_done(const char* path, U64 frames, Bool stopped, U0* ctx) {
    (U0)path; (U0)frames;
    if ((U32)(U64)ctx != s_gen) return; // a sound we replaced or stopped ourselves
    if (stopped) s_playing = FALSE;     // stopped from the console (`audio stop`)
    else s_advance = TRUE;
}

// Starts the first track from `row` on, going by `dir` (+1 or -1), that opens.
static Bool start_from(I32 row, I32 dir) {
    s_advance = FALSE;                  // an end not yet handled belongs to the sound this replaces
    if (!hda_state()->ready) {
        kprintf("[AUDIO] queue: no HD Audio output\n");
        s_playing = FALSE;
        return FALSE;
    }
    for (; row >= 0 && row < (I32)s_qn; row += dir) {
        char path[sizeof(MUSIC_PREFIX) + SVC_MUSIC_NAME];
        ksnprintf(path, sizeof(path), MUSIC_PREFIX "%s", s_q[row]);
        s_gen++;
        const char* why = audio_start_file(path, on_done, (U0*)(U64)s_gen);
        if (!why) {
            s_cur = (U32)row;
            s_playing = TRUE;
            return TRUE;
        }
        kprintf("[AUDIO] queue: %s: %s, skipped\n", s_q[row], why);
    }
    s_gen++;
    s_playing = FALSE;
    return FALSE;
}

static U0 do_stop(U0) {
    s_gen++;                            // the cancelled sound's `done` is ours: ignore it
    s_advance = FALSE;
    s_playing = FALSE;
    hda_cancel();
}

// Copies the current files.music listing into the queue; the row to start at.
static Bool load_queue(U32 row) {
    U32 n = svc_files_music_scan();
    if (!n) { kprintf("[AUDIO] no music: /MUSIC has no .WAV files\n"); return FALSE; }
    if (row >= n) { kprintf("[AUDIO] row %u is out of range (%u file(s) in /MUSIC)\n", (U64)row, (U64)n); return FALSE; }
    for (U32 i = 0; i < n; i++) svc_files_music_name(i, s_q[i], SVC_MUSIC_NAME);
    s_qn = n;
    return TRUE;
}

static U0 act_play(const char* arg) {
    if (!arg[0]) {
        if (s_playing) {
            if (audio_paused()) audio_pause(FALSE);
        } else if (s_qn) {
            start_from((I32)s_cur, 1);
        } else if (load_queue(0)) {
            start_from(0, 1);
        }
        return;
    }
    U32 row = 0;
    for (const char* p = arg; *p; p++) {
        if (*p < '0' || *p > '9' || row > 100000) { kprintf("[AUDIO] play: \"%s\" is not a row number\n", arg); return; }
        row = row * 10 + (U32)(*p - '0');
    }
    if (s_playing && audio_paused()) {  // the same file, by name: the listing may have moved since the queue
        char name[SVC_MUSIC_NAME];
        svc_files_music_scan();
        if (svc_files_music_name(row, name, sizeof(name)) && StrCmp(name, s_q[s_cur]) == 0) {
            audio_pause(FALSE);
            return;
        }
    }
    if (load_queue(row)) {
        s_cur = row;
        start_from((I32)row, 1);
    }
}

static U0 act_pause(const char* arg) {
    (U0)arg;
    if (s_playing) audio_pause(!audio_paused());
}

static U0 act_stop(const char* arg) {
    (U0)arg;
    do_stop();
}

static U0 act_next(const char* arg) {
    (U0)arg;
    if (!s_playing) return;
    if (s_cur + 1 >= s_qn) do_stop();
    else start_from((I32)s_cur + 1, 1);
}

static U0 act_prev(const char* arg) {
    (U0)arg;
    if (!s_playing) return;
    if (s_cur == 0) start_from(0, 1);
    else start_from((I32)s_cur - 1, -1);
}

U0 svc_audio_poll(U0) {
    if (!s_advance) return;
    s_advance = FALSE;
    start_from((I32)s_cur + 1, 1);      // past the last row: stops
}

static U0 out_text(char* out, U32 max, const char* s) {
    StrNCpy(out, s, max);
    out[max - 1] = '\0';
}

static U0 val_title(char* out, U32 max) {
    out_text(out, max, s_playing && s_cur < s_qn ? s_q[s_cur] : "");
}

static U0 val_state(char* out, U32 max) {
    out_text(out, max, !s_playing ? "stopped" : audio_paused() ? "paused" : "playing");
}

static U0 val_pos(char* out, U32 max) {
    U32 p = 0;
    if (!s_playing || !audio_position(&p)) p = 0;
    ksnprintf(out, max, "%u", (U64)p);
}

static U0 val_time(char* out, U32 max) {
    U32 h = 0, t = 0;
    if (!s_playing || !audio_clock(&h, &t)) h = t = 0;
    h /= 1000; t /= 1000;
    ksnprintf(out, max, "%u:%02u / %u:%02u", (U64)(h / 60), (U64)(h % 60), (U64)(t / 60), (U64)(t % 60));
}

static U0 val_format(char* out, U32 max) {
    if (!s_playing || !audio_format(out, max)) out[0] = '\0';
}

static U0 val_ring(char* out, U32 max) {
    HdaState* a = hda_state();
    if (!s_playing || !a->running || !a->rate) { out_text(out, max, "idle"); return; }
    U32 q = hda_queued_frames();
    ksnprintf(out, max, "%u / %u frames, %u ms", (U64)q, (U64)HDA_RING_FRAMES, (U64)q * 1000 / a->rate);
}

static U0 val_underruns(char* out, U32 max) {
    ksnprintf(out, max, "%u", hda_state()->underruns);
}

static I32 peek_audio(I16* out, U32 frames, U32* rate) {
    if (!s_playing || audio_paused()) return 0;
    if (rate) *rate = hda_state()->rate;
    return hda_peek(out, frames);
}

static const SvcSource s_peek = { "audio.peek", peek_audio };

static U32 list_queue(U32 row, char* out, U32 max) {
    if (max) out[0] = '\0';
    if (row >= s_qn || !max) return 0;
    out_text(out, max, s_q[row]);
    return 1;
}

static const SvcItem s_audio[] = {
    { "audio.title", val_title, NULL, NULL },
    { "audio.state", val_state, NULL, NULL },
    { "audio.pos",   val_pos,   NULL, NULL },
    { "audio.list",  NULL, list_queue, NULL },
    { "audio.time",  val_time,  NULL, NULL },
    { "audio.format", val_format, NULL, NULL },
    { "audio.ring",  val_ring,  NULL, NULL },
    { "audio.underruns", val_underruns, NULL, NULL },
    { "audio.play",  NULL, NULL, act_play },
    { "audio.pause", NULL, NULL, act_pause },
    { "audio.stop",  NULL, NULL, act_stop },
    { "audio.next",  NULL, NULL, act_next },
    { "audio.prev",  NULL, NULL, act_prev },
};

U0 svc_audio_register(U0) {
    svc_register(s_audio, sizeof(s_audio) / sizeof(s_audio[0]));
    svc_source_register(&s_peek);
}
