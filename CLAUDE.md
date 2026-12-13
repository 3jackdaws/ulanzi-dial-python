# CLAUDE.md

Python control of the Ulanzi D100H dial on macOS via Ulanzi's own SDK. See README.md for usage.

## Layout

- `scripts/` — the Python scripts; they import each other as top-level modules (tests put `scripts/` on `sys.path`).
  - `ulanzi.py` — `Dial` wrapper around the SDK + CLI. Everything else builds on it.
  - `dial_tui.py` — curses status/input viewer (`make tui`).
  - `claude_dial.py` — dial events → keypresses for Claude Code (`make claude`); `press`, `handle_event`, `KEYCODES`.
  - `dial_daemon.py` — layered bindings; JSON events on stdout, commands on stdin (protocol in its docstring).
    Validates and writes the config, so the UI never touches the file.
- `app/` — Electron settings UI (`make app`); spawns the daemon, only Node dependency is `electron`.
  Keep the Python side dependency-free; Node stays inside `app/`.
- `tests/` — stdlib `unittest`; `make test` (no hardware), `make test-hw` (real dial).
  `fake_daemon.py` runs the real `Daemon` without a dial, for the app's smoke test.
- `app/logic.js` — the window's pure logic (tested by `app/test/*.test.js`); `app/test/smoke.js` drives the
  real window against the fake daemon. `make test-app` runs both; `main.js` reads `DIAL_DAEMON`,
  `DIAL_CONFIG`, `DIAL_HIDDEN` for this.
- `.github/workflows/test.yml` — CI on macOS (the scripts load macOS frameworks at import).
- `lib/Ulanzi_Studio.dylib` — the SDK, **gitignored**; `make lib` downloads/extracts it.

## The SDK (Ulanzi_Studio.dylib)

- Comes from the Ulanzi Studio installer at
  `Ulanzi_Studio.pkg/Payload/Ulanzi Studio.app/Contents/Frameworks/`. Internally it's Kehwin's
  "KehwinDeviceManager" SDK (v2.0.55), shared with mice/presenters, so many exports don't apply to the dial.
- C prototypes aren't in any header, but the dylib logs them: `strings -arch arm64 Ulanzi_Studio.dylib`
  lists lines like `_Bool setDeviceMotorStrength(const char *, int)`. Use those as the source of truth.
- `sdkInit("BF1C7D81", debug)` — the custom code is what Ulanzi Studio passes. `debug=True` floods stderr.
- Callbacks: connected/disconnected `(const char *id, int mode)`, message `(const char *id, const char *json)`.
  They only fire while the CoreFoundation run loop runs, hence `Dial.pump()`.
- Getters are **async**: `getDeviceX(id)` returns a bool, the value arrives as a JSON message
  `{"type": "deviceX", "access": 1, ...}`. Some reply types don't match the getter name
  (`getDeviceChargingStatus` → `deviceCharging`). Writes are acked with `access: 0`, device-initiated
  events have `access: 2`.
- A few exports return strings directly (`getDeviceName`, `getDeviceId`, …), not supported by `get`.
- To see how Ulanzi Studio uses a function, disassemble the app binary (`UlanziDeck`), e.g.
  `otool -tV -p <mangled symbol>`; it `dlopen`s the SDK and calls through resolved function pointers.

## Device facts (firmware 1.3.8.1)

- Connects over Bluetooth LE (HID VID 0xFFF1, PID 0x82, "Ulanzi Dial"). While the SDK is connected the
  dial stops sending its own keyboard events.
- Inputs: `deviceKeyEvent` index 9/10 = knob left/right (press only), 7 = knob press (press+release
  arrive together, so no long-press), 1–6 and 8 = buttons with real press/release.
- Haptics: `MotorStrength` 0–255 scales strength (Ulanzi Studio only uses 0/255). It doesn't seem to
  persist: a value of 128 was found reset to 255 later. `dial_daemon.py` stores the app's value in the config
  and re-applies it on every connect. Write acks (`access: 0`) are ignored when reading the value.
- LED: `DialMiniLed*`; ranges unknown apart from work mode 1 = solid.
- Ulanzi's `ustudio-cli` (Claude Code hook → device state) only targets Wi-Fi devices, not the D100H;
  its event→state map in `hooks/mappings.js` is a useful reference.

## Working on this repo

- Use `/opt/homebrew/bin/python3` (Makefile default). Apple's python has library validation.
- Only one process can own the dial: quit Ulanzi Studio and any running `make tui`/`make claude`/`listen`
  before hardware work.
- Never commit the dylib or installer (proprietary, no redistribution grant; the .pkg is ~280 MB).
- Never commit device identifiers (the dial's SN / UUID print in `make info`).
- Hardware writes: read the current value first and restore it afterwards (see `test_hardware.py`).
  Don't touch `setDeviceSN`/`UUID`, reboot, or firmware upgrade functions.
- Don't test `claude_dial.press()` for real from an agent session: it types into the frontmost app,
  which is usually the session itself. Test `handle_event` with a fake `send` instead.
- Tests assert state, not calls: use the stateful fakes in `tests/fakes.py` (`fake_dial`, which keeps
  device settings, and `FakeClaudePrompt`) and check the resulting settings, UI state or prompt state.
- Keep it dependency-free (stdlib + ctypes) and macOS-only.
