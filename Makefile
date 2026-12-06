# =============================================================================
# YesOS Desktop - the YesOS core, its serial console and, one feature at a
# time, the desktop (today: HD Audio output, WAV files from the RedSea disk,
# a framebuffer with the console on it, virtio keyboard and tablet). The
# core is the `core` submodule.
#   make            build yesos.elf
#   make run        boot it in QEMU on its own yesos_disk.img, with sound
#                   (AUDIO=pa by default; AUDIO=pipewire, alsa or none);
#                   the console is this terminal, the screen is not shown
#   make run-gui    the same with the screen in a window (UI=gtk by default,
#                   or sdl): the console is on the screen too, and typed into
#                   from the window (virtio keyboard and tablet) or this terminal
#   make test       run tools/test_desktop.py, test_audio.py, test_display.py,
#                   test_input.py, test_window.py, test_files.py, test_fileops.py,
#                   test_apps.py, test_resize.py, test_dock.py, test_surface_host.py, test_frame_host.py,
#                   test_doldoc_host.py, test_studio_host.py,
#                   test_doldoc.py, test_services.py, test_player_audio.py, test_launcher.py, test_player.py,
#                   test_app_logic.py, test_widgets.py
# Exit QEMU: Ctrl-A X
# =============================================================================
PRODUCT = desktop
CORE_MODULES = gfx lineedit math
PRODUCT_C_SRCS = $(wildcard src/*.c)
DISK_MB = 64

include core/core.mk

AUDIO ?= pa
QEMU_AUDIO = -audiodev $(AUDIO),id=snd0 -device intel-hda,id=hda0 -device hda-output,bus=hda0.0,audiodev=snd0

QEMU_SCREEN = -device bochs-display -device virtio-keyboard-pci -device virtio-tablet-pci
UI ?= gtk

run: $(ELF) yesos_disk.img
	qemu-system-riscv64 $(QEMU_CPU) $(QEMU_DISK) $(QEMU_AUDIO) $(QEMU_SCREEN) -kernel $(ELF) -nographic

run-gui: $(ELF) yesos_disk.img
	qemu-system-riscv64 $(QEMU_CPU) $(QEMU_DISK) $(QEMU_AUDIO) $(QEMU_SCREEN) -kernel $(ELF) \
		-display $(UI) -serial mon:stdio

TESTS = test_desktop test_audio test_display test_input test_window test_surface_host test_frame_host test_files test_fileops test_apps test_resize test_dock test_doldoc_host test_studio_host test_doldoc test_services test_player_audio test_launcher test_player test_app_logic test_widgets
test: $(ELF)
	@fail=0; for t in $(TESTS); do echo "== $$t"; python3 tools/$$t.py || fail=1; done; exit $$fail

.PHONY: run run-gui test
