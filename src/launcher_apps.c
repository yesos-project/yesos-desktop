// ============================================================================
// YesOS Desktop - the apps launcher_seed writes to /APPS on the first boot
// (see launcher.h). To ship another default app add its files to the table:
// one line per file, the folder it goes in, the file name and its text.
// ============================================================================

#include "launcher.h"

const LauncherDefault launcher_defaults[] = {
    { "ABOUT", "APP.DD",
      "$$APP,\"About\",14$$"
      "$$SP,\"torus\",32,32$$ YesOS Desktop\n"
      "\n"
      "A small desktop for YesOS, the RISC-V operating system:\n"
      "windows, a file browser and DolDoc documents.\n"
      "\n"
      "Every application is a folder in /APPS with an APP.DD file.\n"
      "Put a new folder there and it is in the Start menu the next\n"
      "time you open it. No rebuild.\n" },
    // This app is a document and services, nothing else: the list is files.music, the values and the bar
    // are audio.*, the buttons run audio.* actions (a button with no argument of its own passes the selected
    // row; Enter runs the first one, PLAY), the spectrum and the scopes show audio.peek, the sound being heard.
    // Every figure on it is measured: format, ring fill, underruns, time.
    { "PLAYER", "APP.DD",
      "$$APP,\"Player\",9$$"
      "$$CYAN$$Track  $$WHITE$$$$VAL,\"audio.title\",40$$ $$EMERALD$$$$VAL,\"audio.state\",8$$\n"
      "$$CYAN$$$$BAR,\"audio.pos\",440$$$$GOLD$$$$VAL,\"audio.time\",15$$\n"
      "$$WHITE$$$$BT,\"PLAY\",\"audio.play\"$$$$BT,\"PAUSE\",\"audio.pause\"$$$$BT,\"STOP\",\"audio.stop\"$$"
      "$$BT,\"|<<\",\"audio.prev\"$$$$BT,\">>|\",\"audio.next\"$$\n"
      "$$SPECTRUM,\"audio.peek\",24,96$$"
      "$$SCOPE,\"audio.peek\",488,72$$$$SCOPE,\"audio.peek\",80,72,\"xy\"$$\n"
      "$$CYAN$$Format    $$WHITE$$$$VAL,\"audio.format\",50$$\n"
      "$$CYAN$$Ring      $$WHITE$$$$VAL,\"audio.ring\",30$$ $$CYAN$$Underruns $$WHITE$$$$VAL,\"audio.underruns\",10$$\n"
      "$$TR,\"TRACKS  (Up and Down choose, Enter plays)\"$$"
      "$$LIST,\"files.music\",5$$" },
    // Logic in an app: APP.DD is the document, MAIN.HQ runs in a cell of its own. Add sends the cell
    // the event 0x40000001 (CELL_IN_ACTION | 1), Reset 0x40000002; the cell answers with
    // doc_set("count", text), which the VAL shows. The cell makes the text itself: there is no
    // formatting call in a cell, so it packs the digits into the 8 bytes of a string it owns.
    { "COUNTER", "APP.DD",
      "$$APP,\"Counter\",1$$"
      "Counter: $$VAL,\"count\",8$$\n"
      "$$BT,\"Add\",1$$ $$BT,\"Reset\",2$$\n"
      "The buttons send events to the program in MAIN.HQ, which runs in an isolated cell.\n" },
    { "COUNTER", "MAIN.HQ",
      "U0 Show(I64 n) {\n"
      "    I64 s = \"                \";\n"
      "    I64 len = 1;\n"
      "    I64 t = n;\n"
      "    while (t >= 10) { t = t / 10; len = len + 1; }\n"
      "    I64 packed = 0;\n"
      "    I64 i = len - 1;\n"
      "    I64 m = n;\n"
      "    while (i >= 0) {\n"
      "        packed = packed | ((48 + m % 10) << (8 * i));\n"
      "        m = m / 10;\n"
      "        i = i - 1;\n"
      "    }\n"
      "    s[0] = packed;\n"
      "    s[1] = 0;\n"
      "    doc_set(\"count\", s);\n"
      "}\n"
      "U0 Main() {\n"
      "    I64 n = 0;\n"
      "    Show(0);\n"
      "    while (1) {\n"
      "        I64 e = input();\n"
      "        if (e == 0x40000001 && n < 9999999) { n = n + 1; Show(n); }\n"
      "        if (e == 0x40000002) { n = 0; Show(0); }\n"
      "        SleepMS(20);\n"
      "    }\n"
      "}\n"
      "Main();\n" },
};

const U32 launcher_default_count = sizeof(launcher_defaults) / sizeof(launcher_defaults[0]);
