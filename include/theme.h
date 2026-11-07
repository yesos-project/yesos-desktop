#ifndef THEME_H
#define THEME_H

// The one palette (Obsidian): every colour of the desktop, the windows, the
// file browser, the documents and the console is one of these, and all of it
// is dark. Text that sits on THEME_CARD, the contents of a window, must reach
// a contrast of 4.5 (tools/test_doldoc_host.py checks it from this file).
// A cell's canvas is the program's own and is not themed.

#define THEME_DEEP     0x080D1A        // the desktop, the console, the darkest ground
#define THEME_CARD     0x0F172A        // the contents of a window
#define THEME_RAISED   0x1E293B        // buttons, the selected row, the top of the focused title
#define THEME_BORDER   0x334155        // frames and the light edge of a bevel
#define THEME_TEXT     0xE2E8F0        // text
#define THEME_MUTED    0x64748B        // secondary text (an unfocused window's title), never text that needs reading
#define THEME_ACCENT   0x38BDF8        // links, the selection, the Start button, the focused task button
#define THEME_RUBY     0xEF4444        // errors, close
#define THEME_AMBER    0xF59E0B        // warnings, maximise
#define THEME_EMERALD  0x10B981        // good, minimise

#endif // THEME_H
