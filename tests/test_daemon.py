import json
import os
import tempfile
import unittest

from dial_daemon import DEFAULT_CONFIG, Daemon, load_config, validate
from tests.fakes import FakeClaudePrompt

TERMINAL = "com.apple.Terminal"
CONFIG = {
    "layer_button": 8,
    "layers": [
        {"name": "Claude", "apps": [TERMINAL], "bindings": {"10": "down", "7": "enter"}},
        {"name": "Digits", "apps": None, "bindings": {"7": "2"}},
    ],
}


def key(index, status=1):
    return {"type": "deviceKeyEvent", "index": index, "status": status}


class ConfigTest(unittest.TestCase):
    def test_default_config_is_valid(self):
        config, errors = validate(json.loads(json.dumps(DEFAULT_CONFIG)))  # as it would be on disk
        self.assertEqual(errors, [])
        self.assertEqual(config, DEFAULT_CONFIG)

    def test_json_keys_become_ints_and_blanks_drop(self):
        config, _ = validate({"layers": [{"bindings": {"7": "enter", "1": "  "}}]})
        self.assertEqual(config["layers"][0], {"name": "Layer 1", "apps": None, "bindings": {7: "enter"}})

    def test_unsendable_keys_are_errors(self):
        _, errors = validate({"layers": [{"name": "X", "bindings": {"7": "hyper+q"}}]})
        self.assertEqual(errors, ["X: can't send 'hyper+q'"])

    def test_no_layers_is_an_error(self):
        self.assertIsNone(validate({"layers": []})[0])

    def test_missing_file_gives_defaults(self):
        self.assertEqual(load_config("/nonexistent/bindings.json"), (DEFAULT_CONFIG, []))


class DaemonTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "sub", "bindings.json")
        self.prompt = FakeClaudePrompt()
        self.app = TERMINAL
        self.daemon = self.make()
        self.daemon.save(CONFIG)

    def tearDown(self):
        self.dir.cleanup()

    def make(self, **kw):
        return Daemon(self.path, send=self.prompt.send, frontmost=lambda: self.app, emit=lambda e: None, **kw)

    def dial(self, *indexes):
        for i in indexes:
            self.daemon.on_message("dev", key(i))
            self.daemon.on_message("dev", key(i, status=0))

    def on_disk(self):
        with open(self.path) as f:
            return json.load(f)

    def test_save_writes_the_file_and_a_new_daemon_loads_it(self):
        self.assertEqual(self.on_disk()["layers"][1]["name"], "Digits")
        self.assertEqual(self.make().config, self.daemon.config)

    def test_invalid_save_keeps_file_and_config(self):
        before = self.daemon.config
        self.daemon.save({"layers": [{"bindings": {"7": "nope"}}]})
        self.assertEqual((self.daemon.config, self.on_disk()["layers"][0]["name"]), (before, "Claude"))
        self.assertTrue(self.daemon.errors)

    def test_bindings_follow_the_current_layer(self):
        self.dial(7)      # Claude layer: enter
        self.assertEqual(self.prompt.chosen, 1)
        self.dial(8)      # next layer
        self.app = "com.apple.Safari"
        self.dial(7)      # Digits layer: "2", in any app
        self.assertEqual((self.daemon.layer, self.prompt.chosen), (1, 2))

    def test_layer_button_wraps_and_sends_no_keys(self):
        self.dial(8, 8)
        self.assertEqual(self.daemon.layer, 0)
        self.assertEqual(self.prompt, FakeClaudePrompt())

    def test_layer_apps_filter(self):
        self.app = "com.apple.Safari"
        self.dial(7)  # Claude layer only types into the terminal
        self.assertIsNone(self.prompt.chosen)

    def test_ignored_app_gets_nothing(self):
        self.daemon = self.make(ignore_apps=["com.github.Electron"])
        self.daemon.set_layer(1)
        self.app = "com.github.Electron"
        self.dial(7)
        self.assertIsNone(self.prompt.chosen)

    def test_commands(self):
        self.daemon.command({"cmd": "layer", "index": 1})
        self.assertEqual(self.daemon.layer, 1)
        self.daemon.command({"cmd": "layer", "index": 5})  # out of range: ignored
        self.assertEqual(self.daemon.layer, 1)
        self.daemon.command({"cmd": "save", "config": {"layers": [{"name": "Only", "bindings": {}}]}})
        self.assertEqual((self.daemon.layer, self.daemon.current["name"]), (0, "Only"))

    def test_reload_picks_up_file_changes(self):
        with open(self.path, "w") as f:
            json.dump({"layers": [{"name": "Edited", "bindings": {}}]}, f)
        self.daemon.command({"cmd": "reload"})
        self.assertEqual(self.daemon.current["name"], "Edited")


if __name__ == "__main__":
    unittest.main()
