# CLAUDE.md

Python control of the Ulanzi D100H dial on macOS via Ulanzi's own SDK. See README.md for usage.

## Layout

- `scripts/` — the Python scripts; they import each other as top-level modules (tests put `scripts/` on `sys.path`).
  - `ulanzi.py` — `Dial` wrapper around the SDK + CLI. Everything else builds on it.
  - `dial_tui.py` — curses status/input viewer (`make tui`).
  - `claude_dial.py` — dial events → keypresses for Claude Code (`make claude`); `press`, `handle_event`, `KEYCODES`.
    `MEDIA_KEYS` (play/pause, volume…) are posted as NSEvent system-defined events and go to any app.
  - `dial_daemon.py` — layered bindings; JSON events on stdout, commands on stdin (protocol in its docstring).
    Validates and writes the config, so the UI never touches the file.
  - `keytap.py` — CGEventTap the daemon runs while the app records a binding, so shortcuts macOS keeps
    from apps (cmd+tab, ctrl+left) can be recorded. It swallows all keys: the app stops recording on blur.
- `voice/` — voice input (`make voice`, or run by the app). The one exception to dependency-free: it has its
  own venv (`make voice-setup`, gitignored `voice/.venv`) with NeMo/PyTorch for NVIDIA Canary-Qwen 2.5B.
  `voice.py` speaks a JSON protocol like the daemon's (docstring). `dictation.py` holds the logic without the
  ML stack, so `tests/` can test it, and `loading.py` the staged load progress (step times cached in
  `~/Library/Caches/ulanzi-dial/`). It types with `claude_dial.type_text` (CGEvent unicode strings).
  The daemon turns `voice:*` bindings into `voice-cmd` events, and `main.js` relays them to the voice
  process, which it starts, restarts and stops from the config's `voice` section. The voice settings'
  `talk_button` (press/release → hold-to-talk or tap) and `wake_button` (toggles `wake`) override bindings
  on every layer, like `layer_button`. Only a wake/submit word change restarts the process (model reload).
- `app/` — Electron settings UI (`make app`); spawns the daemon. Node dev dependencies: `electron`,
  `@electron/packager`. `make dist`/`make install` build `Ulanzi Dial.app`: scripts/, voice/*.py and lib/ are
  copied into Resources, and `build.json` there gives Python, the repo path (for voice/.venv) and the bundle ID.
  Keep the Python side dependency-free; Node stays inside `app/`.
- `linux/` — the Linux version, deliberately separate: imports nothing from `scripts/` and the macOS code knows
  nothing of it. `protocol.py` is the dial's protocol (worked out from the SDK, confirmed against real traffic:
  BLE GATT service 1971, write FD01, notify FD00, 20-byte packets with the first 16 TEA-encrypted, a 1 s
  heartbeat, no handshake), `dial.py` runs it over BlueZ with bleak (linux/'s one dependency), `keys.py` sends
  keys via uinput, `ulanzi_dial.py` is layers + main. Not yet run on Linux with a real dial. The Makefile
  includes `linux/linux.mk` on Linux (run, listen, test, setup, install). Tests in `linux/tests/`: `make test`
  on Linux, `make linux-test` anywhere (Docker, privileged for /dev/uinput); CI's linux job.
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
  "KehwinDeviceManager" SDK, shared with mice/presenters, so many functions don't apply to the dial.
- SDK 3.x (3.1.3, Ulanzi Studio 3.5.10) exports only `KD_DeviceMethodEntry()`: it returns a table, a layout
  version (4) then 147 function pointers with scrambled symbols. `SDK_TABLE` in `ulanzi.py` gives each slot its
  2.x export name, worked out from the Objective-C method it forwards to (`otool -tV` on the dylib); `SDK`
  exposes them under those names. SDK 2.x (2.0.55, Ulanzi Studio 3.4.16) exported them directly; `load_sdk`
  takes either. A new table version exits with an error: map the slots again rather than guess.
- C prototypes aren't in any header. SDK 2.x logged them all (`strings -arch arm64 Ulanzi_Studio.dylib` lists
  lines like `_Bool setDeviceMotorStrength(const char *, int)`); 3.x keeps the same signatures.
- `sdkInit("BF1C7D81", debug)` — the custom code is what Ulanzi Studio passes. `debug=True` floods stderr.
- Callbacks: connected/disconnected `(const char *id, int mode)`, message `(const char *id, const char *json)`.
  They only fire while the CoreFoundation run loop runs, hence `Dial.pump()`.
- Getters are **async**: `getDeviceX(id)` returns a bool, the value arrives as a JSON message
  `{"type": "deviceX", "access": 1, ...}`. Some reply types don't match the getter name
  (`getDeviceChargingStatus` → `deviceCharging`). Writes are acked with `access: 0`, device-initiated
  events have `access: 2`.
- A few functions return strings directly (`getDeviceName`, `getDeviceId`, …), not supported by `get`.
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
- Keep it dependency-free (stdlib + ctypes) and macOS-only; only `voice/` has dependencies, in its own venv.
- Don't run voice input for real from an agent session with the default wake phrase: it types into the
  frontmost app. Drive `VoiceInput` with `tests.fakes.FakeTextPrompt` as the target, and feed it audio
  through `process()`. `tests/fake_voice.py` stands in for it in the smoke test.
