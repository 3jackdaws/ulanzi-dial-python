import json
import os
import tempfile
import unittest

import ulanzi_dial
from ulanzi_dial import Layers, load_config, problems, serve


def config_file(config):
    path = os.path.join(tempfile.mkdtemp(), "bindings.json")
    with open(path, "w") as f:
        json.dump(config, f)
    return path


# A config as the macOS app writes it: apps, auto and voice settings are ignored here.
MAC_CONFIG = {
    "layer_button": 8, "haptics": 300,
    "voice": {"enabled": True, "talk_button": 3},
    "default": {"bindings": {"2": "playpause", "9": "volumedown"}},
    "layers": [
        {"name": "Claude Code", "apps": ["com.apple.Terminal"], "auto": True,
         "bindings": {"1": "esc", "9": "up", "5": "esc esc", "3": "voice:toggle", "4": " "}},
        {"name": "Navigate", "apps": None, "auto": False, "bindings": {"1": "cmd+z", "6": "hyper+k"}},
    ],
}


class ConfigTest(unittest.TestCase):
    def test_reads_the_macos_format(self):
        config = load_config(config_file(MAC_CONFIG))
        self.assertEqual(config["layers"][0], {"name": "Claude Code", "bindings": {1: "esc", 9: "up", 5: "esc esc"}})
        self.assertEqual(config["default"], {2: "playpause", 9: "volumedown"})
        self.assertEqual((config["layer_button"], config["haptics"]), (8, 255))

    def test_a_missing_file_gives_the_defaults(self):
        config = load_config("/nonexistent/bindings.json")
        self.assertEqual(config["layers"][0]["name"], "Claude Code")
        self.assertEqual(problems(config), [])

    def test_unsendable_bindings_are_reported(self):
        self.assertEqual(problems(load_config(config_file(MAC_CONFIG))), ["Navigate: can't send 'hyper+k'"])

    def test_no_layers_is_an_error(self):
        with self.assertRaises(ValueError):
            load_config(config_file({"layers": []}))


class LayersTest(unittest.TestCase):
    def setUp(self):
        self.sent, self.logged = [], []
        self.layers = Layers(load_config(config_file(MAC_CONFIG)), self.sent.append, self.logged.append)

    def test_presses_send_the_layer_binding(self):
        self.layers.on_input(9, 1)
        self.layers.on_input(5, 1)
        self.layers.on_input(5, 0)  # releases send nothing
        self.assertEqual(self.sent, ["up", "esc esc"])

    def test_inputs_a_layer_leaves_empty_use_the_default(self):
        self.layers.on_input(2, 1)
        self.assertEqual(self.sent, ["playpause"])

    def test_the_layer_button_cycles_layers(self):
        self.layers.on_input(8, 1)
        self.layers.on_input(1, 1)
        self.layers.on_input(9, 1)  # not on Navigate: the default
        self.layers.on_input(8, 1)
        self.layers.on_input(1, 1)
        self.assertEqual(self.sent, ["cmd+z", "volumedown", "esc"])
        self.assertIn("layer: Navigate", self.logged)

    def test_unsendable_and_unbound_inputs_send_nothing(self):
        self.layers.on_input(8, 1)
        self.layers.on_input(6, 1)  # hyper+k
        self.layers.on_input(3, 1)  # unbound on Navigate
        self.assertEqual(self.sent, [])
        self.assertEqual(self.layers.current["name"], "Navigate")


class ConfigPathTest(unittest.TestCase):
    def test_follows_xdg(self):
        self.assertTrue(ulanzi_dial.CONFIG_PATH.endswith(os.path.join("ulanzi-dial", "bindings.json")))


class StubDial:
    path = "/dev/hidraw0"

    def __init__(self, events):
        self.queued, self.haptics = events, []

    def events(self):
        yield from self.queued

    def set_haptics(self, value):
        self.haptics.append(value)


class ServeTest(unittest.TestCase):
    def test_keys_go_through_the_layers_and_haptics_wait_for_the_handshake(self):
        sent, logged = [], []
        layers = Layers(load_config(config_file(MAC_CONFIG)), sent.append, logged.append)
        dial = StubDial([{"type": "native", "report": 1, "data": ""}, {"type": "connected", "encrypted": False},
                         {"type": "key", "index": 1, "status": 1}, {"type": "key", "index": 1, "status": 0}])
        serve(dial, layers, haptics=90, log=logged.append)
        self.assertEqual(sent, ["esc"])
        self.assertEqual(dial.haptics, [90])

    def test_listen_only_prints(self):
        sent, logged = [], []
        layers = Layers(load_config(config_file(MAC_CONFIG)), sent.append)
        serve(StubDial([{"type": "key", "index": 1, "status": 1}]), layers, listen=True, log=logged.append)
        self.assertEqual(sent, [])
        self.assertEqual(logged, ['{"type": "key", "index": 1, "status": 1}'])
