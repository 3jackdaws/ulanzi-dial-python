# Ulanzi Dial on Linux

The dial's buttons and knob send keys, by layer, using the same bindings file as the macOS app. It's a
separate, smaller program: no settings window, no voice input, and layers don't switch by app.
Python 3.10+ and [bleak](https://github.com/hbldh/bleak) (Bluetooth); works on X11 and Wayland.

It talks to the dial directly over Bluetooth (BlueZ), without Ulanzi's SDK (there's no Linux SDK).
[protocol.py](protocol.py) has the protocol, worked out from the macOS SDK and checked against the real dial's
traffic on macOS. **It hasn't been run on Linux with a real dial yet**, so `make listen` is the place to start.

## Setup

From the repo root (the Makefile detects Linux):

```sh
sudo apt install python3-bleak   # or: pip install bleak
make setup     # once, asks for sudo: lets you send keys through /dev/uinput without root
```

Pair the dial over Bluetooth (Settings, or `bluetoothctl`), then:

```sh
make listen    # print the dial's events; press buttons and turn the knob
make run       # send keys (Ctrl+C to stop)
make install   # copy to ~/.local/share/ulanzi-dial and run at login (systemd user service)
```

`make listen` prints `connected` once the dial answers, then one `key` event per input (buttons send
`status` 1 then 0; the knob's press and turns send 1 only). The service's log:
`journalctl --user -u ulanzi-dial -f`. `make uninstall` removes it.

## Bindings

`~/.config/ulanzi-dial/bindings.json`. Without one you get two layers: **Claude Code** (arrows, Enter, Esc,
Shift+Tab, 1/2/3 for permission prompts) and **Media** (volume on the knob, play/pause on knob press).
Button 8 switches layers.

The format is the macOS app's, so you can copy that file across (from
`~/Library/Application Support/ulanzi-dial/`). Its `apps`, `auto` and `voice` settings are ignored.

```json
{
  "layer_button": 8,
  "haptics": 200,
  "default": {"bindings": {"7": "playpause"}},
  "layers": [
    {"name": "Claude Code", "bindings": {"9": "up", "10": "down", "1": "esc", "5": "esc esc"}},
    {"name": "Editing", "bindings": {"9": "ctrl+z", "10": "ctrl+shift+z", "1": "ctrl+s"}}
  ]
}
```

- Inputs: 1–6 and 8 are buttons, 7 is the knob press, 9/10 are the knob turned left/right.
- Keys: `ctrl+shift+z`, a sequence like `esc esc`, letters, digits, punctuation, `f1`–`f12`, arrows,
  `home`/`end`/`pageup`/`pagedown`, and the media keys `playpause`, `nexttrack`, `prevtrack`, `volumeup`,
  `volumedown`, `mute`, `brightnessup`, `brightnessdown`. `cmd` is the Super key.
- `haptics` (0–255) sets how strong the knob's clicks are.
- `default` bindings apply on every layer that leaves an input unbound.

## Development

```sh
make test         # on Linux
make linux-test   # on macOS or Linux: the tests in Docker
```

The Docker container is privileged so that key sending is tested through a real `/dev/uinput`. The dial side
is tested against packets recorded from a real dial (`tests/test_dial.py`); Docker can't reach Bluetooth.
`tools/mac_gatt_sniff.swift` (macOS) lists the dial's GATT services and prints its notifications, to check
the protocol against a real dial.
