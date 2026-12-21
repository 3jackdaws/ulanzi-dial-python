# Ulanzi Dial on Linux

The dial's buttons and knob send keys, by layer, using the same bindings file as the macOS app. It's a
separate, smaller program: no settings window, no voice input, and layers don't switch by app.
Python 3.10+ standard library only; works on X11 and Wayland.

It talks to the dial directly, without Ulanzi's SDK (there's no Linux SDK). [protocol.py](protocol.py) has the
protocol, worked out from the macOS SDK. **It hasn't been tried on a real dial on Linux yet**, so
`--listen` is the place to start.

## Setup

```sh
# Access to the dial and to /dev/uinput (for sending keys) without root
echo uinput | sudo tee /etc/modules-load.d/uinput.conf && sudo modprobe uinput
sudo cp linux/70-ulanzi-dial.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
```

Pair the dial over Bluetooth (Settings, or `bluetoothctl`), then:

```sh
python3 linux/ulanzi_dial.py --listen   # print the dial's events; press buttons and turn the knob
python3 linux/ulanzi_dial.py            # send keys
```

`--listen` prints `connected` once the dial accepts the handshake, then one `key` event per input. Until
then the dial types its own keys (`native` events).

**Run at login** with the systemd user service:

```sh
mkdir -p ~/.local/share/ulanzi-dial ~/.config/systemd/user
cp linux/*.py ~/.local/share/ulanzi-dial/
cp linux/ulanzi-dial.service ~/.config/systemd/user/
systemctl --user enable --now ulanzi-dial
journalctl --user -u ulanzi-dial -f      # its log
```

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
make linux-test   # from the repo root, on macOS or Linux: runs the tests in Docker
```

The container is privileged so that key sending is tested through a real `/dev/uinput`. The dial side is
tested against a fake dial (`tests/test_hiddial.py`); Docker can't reach Bluetooth.
`tools/mac_hid_capture.py` (macOS) lists the dial's HID reports and captures its traffic, to check the
protocol against a real dial.
