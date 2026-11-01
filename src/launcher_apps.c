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
};

const U32 launcher_default_count = sizeof(launcher_defaults) / sizeof(launcher_defaults[0]);
