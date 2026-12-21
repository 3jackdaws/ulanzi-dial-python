# Homebrew python: Apple's /usr/bin/python3 has library validation and won't load the vendor dylib
PYTHON ?= /opt/homebrew/bin/python3
# Ulanzi Studio installer to extract the dylib from; downloaded from PKG_URL if not present.
# The dylib inside is universal (arm64 + x86_64), so the Apple build works for Intel too.
PKG ?= $(firstword $(wildcard Mac_*_Ulanzi_Studio_*.pkg))
PKG_URL ?= https://www.ulanzistudio.com/deck/download/mac
APP_LIB = /Applications/Ulanzi Studio.app/Contents/Frameworks/Ulanzi_Studio.dylib
PKG_LIB = Ulanzi_Studio.pkg/Payload/Ulanzi Studio.app/Contents/Frameworks/Ulanzi_Studio.dylib

.PHONY: tui claude app info listen check lib test test-hw test-app voice voice-setup

tui: check
	@$(PYTHON) scripts/dial_tui.py

claude: check
	@$(PYTHON) scripts/claude_dial.py

# Settings app (Electron): layers + keybindings, runs scripts/dial_daemon.py
app: check app/node_modules
	@cd app && PYTHON=$(PYTHON) npm start --silent

app/node_modules: app/package.json
	@cd app && npm install --silent && touch node_modules

# Voice input's own Python environment (needs uv); the speech model (~5 GB) downloads on first use
voice-setup:
	@cd voice && uv venv -q --python 3.12 && uv pip install -r requirements.txt

# Voice input without the app: types into the frontmost terminal (give the terminal Microphone + Accessibility)
voice:
	@voice/.venv/bin/python voice/voice.py

info: check
	@$(PYTHON) scripts/ulanzi.py info

listen: check
	@$(PYTHON) scripts/ulanzi.py listen

# Unit tests; no dial needed (hardware tests are skipped)
test:
	@$(PYTHON) -m unittest discover -s tests -t . -v

# Also run the tests against a connected dial (restores any setting it changes)
test-hw: check
	@ULANZI_HW=1 $(PYTHON) -m unittest discover -s tests -t . -v

# Settings app tests, no dial needed: logic unit tests (node --test), then an end-to-end
# smoke test of the real window against tests/fake_daemon.py
test-app: app/node_modules
	@cd app && node --test test/*.test.js && PYTHON=$(PYTHON) ./node_modules/.bin/electron test/smoke.js

# Pull Ulanzi_Studio.dylib out of the official installer without installing it.
# Uses a local .pkg (PKG=...) if there is one, otherwise downloads it (~280 MB, deleted afterwards).
lib:
	@tmp=$$(mktemp -d) && pkg="$(PKG)" \
		&& if [ -z "$$pkg" ]; then echo "downloading Ulanzi Studio from $(PKG_URL)"; \
			pkg="$$tmp/UlanziStudio.pkg"; curl -fL --progress-bar -o "$$pkg" "$(PKG_URL)"; fi \
		&& pkgutil --expand-full "$$pkg" "$$tmp/x" && mkdir -p lib && cp "$$tmp/x/$(PKG_LIB)" lib/; \
		rc=$$?; rm -rf "$$tmp"; test $$rc -eq 0 && echo "extracted lib/Ulanzi_Studio.dylib"; exit $$rc

# Ulanzi Studio holds the dial connection; warn if it's running
check:
	@test -f lib/Ulanzi_Studio.dylib -o -f "$(APP_LIB)" -o -n "$$ULANZI_LIB" || { echo "no Ulanzi_Studio.dylib: run 'make lib' or install Ulanzi Studio"; exit 1; }
	@! pgrep -xq UlanziDeck || echo "warning: Ulanzi Studio is running, quit it first"
