#ifndef LAUNCHER_H
#define LAUNCHER_H

#include "types.h"
#include "doldoc.h"

// Applications: an app is a folder /APPS/NAME/ with a required APP.DD whose
// first line is $$APP,"Title"[,sprite]$$ (the grammar of dd_app_line, the same one
// dd_parse uses; sprite: 1 cross, 2 torus, 7 terminal,
// 8 files, 9 audio; any other number, or none, draws the default, cross) and
// any other files it opens with open:NAME (looked up in its own folder only).
// Putting a folder there is all it takes: no rebuild. The folders are scanned
// at boot and every time the menu opens. NAME is 1..31 characters of
// A-Z a-z 0-9 _ - . and does not start with '.'; a folder that is not an app
// (a plain file other than *.HQ, which is skipped silently, an unsafe
// name, no APP.DD, no valid APP line, an APP.DD over DD_MAX_SOURCE) is skipped with one console line. The title is at most
// 31 characters (a longer one is not valid, as for dd_parse) and every character that could be markup ('$', '"') or is not
// printable ASCII shows as '?': the file is untrusted and its text goes into
// a generated document.
//
// The Start button (desktop_on_start) opens the menu, a DolDoc document made
// from the scan: Console and Files first, then the apps by folder name, at most
// LAUNCHER_MAX (the console says how many were left out). Its entries are
// the actions sys.console, sys.files and app:NAME of the service table. Start
// again, Escape or choosing an entry closes it; it sits just above the Start
// button and scrolls if it is taller than the space above the task bar.
// Console: apps | apps run <name> | apps menu.

#define LAUNCHER_MAX         32
#define LAUNCHER_NAME_MAX    32            // a folder name, with its NUL
#define LAUNCHER_APPS_DIR    "/APPS"

U0   launcher_init(U0);                     // the services, the Start button, the `apps` command
U32  launcher_scan(U0);                     // reads /APPS again; returns the apps found (at most LAUNCHER_MAX)
// Opens APP.DD of app `name` in a window. FALSE, with the reason in why (also
// printed on the console), if the name is not valid, the app is not one, there
// is no room for a window or it cannot be read.
Bool launcher_run(const char* name, char* why, U32 why_max);
U0   launcher_menu(U0);                     // scans and opens the menu (the old one is closed)
// Writes the default apps if the RedSea volume has no APPS folder (the RAM file
// system's volatile APPS/HELLO.HQ does not count); never touches an existing
// folder or file. The only writer in the launcher: boot calls it, nothing a
// document can do does.
U0   launcher_seed(U0);

// The default apps (src/launcher_apps.c): one file of the table is one file written.
typedef struct {
    const char* folder;                     // under /APPS
    const char* file;
    const char* text;
} LauncherDefault;
extern const LauncherDefault launcher_defaults[];
extern const U32             launcher_default_count;

#endif // LAUNCHER_H
