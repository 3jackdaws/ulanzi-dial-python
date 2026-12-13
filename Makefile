# Homebrew python: Apple's /usr/bin/python3 has library validation and won't load the vendor dylib
PYTHON ?= /opt/homebrew/bin/python3
# Ulanzi Studio installer to extract the dylib from (download from ulanzi.com)
PKG ?= $(firstword $(wildcard Mac_Apple_Ulanzi_Studio_*.pkg))
APP_LIB = /Applications/Ulanzi Studio.app/Contents/Frameworks/Ulanzi_Studio.dylib

.PHONY: tui claude info listen check lib

tui: check
	@$(PYTHON) dial_tui.py

claude: check
	@$(PYTHON) claude_dial.py

info: check
	@$(PYTHON) ulanzi.py info

listen: check
	@$(PYTHON) ulanzi.py listen

# Pull Ulanzi_Studio.dylib out of the official installer without installing it
lib:
	@test -n "$(PKG)" -a -f "$(PKG)" || { echo "put the Ulanzi Studio Mac .pkg here, or run: make lib PKG=/path/to/installer.pkg"; exit 1; }
	@tmp=$$(mktemp -d) && pkgutil --expand-full "$(PKG)" "$$tmp/x" && mkdir -p lib \
		&& cp "$$tmp/x/Ulanzi_Studio.pkg/Payload/Ulanzi Studio.app/Contents/Frameworks/Ulanzi_Studio.dylib" lib/; \
		rc=$$?; rm -rf "$$tmp"; test $$rc -eq 0 && echo "extracted lib/Ulanzi_Studio.dylib"; exit $$rc

# Ulanzi Studio holds the dial connection; warn if it's running
check:
	@test -f lib/Ulanzi_Studio.dylib -o -f "$(APP_LIB)" -o -n "$$ULANZI_LIB" || { echo "no Ulanzi_Studio.dylib: run 'make lib' or install Ulanzi Studio"; exit 1; }
	@! pgrep -xq UlanziDeck || echo "warning: Ulanzi Studio is running, quit it first"
