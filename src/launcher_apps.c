// ============================================================================
// YesOS Desktop - the apps launcher_seed writes to /APPS on the first boot
// (see launcher.h). To ship another default app add its files to the table:
// one line per file, the folder it goes in, the file name and its text.
// ============================================================================

#include "launcher.h"

const LauncherDefault launcher_defaults[] = {
    { "ABOUT", "APP.DD",
      "$$APP,\"About\",2$$"
      "$$SP,\"torus\",32,32$$ YesOS Desktop\n"
      "\n"
      "A small desktop for YesOS, the RISC-V operating system:\n"
      "windows, a file browser and DolDoc documents.\n"
      "\n"
      "Every application is a folder in /APPS with an APP.DD file.\n"
      "Put a new folder there and it is in the Start menu the next\n"
      "time you open it. No rebuild.\n" },
    // This app is a document and services, nothing else: the list is files.music,
    // the values and the bar are audio.*, the buttons run audio.* actions (a button
    // with no argument of its own passes the selected row; Enter runs the first one).
    { "PLAYER", "APP.DD",
      "$$APP,\"Player\",9$$"
      "$$SP,\"audio\",32,32$$ Player\n"
      "$$LIST,\"files.music\",8$$"
      "$$VAL,\"audio.title\",24$$ $$VAL,\"audio.state\",8$$\n"
      "$$BAR,\"audio.pos\",400$$\n"
      "$$BT,\"Play\",\"audio.play\"$$ $$BT,\"Pause\",\"audio.pause\"$$ $$BT,\"Stop\",\"audio.stop\"$$ "
      "$$BT,\"Prev\",\"audio.prev\"$$ $$BT,\"Next\",\"audio.next\"$$\n"
      "Up and Down choose a track, Enter plays it.\n" },
};

const U32 launcher_default_count = sizeof(launcher_defaults) / sizeof(launcher_defaults[0]);
