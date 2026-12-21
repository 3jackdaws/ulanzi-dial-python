#!/usr/bin/env python3
"""Ulanzi D100H dial on Linux: dial inputs become key presses, by layer.

Reads the same bindings file format as the macOS app, from ~/.config/ulanzi-dial/bindings.json (copy yours
across, or start from the defaults). Differences from macOS: layers don't switch by app (Linux has no
portable way to know which app is in front), and voice bindings are ignored.

  ulanzi_dial.py            run (Ctrl+C to stop)
  ulanzi_dial.py --listen   print the dial's events without sending keys
"""
import argparse
import asyncio
import json
import os
import sys

import keys
import protocol

CONFIG_PATH = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                           "ulanzi-dial", "bindings.json")
DEFAULT_CONFIG = {
    "layer_button": 8,
    "haptics": None,
    "default": {"bindings": {}},
    "layers": [
        {"name": "Claude Code", "bindings": {"9": "up", "10": "down", "7": "enter", "1": "esc", "2": "shift+tab",
                                             "3": "1", "4": "2", "6": "3", "5": "esc esc"}},
        {"name": "Media", "bindings": {"9": "volumedown", "10": "volumeup", "7": "playpause",
                                       "1": "prevtrack", "2": "nexttrack", "3": "mute"}},
    ],
}
INPUT_NAMES = {7: "knob press", 8: "button 8", 9: "knob left", 10: "knob right",
               **{i: f"button {i}" for i in range(1, 7)}}


def load_config(path=CONFIG_PATH):
    """The config (defaults if there's no file), with int input indexes. Raises ValueError if it's unusable."""
    try:
        with open(path) as f:
            raw = json.load(f)
    except FileNotFoundError:
        raw = DEFAULT_CONFIG
    bindings = lambda b: {int(i): str(s).strip() for i, s in ((b or {}).get("bindings") or {}).items()  # noqa: E731
                          if str(s).strip() and not str(s).startswith("voice:")}
    layers = [{"name": str(layer.get("name") or f"Layer {n + 1}"), "bindings": bindings(layer)}
              for n, layer in enumerate(raw.get("layers") or [])]
    if not layers:
        raise ValueError(f"{path}: needs at least one layer")
    haptics, layer_button = raw.get("haptics"), raw.get("layer_button")
    return {"layers": layers, "default": bindings(raw.get("default")),
            "layer_button": None if layer_button is None else int(layer_button),
            "haptics": None if haptics is None else max(0, min(255, int(haptics)))}


def problems(config):
    """Bindings that can't be sent on Linux, as messages."""
    named = [("Default", config["default"])] + [(layer["name"], layer["bindings"]) for layer in config["layers"]]
    return [f"{name}: can't send '{spec}'" for name, bindings in named for spec in bindings.values() if keys.bad(spec)]


class Layers:
    """Layer state and dispatch: on_input(index, status) presses the bound keys. press is injectable for tests."""

    def __init__(self, config, press, log=print):
        self.config, self.press, self.log = config, press, log
        self.layer = 0

    @property
    def current(self):
        return self.config["layers"][self.layer]

    def binding(self, index):
        return self.current["bindings"].get(index) or self.config["default"].get(index)

    def on_input(self, index, status):
        """status 1 = pressed, 0 = released. The knob's turns and press only report status 1."""
        if status != 1:
            return
        if index == self.config["layer_button"]:
            self.layer = (self.layer + 1) % len(self.config["layers"])
            self.log(f"layer: {self.current['name']}")
            return
        spec = self.binding(index)
        if spec and not keys.bad(spec):
            self.press(spec)
        self.log(f"{INPUT_NAMES.get(index, index)}: {spec or '(unbound)'}")


def handle(event, session, layers, haptics=None, listen=False, log=print):
    """One event from the dial (dial.Session events)."""
    if listen:
        log(json.dumps(event))
    if event["type"] == "connected":
        log("connected")
        if haptics is not None:
            session.send(protocol.set_haptics(haptics))
    elif event["type"] == "key" and not listen:
        layers.on_input(event["index"], event["status"])


async def run(config, listen=False):
    import bleak  # noqa: F401, PLC0415 (fail now, not on every reconnect)

    import dial  # noqa: PLC0415

    kb = None if listen else keys.Keyboard()
    layers = Layers(config, kb.press if kb else (lambda spec: None))
    print(f"layer: {layers.current['name']}")
    waiting = False
    while True:
        address = dial.find_address()
        if not address:
            if not waiting:
                print("waiting for the dial: pair it first (Bluetooth settings, or bluetoothctl)")
            waiting = True
            await asyncio.sleep(5)
            continue
        waiting = False
        try:
            await dial.connect(address, lambda event, session: handle(event, session, layers, config["haptics"], listen))
            print("disconnected")
        except Exception as e:  # noqa: BLE001 (bleak raises several kinds: switched off, out of range...)
            print(f"can't reach the dial: {e}")
        await asyncio.sleep(2)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--listen", action="store_true", help="print the dial's events, don't send keys")
    ap.add_argument("--config", default=CONFIG_PATH)
    args = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # so the log reaches journald as it happens
    try:
        config = load_config(args.config)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        sys.exit(f"can't use the config: {e}")
    for problem in problems(config):
        print(f"warning: {problem}", file=sys.stderr)
    try:
        asyncio.run(run(config, args.listen))
    except (PermissionError, FileNotFoundError) as e:
        sys.exit(f"{e}\nRun make setup (see linux/README.md): it loads uinput and gives you access to /dev/uinput.")
    except ImportError as e:
        sys.exit(f"{e}\nInstall bleak: sudo apt install python3-bleak, or pip install bleak")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
