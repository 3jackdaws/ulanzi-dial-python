# The Linux version (see linux/README.md). The Makefile includes this on Linux instead of the macOS targets.
PYTHON ?= python3
SHARE = $(HOME)/.local/share/ulanzi-dial
UNITS = $(HOME)/.config/systemd/user
MAC_ONLY = tui claude app dist info lib check test-hw test-app voice voice-setup

.PHONY: run listen test setup install uninstall $(MAC_ONLY)

# Send keys from the dial (Ctrl+C to stop)
run:
	@$(PYTHON) linux/ulanzi_dial.py

# Print the dial's events without sending keys
listen:
	@$(PYTHON) linux/ulanzi_dial.py --listen

# Unit tests; no dial needed (key sending is tested if /dev/uinput is writable)
test:
	@cd linux && $(PYTHON) -m unittest discover -s tests -t . -v

# One-time, asks for sudo: load uinput at boot, and the udev rule that lets you use it without root
setup:
	@echo uinput | sudo tee /etc/modules-load.d/uinput.conf >/dev/null && sudo modprobe uinput
	@sudo cp linux/70-ulanzi-dial.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger
	@echo "set up /dev/uinput access (log out and back in if 'make listen' can't open it)"

# Copy to ~/.local/share/ulanzi-dial and run at login (systemd user service)
install:
	@$(PYTHON) -c "import bleak" 2>/dev/null || { echo "needs bleak: sudo apt install python3-bleak, or pip install bleak"; exit 1; }
	@mkdir -p "$(SHARE)" "$(UNITS)" && cp linux/*.py "$(SHARE)/" && cp linux/ulanzi-dial.service "$(UNITS)/"
	@echo "installed $(SHARE)"
	@if systemctl --user daemon-reload 2>/dev/null; then systemctl --user enable --now ulanzi-dial \
		&& echo "running now and at login; its log: journalctl --user -u ulanzi-dial -f"; \
	else echo "no systemd user session: run $(SHARE)/ulanzi_dial.py yourself"; fi

uninstall:
	@systemctl --user disable --now ulanzi-dial 2>/dev/null || true
	@rm -rf "$(SHARE)" "$(UNITS)/ulanzi-dial.service" && echo "uninstalled (your bindings in ~/.config/ulanzi-dial are kept)"

$(MAC_ONLY):
	@echo "make $@ is macOS only. On Linux: make setup, make install, make listen, make run, make test"; exit 1
