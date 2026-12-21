#!/usr/bin/env python3
"""Layered keybindings for the Ulanzi D100H, driven over stdin/stdout (used by the Electron app in app/).

The config holds a list of layers, each with its own bindings and an optional list of apps it
may type into (with "auto", the layer becomes active when one of those apps comes to the front, and the
previous layer comes back when another app does).
Inputs a layer leaves unbound use the "default" bindings. There is also a layer button that cycles
through the layers, the haptic strength
(re-applied whenever the dial connects, since the dial doesn't keep it), and the voice input settings
(the app runs voice/voice.py with them; bindings like "voice:toggle" become "voice-cmd" events for it).

stdout: one JSON event per line
  {"event": "config", "path": ..., "config": {...}, "errors": [...], "keys": [...], "modifiers": [...], "inputs": {...}}
  {"event": "layer", "index": 0, "name": "Claude Code"}
  {"event": "connected"} / {"event": "disconnected"}
  {"event": "input", "index": 9, "status": 1, "action": "..."}
  {"event": "voice-cmd", "cmd": "toggle"}  a dial input bound to voice:toggle / voice:submit / voice:cancel,
                                           or "press" / "release" of the voice talk button
  {"event": "voice-settings", "voice": {"enabled": true, "wake_word": ..., "submit_word": ...}}
  {"event": "haptics", "value": 128}       haptic strength 0..255 on the device
  {"event": "front", "app": "com.apple.Terminal", "name": "Terminal"}   another app came to the front
  {"event": "recorded", "combo": "cmd+tab", "keycode": 48}   a key pressed while recording (combo null if unsendable)
  {"event": "accessibility", "trusted": false}
  {"event": "error", "message": "..."}
stdin: one JSON command per line
  {"cmd": "layer", "index": 1}           switch layer
  {"cmd": "save", "config": {...}}       validate, write and apply a config
  {"cmd": "reload"}                      re-read the config file
  {"cmd": "haptics", "value": 128}       set haptic strength now and remember it
  {"cmd": "voice", "settings": {"enabled": true}}   change voice input settings now and remember them
  {"cmd": "record", "on": true}          swallow every key press system-wide and report it as "recorded",
                                         so shortcuts macOS keeps from apps (cmd+tab, ctrl+left) can be recorded
The daemon exits when stdin closes.
"""
import argparse
import copy
import json
import os
import queue
import sys
import threading

from claude_dial import (BINDINGS, KEYCODES, MEDIA_KEYS, MODIFIERS, TARGET_APPS, VOICE_ACTIONS, _cg, app_name, bad_bindings,
                         combo_for, frontmost_app, handle_event, press)
from dial_tui import INPUT_NAMES
from keytap import KeyTap

CONFIG_PATH = os.path.expanduser("~/Library/Application Support/ulanzi-dial/bindings.json")

# wake: listen for the wake phrase all the time. talk_button: hold to dictate, tap to start or stop listening.
# wake_button: turns wake on and off. Buttons are dial input indexes, or None.
DEFAULT_VOICE = {"enabled": False, "wake": True, "wake_word": "hey claude", "submit_word": "submit",
                 "talk_button": None, "wake_button": None}

DEFAULT_CONFIG = {
    "layer_button": 8,
    "haptics": None,
    "voice": DEFAULT_VOICE,
    "default": {"bindings": {}},  # used by every layer for the inputs it leaves unbound  # None: leave the dial's own setting alone
    "layers": [
        {"name": "Claude Code", "apps": sorted(TARGET_APPS), "auto": False,
         "bindings": {i: k for i, k in BINDINGS.items() if i != 8}},
        {"name": "Navigate", "apps": None, "auto": False, "bindings": {
            9: "left", 10: "right", 7: "space", 1: "cmd+z", 2: "cmd+shift+z",
            3: "cmd+c", 4: "cmd+v", 5: "cmd+s", 6: "esc"}},
    ],
}


def parse_bindings(raw):
    """JSON bindings -> {input index: spec}, without blanks."""
    return {int(i): str(spec).strip() for i, spec in (raw or {}).items() if str(spec).strip()}


def parse_voice(raw):
    """Voice input settings with defaults filled in."""
    voice = {**DEFAULT_VOICE, **(raw or {})}
    button = lambda b: None if b is None or b == "" else int(b)  # noqa: E731
    return {"enabled": bool(voice["enabled"]), "wake": bool(voice["wake"]),
            "wake_word": str(voice["wake_word"]).strip() or DEFAULT_VOICE["wake_word"],
            "submit_word": str(voice["submit_word"]).strip() or DEFAULT_VOICE["submit_word"],
            "talk_button": button(voice["talk_button"]), "wake_button": button(voice["wake_button"])}


def validate(config):
    """Normalise a config (JSON string keys -> ints) and return (config, errors)."""
    errors = []
    try:
        layers = config["layers"]
        assert isinstance(layers, list) and layers, "needs at least one layer"
        out = {"layer_button": config.get("layer_button"), "haptics": config.get("haptics"), "layers": []}
        out["default"] = {"bindings": parse_bindings((config.get("default") or {}).get("bindings"))}
        errors += [f"Default: can't send '{c}'" for c in bad_bindings(out["default"]["bindings"])]
        if out["layer_button"] is not None:
            out["layer_button"] = int(out["layer_button"])
        if out["haptics"] is not None:
            out["haptics"] = int(out["haptics"])
            assert 0 <= out["haptics"] <= 255, "haptics must be 0..255"
        out["voice"] = parse_voice(config.get("voice"))
        for n, layer in enumerate(layers):
            bindings = parse_bindings(layer.get("bindings"))
            apps = layer.get("apps")
            out["layers"].append({"name": str(layer.get("name") or f"Layer {n + 1}"),
                                  "apps": list(apps) if apps else None, "auto": bool(layer.get("auto")),
                                  "bindings": bindings})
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

    def __init__(self, path, send=press, frontmost=frontmost_app, emit=None, ignore_apps=(), dial=None, tap=KeyTap,
                 app_name=app_name):
        self.path, self.send, self.frontmost, self.dial, self.app_name = path, send, frontmost, dial, app_name
        self.make_tap, self.tap = tap, None  # tap(on_key) -> object with stop(); live while recording
        self.emit = emit or (lambda event: print(json.dumps(event), flush=True))
        self.ignore_apps = set(ignore_apps)  # never type into these (e.g. the settings app itself)
        self.layer = 0
        self.front = None  # frontmost app at the last follow_front()
        self.auto_return = None  # layer to go back to when the auto-selected one's apps leave the front
        self.haptics = None  # strength last reported by / written to the device
        self.config, self.errors = load_config(path)
        if self.config is None:
            self.config = copy.deepcopy(DEFAULT_CONFIG)

    @property
    def current(self):
        return self.config["layers"][self.layer]

    def announce(self):
        self.emit({"event": "config", "path": self.path, "config": self.config, "errors": self.errors,
                   "keys": [*KEYCODES, *MEDIA_KEYS], "modifiers": list(MODIFIERS), "actions": list(VOICE_ACTIONS),
                   "inputs": {str(i): n for i, n in INPUT_NAMES.items()},
                   "presets": {"Terminals & editors": sorted(TARGET_APPS)}})
        self.emit({"event": "layer", "index": self.layer, "name": self.current["name"]})

    def set_layer(self, index):
        if 0 <= index < len(self.config["layers"]):
            self.layer = index
            self.auto_return = None  # a manual choice sticks; follow_front sets it after auto switches
            self.emit({"event": "layer", "index": index, "name": self.current["name"]})

    def follow_front(self):
        """When another app comes to the front, make the first auto layer listing it active, unless
        the active layer already lists it; when the app isn't listed, go back to the layer that was
        active before the auto switch. Only on change, so the layer button still works."""
        app = self.frontmost()
        if app == self.front:
            return
        self.front = app
        if app is None or app in self.ignore_apps:
            return
        self.emit({"event": "front", "app": app, "name": self.app_name(app) or app})
        matches = [i for i, l in enumerate(self.config["layers"]) if l.get("auto") and app in (l["apps"] or ())]
        back = self.auto_return
        if matches and self.layer not in matches:
            before = self.layer if back is None else back  # from auto layer to auto layer: keep the original
            self.set_layer(matches[0])
            self.auto_return = before
        elif not matches and back is not None:
            self.set_layer(back)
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
            config["voice"] = self.config["voice"]  # likewise the voice command
            self.write(config)
        self.apply(config, errors)

    @property
    def bindings(self):
        """The active layer's bindings, falling back to the default ones."""
        return {**self.config["default"]["bindings"], **self.current["bindings"]}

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

    def set_voice(self, settings):
        """Change voice input settings right away (the app restarts voice input) and remember them."""
        self.config["voice"] = parse_voice({**self.config["voice"], **settings})
        self.write(self.config)
        self.emit({"event": "voice-settings", "voice": self.config["voice"]})

    def on_connect(self):
        """The dial forgets its haptic strength: re-apply ours, or ask what it has if we have none."""
        self.emit({"event": "connected"})
        if self.config.get("haptics") is not None:
            self.set_haptics(self.config["haptics"])
        elif self.device:
            self.dial.call("getDeviceMotorStrength", self.device)  # answered via on_message

    def record(self, on):
        if on and not self.tap:
            try:
                self.tap = self.make_tap(self.on_key)
            except OSError as e:
                self.emit({"event": "error", "message": f"{e}; shortcuts like cmd+tab can't be recorded"})
        elif not on and self.tap:
            self.tap.stop()
            self.tap = None

    def on_key(self, keycode, flags):
        self.emit({"event": "recorded", "combo": combo_for(keycode, flags), "keycode": keycode})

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
        elif kind == "voice":
            self.set_voice(cmd.get("settings") or {})
        elif kind == "record":
            self.record(bool(cmd.get("on")))
        else:
            self.emit({"event": "error", "message": f"unknown command {kind!r}"})

    def dispatch(self, combo):
        """Send a key combo, or hand a voice action to the app (which runs voice input)."""
        if combo.lower() in VOICE_ACTIONS:
            self.emit({"event": "voice-cmd", "cmd": combo.lower().split(":")[1]})
        else:
            self.send(combo)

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
        voice = self.config["voice"]
        if voice["enabled"] and index == voice["talk_button"]:
            if status in (0, 1):
                self.emit({"event": "voice-cmd", "cmd": "press" if status == 1 else "release"})
            action = "talk"
        elif voice["enabled"] and index == voice["wake_button"]:
            if status == 1:
                self.set_voice({"wake": not voice["wake"]})
            action = f"wake phrase {'on' if self.config['voice']['wake'] else 'off'}"
        elif index == self.config["layer_button"]:
            if status == 1:
                self.set_layer((self.layer + 1) % len(self.config["layers"]))
            action = "next layer"
        elif self.frontmost() in self.ignore_apps:
            action = None
        else:
            apps = self.current["apps"]
            action = handle_event(msg, send=self.dispatch, frontmost=self.frontmost,
                                  bindings=self.bindings, targets=set(apps) if apps else None)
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
        daemon.follow_front()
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
