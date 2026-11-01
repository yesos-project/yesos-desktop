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
// The tables must outlive the program (static const). Version 1 holds at most
// SVC_MAX_ITEMS items in all.

#define SVC_MAX_ITEMS   32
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

U0 svc_init(U0);                       // registers the shell.* test items
// `doc set <name> <value>`: args is the text after "doc set".
U0 svc_doc_set(const char* args);

#endif // SVC_H
