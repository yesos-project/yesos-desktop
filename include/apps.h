#ifndef APPS_H
#define APPS_H

#include "types.h"
#include "desktop.h"

// Apps in windows: a HolyQ program from the disk runs in a PMP cell (an
// isolated hart) and its 320x240 canvas is shown in a window of its own
// (40 x 15 characters). Keys and presses in that window reach the app
// through input(); closing the window stops the app. See src/apps.c.

#define APPS_TIMEOUT_MS  (10 * 60 * 1000)   // the cell watchdog for an app

// Logic in apps: a document app with a MAIN.HQ next to its APP.DD runs it in a cell with no window
// of its own. BT,"label",n in the document sends the cell the event CELL_IN_ACTION | n (read with
// input()), and the cell's doc_set(name, value) sets the value VAL and BAR elements of that document
// show (src/dd_window.c). Closing the document window stops the cell; if the cell ends or faults
// first the window stays and its values freeze. A cell is tied to its document by cell and job
// generation, so a later app on the same cell can never write into an older document.
// Starts MAIN.HQ (path) in a free cell, no window: the cell index, or -1 with why.
I32     apps_cell_start(const char* path, const char* name, char* why, U32 why_max);
// Ties the running cell to the document window doc (it is now the document's logic).
U0      apps_bind_doc(I32 cell, Window* doc, const char* name);
U0      apps_cell_abandon(I32 cell);                    // the document did not open: stop the cell
// CELL_IN_ACTION | n for the job (cell, gen): APPS_ACTION_SENT, _NOT_RUNNING (it ended, or none), or _FULL (its queue of 16 is full).
#define APPS_ACTION_SENT 1
#define APPS_ACTION_NOT_RUNNING 0
#define APPS_ACTION_FULL (-1)
I32     apps_doc_action(I32 cell, U32 gen, U32 n);
U0      apps_doc_closed(U32 win, U32 cell, U32 gen);    // the document window closed
#define APPS_MAIN_MAX  (64 * 1024)                      // bytes of MAIN.HQ accepted

U0      apps_init(U0);                    // hooks into the core's cells, `app` command
Window* apps_run(const char* path, char* why, U32 why_max);   // NULL: why says why

#endif // APPS_H
