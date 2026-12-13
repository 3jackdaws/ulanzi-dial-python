# ulanzi-dial-python

Control the **Ulanzi D100H dial** from Python on macOS, without Ulanzi Studio running.

It drives the dial through Ulanzi's own SDK (`Ulanzi_Studio.dylib`, shipped inside the Ulanzi Studio
installer) using `ctypes`. No third-party Python packages are needed.

## Setup

1. Download **Ulanzi Studio for Mac** from Ulanzi. Either install it, or put the `.pkg` in this
   folder and run `make lib` to extract just the SDK into `lib/` without installing anything.
   (The SDK is Ulanzi's proprietary code, so it isn't included in this repo.)
2. Use a Python that can load third-party libraries, such as Homebrew's (`/opt/homebrew/bin/python3`,
   the Makefile default). Apple's `/usr/bin/python3` will probably refuse to load the SDK.
3. Pair the dial over Bluetooth and **quit Ulanzi Studio**: only one program can use the dial at a time.

## Usage

| Command | What it does |
|---|---|
| `make tui` | Live terminal UI: status, input activity, event log. `+`/`-` adjust haptic strength |
| `make claude` | Control Claude Code (or any terminal) with the dial, see below |
| `make info` | Print firmware, battery, serial number, LED and haptic settings |
| `make listen` | Print every event from the dial as JSON |

`ulanzi.py` also works as a CLI for any SDK function:

```sh
./ulanzi.py get Battery                 # getDeviceBattery -> JSON reply
./ulanzi.py set MotorStrength 128       # haptic strength, 0 (off) .. 255
./ulanzi.py functions                   # list every get/set function in the SDK
./ulanzi.py call <function> @ 1 2       # call any function; @ = the dial's ID
```

…or as a library:

```python
from ulanzi import Dial

dial = Dial()
dial.wait_connected()
print(dial.get("Battery"))
dial.on_message = lambda dev, msg: print(msg)
while True:
    dial.pump(1)   # SDK callbacks only fire while the run loop is pumped
```

## Inputs

The dial reports every input as `{"type": "deviceKeyEvent", "index": N, "status": 1|0}`:

| Index | Input |
|---|---|
| 9 / 10 | knob turned left / right (one event per click, press only) |
| 7 | knob pressed (press and release arrive together, so long-press can't be detected) |
| 1–6, 8 | buttons, with real press/release timing |

## Controlling Claude Code

`claude_dial.py` turns dial events into keypresses for the frontmost app, but only when that app
is a terminal or code editor (`TARGET_APPS`). Default bindings (`BINDINGS`):

| Dial | Key | Claude Code |
|---|---|---|
| turn left / right | ↑ / ↓ | move through menus and prompt history |
| knob press | Enter | confirm |
| button 1 | Esc | interrupt |
| button 2 | Shift+Tab | cycle permission mode |
| buttons 3 / 4 / 6 | 1 / 2 / 3 | permission prompt: yes / yes, don't ask again / no |
| button 5 | Esc Esc | rewind / clear input |
| button 8 | Ctrl+O | toggle transcript |

macOS needs **Accessibility** permission for the app running the script (System Settings → Privacy &
Security → Accessibility), otherwise the keys are silently dropped.

## Known limitations

- SDK functions that return a string directly (e.g. `getDeviceName`) aren't decoded by `get`/`call`.
- Only the first connected dial is used.
- Valid value ranges are mostly unknown. Haptic strength scales over 0–255; LED work mode 1 is "solid".
- Firmware update and image upload functions are callable but not wrapped.
- macOS only.

Tested with Ulanzi Studio 3.4.16 (SDK 2.0.55) and D100H firmware 1.3.8.1.
