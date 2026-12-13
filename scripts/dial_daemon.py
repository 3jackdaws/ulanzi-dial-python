#!/usr/bin/env python3
"""Layered keybindings for the Ulanzi D100H, driven over stdin/stdout (used by the Electron app in app/).

The config holds a list of layers, each with its own bindings and an optional list of apps it
may type into, plus a layer button that cycles through the layers, plus the haptic strength
(re-applied whenever the dial connects, since the dial doesn't keep it).

stdout: one JSON event per line
  {"event": "config", "path": ..., "config": {...}, "errors": [...], "keys": [...], "modifiers": [...], "inputs": {...}}
  {"event": "layer", "index": 0, "name": "Claude Code"}
  {"event": "connected"} / {"event": "disconnected"}
  {"event": "input", "index": 9, "status": 1, "action": "..."}
  {"event": "haptics", "value": 128}       haptic strength 0..255 on the device
  {"event": "accessibility", "trusted": false}
  {"event": "error", "message": "..."}
stdin: one JSON command per line
  {"cmd": "layer", "index": 1}           switch layer
  {"cmd": "save", "config": {...}}       validate, write and apply a config
  {"cmd": "reload"}                      re-read the config file
  {"cmd": "haptics", "value": 128}       set haptic strength now and remember it
The daemon exits when stdin closes.
"""
import argparse
import copy
import json
import os
import queue
import sys
import threading

from claude_dial import BINDINGS, KEYCODES, MODIFIERS, TARGET_APPS, _cg, bad_bindings, frontmost_app, handle_event, press
from dial_tui import INPUT_NAMES

CONFIG_PATH = os.path.expanduser("~/Library/Application Support/ulanzi-dial/bindings.json")

DEFAULT_CONFIG = {
    "layer_button": 8,
    "haptics": None,  # None: leave the dial's own setting alone
    "layers": [
        {"name": "Claude Code", "apps": sorted(TARGET_APPS),
         "bindings": {i: k for i, k in BINDINGS.items() if i != 8}},
        {"name": "Navigate", "apps": None, "bindings": {
            9: "left", 10: "right", 7: "space", 1: "cmd+z", 2: "cmd+shift+z",
            3: "cmd+c", 4: "cmd+v", 5: "cmd+s", 6: "esc"}},
    ],
}


def validate(config):
    """Normalise a config (JSON string keys -> ints) and return (config, errors)."""
    errors = []
    try:
        layers = config["layers"]
        assert isinstance(layers, list) and layers, "needs at least one layer"
        out = {"layer_button": config.get("layer_button"), "haptics": config.get("haptics"), "layers": []}
        if out["layer_button"] is not None:
            out["layer_button"] = int(out["layer_button"])
        if out["haptics"] is not None:
            out["haptics"] = int(out["haptics"])
            assert 0 <= out["haptics"] <= 255, "haptics must be 0..255"
        for n, layer in enumerate(layers):
            bindings = {int(i): str(spec).strip() for i, spec in (layer.get("bindings") or {}).items()
                        if str(spec).strip()}
            apps = layer.get("apps")
            out["layers"].append({"name": str(layer.get("name") or f"Layer {n + 1}"),
                                  "apps": list(apps) if apps else None, "bindings": bindings})
            errors += [f"{out['layers'][-1]['name']}: can't send '{c}'" for c in bad_bindings(bindings)]
    except (KeyError, TypeError, ValueError, AssertionError) as e:
        return None, [f"invalid config: {e}"]
    return out, errors


def load_config(path):
    """Read and validate the config file; a missing file gives the defaults."""
    if not os.path.exists(path):
        return copy.deepcopy(DEFAULT_CONFIG), []
    try:
        with open(path) as f:
            return validate(json.load(f))
    except (OSError, ValueError) as e:
        return None, [f"can't read {path}: {e}"]


class Daemon:
    """Layer state plus dispatch of dial events; all I/O is injectable for tests."""

    def __init__(self, path, send=press, frontmost=frontmost_app, emit=None, ignore_apps=(), dial=None):
        self.path, self.send, self.frontmost, self.dial = path, send, frontmost, dial
        self.emit = emit or (lambda event: print(json.dumps(event), flush=True))
        self.ignore_apps = set(ignore_apps)  # never type into these (e.g. the settings app itself)
        self.layer = 0
        self.haptics = None  # strength last reported by / written to the device
        self.config, self.errors = load_config(path)
        if self.config is None:
            self.config = copy.deepcopy(DEFAULT_CONFIG)

    @property
    def current(self):
        return self.config["layers"][self.layer]

    def announce(self):
        self.emit({"event": "config", "path": self.path, "config": self.config, "errors": self.errors,
                   "keys": list(KEYCODES), "modifiers": list(MODIFIERS),
                   "inputs": {str(i): n for i, n in INPUT_NAMES.items()},
                   "presets": {"Terminals & editors": sorted(TARGET_APPS)}})
        self.emit({"event": "layer", "index": self.layer, "name": self.current["name"]})

    def set_layer(self, index):
        if 0 <= index < len(self.config["layers"]):
            self.layer = index
            self.emit({"event": "layer", "index": index, "name": self.current["name"]})

    def apply(self, config, errors):
        """Use a validated config; keep the old one if it has errors."""
        self.errors = errors
        if config is not None and not errors:
            self.config = config
            self.layer = min(self.layer, len(config["layers"]) - 1)
        self.announce()

    def write(self, config):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(config, f, indent=2)
        os.replace(tmp, self.path)

    def save(self, raw):
        config, errors = validate(raw)
        if config is not None and not errors:
            config["haptics"] = self.config.get("haptics")  # owned by the haptics command, not the editor
            self.write(config)
        self.apply(config, errors)

    @property
    def device(self):
        return self.dial.devices[0] if self.dial and self.dial.devices else None

    def set_haptics(self, value):
        """Set the haptic strength on the dial (if connected) and remember it in the config."""
        value = max(0, min(255, int(value)))
        if self.device and self.dial.call("setDeviceMotorStrength", self.device, value):
            self.haptics = value
        self.config["haptics"] = value
        self.write(self.config)
        self.emit({"event": "haptics", "value": value})

    def on_connect(self):
        """The dial forgets its haptic strength: re-apply ours, or ask what it has if we have none."""
        self.emit({"event": "connected"})
        if self.config.get("haptics") is not None:
            self.set_haptics(self.config["haptics"])
        elif self.device:
            self.dial.call("getDeviceMotorStrength", self.device)  # answered via on_message

    def command(self, cmd):
        kind = cmd.get("cmd")
        if kind == "layer":
            self.set_layer(int(cmd.get("index", -1)))
        elif kind == "save":
            self.save(cmd.get("config"))
        elif kind == "reload":
            self.apply(*load_config(self.path))
        elif kind == "haptics":
            self.set_haptics(cmd.get("value", 255))
        else:
            self.emit({"event": "error", "message": f"unknown command {kind!r}"})

    def on_message(self, dev, msg):
        kind = msg.get("type")
        if kind == "disconnected":
            self.emit({"event": "disconnected"})
            return
        if kind == "deviceMotorStrength" and "value" in msg and msg.get("access") != 0:  # not write acks
            self.haptics = msg["value"]
            self.emit({"event": "haptics", "value": self.haptics})
        if kind != "deviceKeyEvent":
            return
        index, status = msg.get("index"), msg.get("status")
        if index == self.config["layer_button"]:
            if status == 1:
                self.set_layer((self.layer + 1) % len(self.config["layers"]))
            action = "next layer"
        elif self.frontmost() in self.ignore_apps:
            action = None
        else:
            apps = self.current["apps"]
            action = handle_event(msg, send=self.send, frontmost=self.frontmost,
                                  bindings=self.current["bindings"], targets=set(apps) if apps else None)
        self.emit({"event": "input", "index": index, "status": status, "action": action})


def read_commands(q):
    for line in sys.stdin:
        q.put(line)
    q.put(None)  # stdin closed: the app went away


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=CONFIG_PATH)
    ap.add_argument("--ignore-app", action="append", default=[], help="bundle ID that never gets keys")
    args = ap.parse_args()

    from ulanzi import Dial  # loads the vendor SDK
    daemon = Daemon(args.config, ignore_apps=args.ignore_app)
    daemon.announce()
    daemon.emit({"event": "accessibility", "trusted": bool(_cg.AXIsProcessTrusted())})
    try:
        daemon.dial = dial = Dial()
    except SystemExit as e:
        daemon.emit({"event": "error", "message": str(e)})
        return 1
    dial.on_message = daemon.on_message

    commands = queue.Queue()
    threading.Thread(target=read_commands, args=(commands,), daemon=True).start()
    connected = False
    while True:
        dial.pump(0.05)
        dial.messages.clear()  # handled via on_message; don't let them pile up
        if bool(dial.devices) != connected:
            connected = bool(dial.devices)
            if connected:
                daemon.on_connect()
        while not commands.empty():
            line = commands.get()
            if line is None:
                return 0
            try:
                daemon.command(json.loads(line))
            except (ValueError, AttributeError) as e:
                daemon.emit({"event": "error", "message": f"bad command: {e}"})


if __name__ == "__main__":
    sys.exit(main())
