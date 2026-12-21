# Ulanzi Dial for Claude Code

A macOS menu-bar app that turns the **Ulanzi D100H dial** into a controller for Claude Code, or for any
other app, with **voice dictation** that runs on your Mac. Ulanzi Studio doesn't need to be running.

<img src="docs/demo.png" alt="The Ulanzi Dial settings window: the dial picture, a layer's bindings and the voice input strip" width="760">

- **Layers of keybindings.** Each button and the knob can send keys, macros, media keys (play/pause,
  volume) or voice commands. A layer can switch on by itself when one of its apps comes to the front.
- **Voice input.** Say "hey claude", or hold a dial button, and talk. Your words are typed live into the
  terminal, and saying "submit" sends them. Speech is transcribed with
  [NVIDIA Canary-Qwen 2.5B](https://huggingface.co/nvidia/canary-qwen-2.5b) on your Mac's GPU, so nothing
  leaves the machine.

## Setup

1. **Get Ulanzi's SDK.** It's proprietary, so it isn't in this repo. `make lib` downloads the Ulanzi Studio
   installer (~280 MB), extracts `Ulanzi_Studio.dylib` into `lib/` without installing anything, and
   deletes the installer. Alternatively, `make lib PKG=/path/to/installer.pkg` uses an installer you
   already have, and an installed Ulanzi Studio is found automatically.
2. **Use Homebrew's Python** (`/opt/homebrew/bin/python3`, the Makefile default). Apple's
   `/usr/bin/python3` refuses to load the SDK. The app itself needs Node.
3. **Pair the dial** over Bluetooth and **quit Ulanzi Studio**, because only one program can use the dial
   at a time.
4. **Run `make install`.** This builds **Ulanzi Dial.app**, copies it to `/Applications` and opens it. It
   lives in the menu bar, and its menu has **Open at Login**. In System Settings → Privacy & Security,
   give it **Accessibility** permission, or macOS silently drops the keys it sends.
   - The app has its own copy of the scripts and the SDK, so run `make install` again after you change
     them. Each rebuild has a new ad-hoc signature, so macOS asks for Accessibility permission again.
   - It still uses Homebrew's Python, and voice input's environment in this repo.
   - `make app` runs it from source instead, without building (needs Node; installs Electron on first run).
   - `make dist` builds it into `dist/` without installing.
5. **For voice input,** run `make voice-setup` (needs [uv](https://docs.astral.sh/uv/)). It builds a
   separate Python environment in `voice/.venv` with PyTorch and NeMo. The speech model (~5 GB) downloads
   the first time voice input starts.

## The app

The window shows a picture of the dial next to the bindings for the selected layer. Click an input on
the picture to edit it, and press it on the dial to see it light up. The menu bar icon shows the active
layer, and 🎙 while voice input is listening.

**Bindings.** Each row's **Does** menu sets what that input does:

| Does | |
|---|---|
| Keys | Key combos such as `cmd+shift+z`. Separate several with spaces for a sequence (`esc esc`). **Record** captures keys as you press them, including system shortcuts like ⌘Tab, until you click **Done**. |
| Media | Play/pause, next and previous track, volume up and down, mute, brightness up and down. These work whatever app is in front. For volume, bind them to the knob. |
| Voice | Listen on/off, submit, and cancel for voice input. |
| Every layer | **Talk** and **Wake phrase on/off** (see [Voice input](#voice-input)), and **Next layer**. These override the button's binding on every layer. |

**Layers.**
- Each layer has its own bindings, plus a list of apps it may type into. Leave the list empty to allow
  any app.
- Inputs a layer leaves empty use the bindings on the **Default** tab.
- Tick **Switch to this layer…** to make a layer active whenever one of its apps is in front. The
  previous layer comes back when you leave those apps.
- Click **Save** to apply binding changes.

**Also:**
- **Identify buttons** teaches the picture where your dial's buttons are.
- The **Haptics** slider sets how strong the knob's clicks feel. It's re-applied each time the dial
  connects, because the dial doesn't remember it.
- Settings are stored in `~/Library/Application Support/ulanzi-dial/bindings.json`.

The default **Claude Code** layer only types into terminals and code editors:

| Dial | Key | In Claude Code |
|---|---|---|
| turn left / right | ↑ / ↓ | move through menus and prompt history |
| knob press | Enter | confirm |
| button 1 | Esc | interrupt |
| button 2 | Shift+Tab | cycle permission mode |
| buttons 3 / 4 / 6 | 1 / 2 / 3 | permission prompt: yes / yes, don't ask again / no |
| button 5 | Esc Esc | rewind / clear input |
| button 8 | — | next layer |

## Voice input

Turn on **Voice input** in the strip at the bottom of the window. Changes there apply immediately, with
no Save. The model takes about half a minute to load, and a progress bar shows how far along it is (sized
from how long each step took last time). macOS asks for microphone access the first time.

| Say | Does |
|---|---|
| "hey claude" … | Start dictating. The request can follow in the same breath: "Hey Claude, run the tests. Submit." |
| … "submit" | Press Enter. |
| "scratch that" | Delete the last phrase. |
| "cancel" | Delete everything dictated and stop listening. |
| "period", "comma", "question mark", … | Type the character instead of the word. Also "exclamation point", "colon", "semicolon", "m dash" (—), "ellipsis" (…) and "open/close paren". |

Text is typed as you speak and corrects itself as each phrase finishes. Each phrase takes about 0.3 s to
transcribe on an M3 Ultra. After 20 s of silence, listening stops and the text stays in the prompt.

Both the wake phrase and the submit word can be changed in the strip.

**Buttons instead of the wake phrase.** In a row's **Does** menu, under **Every layer**:
- **Talk:** hold the button to dictate while it's down, or tap it to start or stop listening.
- **Wake phrase on/off:** turns always-on listening for the wake phrase on and off, with a chime. The
  model stays loaded, so the talk button keeps working. The **Wake phrase** checkbox does the same.

Voice input only types into terminals and editors. If another app is in front, it waits and catches up
when a terminal is back in front.

## Linux

[linux/](linux/README.md) has a separate, smaller version for Linux: the dial's inputs send keys by layer,
from the same bindings file, but there's no settings window or voice input. It talks to the dial over
Bluetooth without Ulanzi's SDK, and hasn't been run on Linux with a real dial yet. On Linux the Makefile
switches to its targets: `make setup`, `make listen`, `make run`, `make install`, `make test`.

## Scripts

The app is a front end for `scripts/dial_daemon.py`, which owns the dial and sends the keys. The two talk
over JSON lines on stdin/stdout. Everything in `scripts/` uses only the standard library plus `ctypes`.

| Command | |
|---|---|
| `make tui` | Terminal UI showing status, input activity and an event log. `+`/`-` change haptic strength. |
| `make claude` | Default Claude Code bindings, without the app. |
| `make voice` | Voice input without the app. Give your terminal Microphone and Accessibility permission. |
| `make info` | Firmware, battery, serial number, LED and haptic settings. |
| `make listen` | Every event from the dial, as JSON. |

`scripts/ulanzi.py` wraps the SDK. It works as a command line tool for any SDK function
(`scripts/ulanzi.py get Battery`, `set MotorStrength 128`, `functions`), and as a library:

```python
from ulanzi import Dial  # with scripts/ on sys.path

dial = Dial()
dial.wait_connected()
dial.on_message = lambda dev, msg: print(msg)  # {"type": "deviceKeyEvent", "index": 7, "status": 1}
while True:
    dial.pump(1)  # SDK callbacks only fire while the run loop is pumped
```

Input indexes:
- 9 / 10: knob turned left / right. One event per click.
- 7: knob pressed. Press and release arrive together.
- 1–6 and 8: buttons, with real press and release timing.

## Development

```sh
make test      # Python unit tests, no dial needed
make test-hw   # also run against a connected dial (settings it changes are restored)
make test-app  # app logic tests + an end-to-end smoke test against a fake daemon
make linux-test  # the Linux version's tests, in Docker (on Linux, plain make test runs them)
```

CI (GitHub Actions, macOS) runs `make test` and `make test-app` on every push and pull request.

**Known limitations:**
- macOS only, apart from the more limited [Linux version](linux/README.md).
- Only the first connected dial is used.
- Valid ranges for most SDK settings are unknown.
- SDK functions that return a string directly aren't decoded.

Tested with Ulanzi Studio 3.4.16 (SDK 2.0.55) and D100H firmware 1.3.8.1. Also loads the SDK from
Ulanzi Studio 3.5.10 (SDK 3.1.3), which `make lib` downloads now.
