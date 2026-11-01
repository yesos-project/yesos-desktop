// ============================================================================
// YesOS Desktop - the files service (see svc.h): files.music lists the .WAV
// and .wav files of /MUSIC, sorted by name. It only reads the volume's
// directory (already in memory); nothing here changes anything on disk.
//
// Documents poll list() every 100 ms, so the listing is cached: it is read
// again when a list() call for row 0 finds it older than MUSIC_TTL_MS (so a
// document that binds sees a listing at most 2 s old, and one walk over the
// rows never sees it change halfway), or when audio.play asks for a fresh one
// (svc_files_music_scan). The directory is looked at for its first SCAN_MAX
// entries: a console line says so, once, when it has that many.
// ============================================================================

#include "svc.h"
#include "vfs.h"
#include "timer.h"
#include "memory.h"
#include "kprintf.h"

#define MUSIC_DIR     "/MUSIC"
#define MUSIC_TTL_MS  2000
#define SCAN_MAX      128                // directory entries looked at

static char      s_name[SVC_MUSIC_MAX][SVC_MUSIC_NAME];
static U32       s_n;
static U64       s_stamp;
static Bool      s_have;
static Bool      s_cut_said;                 // the SCAN_MAX line was printed
static VFSEntry  s_scan[SCAN_MAX];

static Bool is_wav(const char* n) {
    size_t l = StrLen(n);
    return l > 4 && (StrCmp(n + l - 4, ".WAV") == 0 || StrCmp(n + l - 4, ".wav") == 0);
}

U32 svc_files_music_scan(U0) {
    U32 got = vfs_list_dir(MUSIC_DIR, s_scan, SCAN_MAX);
    if (got >= SCAN_MAX && !s_cut_said) kprintf("[FILES] %s: only the first %u entries are looked at\n", MUSIC_DIR, (U64)SCAN_MAX);
    s_cut_said = got >= SCAN_MAX;
    s_n = 0;
    for (U32 i = 0; i < got; i++) {
        const VFSEntry* e = &s_scan[i];
        if (e->type != VFS_TYPE_FILE || !is_wav(e->name) || StrLen(e->name) >= SVC_MUSIC_NAME) continue;
        U32 at = s_n;                                // insertion sort, byte order
        if (at == SVC_MUSIC_MAX) {                   // full: only a name before the last one gets in
            if (StrCmp(e->name, s_name[SVC_MUSIC_MAX - 1]) >= 0) continue;
            at = SVC_MUSIC_MAX - 1;
        } else {
            s_n++;
        }
        while (at > 0 && StrCmp(s_name[at - 1], e->name) > 0) {
            StrNCpy(s_name[at], s_name[at - 1], SVC_MUSIC_NAME);
            at--;
        }
        StrNCpy(s_name[at], e->name, SVC_MUSIC_NAME);
        s_name[at][SVC_MUSIC_NAME - 1] = '\0';
    }
    s_stamp = timer_get_uptime_ms();
    s_have = TRUE;
    return s_n;
}

Bool svc_files_music_name(U32 row, char* out, U32 max) {
    if (max) out[0] = '\0';
    if (!max || row >= s_n) return FALSE;
    StrNCpy(out, s_name[row], max);
    out[max - 1] = '\0';
    return TRUE;
}

static U32 music_list(U32 row, char* out, U32 max) {
    if (!s_have || (row == 0 && timer_get_uptime_ms() - s_stamp >= MUSIC_TTL_MS)) svc_files_music_scan();
    return svc_files_music_name(row, out, max) ? 1 : 0;
}

static const SvcItem s_files[] = {
    { "files.music", NULL, music_list, NULL },
};

U0 svc_files_register(U0) {
    svc_register(s_files, sizeof(s_files) / sizeof(s_files[0]));
}
