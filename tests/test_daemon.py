import json
import os
import tempfile
import unittest

from dial_daemon import DEFAULT_CONFIG, Daemon, load_config, validate
from tests.fakes import FakeClaudePrompt, FakeKeyboard, fake_dial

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
        self.assertEqual(config["layers"][0], {"name": "Layer 1", "apps": None, "auto": False, "bindings": {7: "enter"}})

    def test_unsendable_keys_are_errors(self):
        _, errors = validate({"layers": [{"name": "X", "bindings": {"7": "hyper+q"}}]})
        self.assertEqual(errors, ["X: can't send 'hyper+q'"])

    def test_haptics_out_of_range_is_an_error(self):
        self.assertIsNone(validate({"haptics": 300, "layers": [{"bindings": {}}]})[0])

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

    def test_unbound_inputs_use_the_default_bindings(self):
        self.daemon.save({**CONFIG, "default": {"bindings": {"9": "up", "7": "3"}}})
        self.dial(10, 10, 9)  # Claude: down, down; 9 unbound there, so default "up"
        self.assertEqual(self.prompt.selected, 2)
        self.dial(7)          # the layer's own "enter" wins over the default "3"
        self.assertEqual(self.prompt.chosen, 2)

    def test_default_bindings_obey_the_layer_apps_filter(self):
        self.daemon.save({**CONFIG, "default": {"bindings": {"9": "up"}}})
        self.app = "com.apple.Safari"
        self.dial(10, 9)
        self.assertEqual(self.prompt, FakeClaudePrompt())

    def test_unsendable_default_binding_is_an_error(self):
        _, errors = validate({**CONFIG, "default": {"bindings": {"1": "hyper+q"}}})
        self.assertEqual(errors, ["Default: can't send 'hyper+q'"])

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

    def test_voice_bindings_go_to_the_app_not_the_keyboard(self):
        events = []
        daemon = Daemon(self.path, send=self.prompt.send, frontmost=lambda: self.app, emit=events.append)
        daemon.save({**CONFIG, "layers": [{"name": "Voice", "apps": [TERMINAL],
                                           "bindings": {"1": "voice:toggle", "7": "voice:submit"}}]})
        for i in (1, 7):
            daemon.on_message("dev", key(i))
        self.assertEqual([e["cmd"] for e in events if e["event"] == "voice-cmd"], ["toggle", "submit"])
        self.assertEqual(self.prompt, FakeClaudePrompt())

    def test_voice_settings_apply_at_once_with_defaults_filled_in(self):
        self.assertEqual(self.daemon.config["voice"], {"enabled": False, "wake": True, "wake_word": "hey claude",
                                                       "submit_word": "submit", "talk_button": None, "wake_button": None})
        self.daemon.command({"cmd": "voice", "settings": {"enabled": True, "wake_word": " ", "submit_word": "send it",
                                                          "talk_button": "3"}})
        self.assertEqual(self.on_disk()["voice"], {"enabled": True, "wake": True, "wake_word": "hey claude",
                                                   "submit_word": "send it", "talk_button": 3, "wake_button": None})

    def voice_buttons(self, enabled=True):
        events = []
        daemon = Daemon(self.path, send=self.prompt.send, frontmost=lambda: self.app, emit=events.append)
        daemon.command({"cmd": "voice", "settings": {"enabled": enabled, "talk_button": 3, "wake_button": 8}})
        return daemon, events

    def test_talk_button_sends_press_and_release_instead_of_its_binding(self):
        daemon, events = self.voice_buttons()
        daemon.on_message("dev", key(3, 1))
        daemon.on_message("dev", key(3, 0))
        self.assertEqual([e["cmd"] for e in events if e["event"] == "voice-cmd"], ["press", "release"])
        self.assertEqual(self.prompt, FakeClaudePrompt())  # "1" (its binding) wasn't typed

    def test_wake_button_turns_the_wake_phrase_off_and_on(self):
        daemon, events = self.voice_buttons()
        daemon.on_message("dev", key(8, 1))
        daemon.on_message("dev", key(8, 0))
        self.assertFalse(self.on_disk()["voice"]["wake"])
        self.assertEqual(events[-1], {"event": "input", "index": 8, "status": 0, "action": "wake phrase off"})
        self.assertEqual(daemon.layer, 0)  # takes over from the layer button
        daemon.on_message("dev", key(8, 1))
        self.assertEqual([e["voice"]["wake"] for e in events if e["event"] == "voice-settings"], [True, False, True])

    def test_voice_buttons_are_ordinary_while_voice_input_is_off(self):
        daemon, events = self.voice_buttons(enabled=False)
        daemon.on_message("dev", key(8, 1))
        self.assertEqual(daemon.layer, 1)
        self.assertFalse([e for e in events if e["event"] == "voice-cmd"])

    def test_saving_bindings_keeps_the_voice_settings(self):
        self.daemon.command({"cmd": "voice", "settings": {"enabled": True}})
        self.daemon.save(CONFIG)  # an editor draft from before voice was turned on
        self.assertTrue(self.on_disk()["voice"]["enabled"])

    def test_reload_picks_up_file_changes(self):
        with open(self.path, "w") as f:
            json.dump({"layers": [{"name": "Edited", "bindings": {}}]}, f)
        self.daemon.command({"cmd": "reload"})
        self.assertEqual(self.daemon.current["name"], "Edited")



class FollowFrontTest(unittest.TestCase):
    """Auto layers become active when one of their apps comes to the front."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = "com.apple.Finder"
        self.events = []
        self.daemon = Daemon(os.path.join(self.dir.name, "bindings.json"), send=lambda combo: None,
                             frontmost=lambda: self.app, emit=self.events.append, ignore_apps=["settings"],
                             app_name={TERMINAL: "Terminal"}.get)
        self.daemon.save({"layer_button": 8, "layers": [
            {"name": "Any", "apps": None, "bindings": {}},
            {"name": "Term", "apps": [TERMINAL], "auto": True, "bindings": {}},
            {"name": "Term too", "apps": [TERMINAL, "com.apple.Safari"], "auto": True, "bindings": {}},
            {"name": "Manual", "apps": ["com.apple.Notes"], "auto": False, "bindings": {}},
        ]})
        self.daemon.follow_front()

    def tearDown(self):
        self.dir.cleanup()

    def switch_to(self, app):
        self.app = app
        self.daemon.follow_front()
        return self.daemon.current["name"]

    def test_first_auto_layer_listing_the_app_wins(self):
        self.assertEqual(self.switch_to(TERMINAL), "Term")
        self.assertEqual(self.switch_to("com.apple.Safari"), "Term too")

    def test_active_layer_listing_the_app_is_kept(self):
        self.switch_to("com.apple.Safari")
        self.assertEqual(self.switch_to(TERMINAL), "Term too")

    def test_unlisted_app_brings_back_the_layer_from_before(self):
        self.daemon.set_layer(3)
        self.assertEqual(self.switch_to(TERMINAL), "Term")
        self.assertEqual(self.switch_to("com.apple.Finder"), "Manual")

    def test_settings_window_keeps_the_auto_layer(self):
        self.switch_to(TERMINAL)
        self.assertEqual(self.switch_to("settings"), "Term")
        self.assertEqual(self.switch_to("com.apple.Finder"), "Any")

    def test_auto_to_auto_returns_to_the_original_layer(self):
        self.switch_to(TERMINAL)
        self.switch_to("com.apple.Safari")  # Term -> Term too
        self.assertEqual(self.switch_to("com.apple.Notes"), "Any")  # Notes' layer isn't auto

    def test_no_auto_switch_means_nothing_to_return_to(self):
        self.daemon.set_layer(3)
        self.assertEqual(self.switch_to("com.apple.Notes"), "Manual")
        self.assertEqual(self.switch_to("com.apple.Finder"), "Manual")

    def test_front_apps_are_reported_except_ignored_ones(self):
        for app in (TERMINAL, TERMINAL, "settings", "com.apple.Notes"):
            self.switch_to(app)
        fronts = [(e["app"], e["name"]) for e in self.events if e["event"] == "front"]
        self.assertEqual(fronts, [("com.apple.Finder", "com.apple.Finder"), (TERMINAL, "Terminal"),
                                  ("com.apple.Notes", "com.apple.Notes")])

    def test_layer_button_sticks_until_the_app_changes(self):
        self.switch_to(TERMINAL)
        self.daemon.on_message("dev", key(8))  # layer button: next layer
        self.daemon.follow_front()
        self.assertEqual(self.daemon.current["name"], "Term too")
        self.daemon.on_message("dev", key(8))
        self.assertEqual(self.switch_to(TERMINAL), "Manual")  # same app: no switch
        self.assertEqual(self.switch_to("com.apple.Finder"), "Manual")
        self.assertEqual(self.switch_to(TERMINAL), "Term")


class HapticsTest(unittest.TestCase):
    """Haptic strength: lives on the device and in the config file."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "bindings.json")
        self.dial = fake_dial(MotorStrength=255)

    def tearDown(self):
        self.dir.cleanup()

    def make(self):
        daemon = Daemon(self.path, send=lambda combo: None, frontmost=lambda: TERMINAL,
                        emit=lambda e: None, dial=self.dial)
        self.dial.on_message = daemon.on_message
        return daemon

    def saved_haptics(self):
        with open(self.path) as f:
            return json.load(f)["haptics"]

    def test_set_changes_device_and_config(self):
        daemon = self.make()
        daemon.command({"cmd": "haptics", "value": 100})
        self.assertEqual((self.dial.lib.settings["MotorStrength"], daemon.haptics, self.saved_haptics()), (100, 100, 100))

    def test_set_is_clamped(self):
        daemon = self.make()
        daemon.set_haptics(400)
        self.assertEqual(self.dial.lib.settings["MotorStrength"], 255)
        daemon.set_haptics(-5)
        self.assertEqual(self.dial.lib.settings["MotorStrength"], 0)

    def test_set_while_disconnected_is_remembered_and_applied_on_connect(self):
        self.dial.devices = []
        daemon = self.make()
        daemon.set_haptics(64)
        self.assertEqual((self.dial.lib.settings["MotorStrength"], self.saved_haptics()), (255, 64))
        self.dial.devices = ["dev"]
        daemon.on_connect()
        self.assertEqual(self.dial.lib.settings["MotorStrength"], 64)

    def test_connect_restores_saved_strength_after_device_reset(self):
        self.make().set_haptics(128)
        self.dial.lib.settings["MotorStrength"] = 255  # the dial forgot
        self.make().on_connect()
        self.assertEqual(self.dial.lib.settings["MotorStrength"], 128)

    def test_connect_without_saved_strength_reads_the_device(self):
        daemon = self.make()
        daemon.on_connect()
        self.assertEqual((daemon.haptics, self.dial.lib.settings["MotorStrength"]), (255, 255))

    def test_saving_bindings_keeps_haptics(self):
        daemon = self.make()
        daemon.set_haptics(90)
        daemon.save({"haptics": 10, "layers": [{"name": "Only", "bindings": {}}]})  # stale editor copy
        self.assertEqual((daemon.config["haptics"], self.saved_haptics()), (90, 90))


class RecordTest(unittest.TestCase):
    """Recording swallows the keyboard so shortcuts macOS keeps from apps reach the editor."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.events = []
        self.keyboard = FakeKeyboard()

    def tearDown(self):
        self.dir.cleanup()

    def make(self):
        return Daemon(os.path.join(self.dir.name, "bindings.json"), send=lambda combo: None,
                      frontmost=lambda: TERMINAL, emit=self.events.append, tap=self.keyboard.tap)

    def recorded(self):
        return [e["combo"] for e in self.events if e["event"] == "recorded"]

    def test_keys_are_reported_and_swallowed_until_recording_stops(self):
        daemon = self.make()
        daemon.command({"cmd": "record", "on": True})
        self.keyboard.type(48, 0x100000)            # cmd+tab
        self.keyboard.type(123, 0x40000 | 0x800000)  # ctrl+left (with fn flag)
        self.keyboard.type(57)                      # caps lock: not sendable
        daemon.command({"cmd": "record", "on": False})
        self.keyboard.type(0)                       # a
        self.assertEqual(self.recorded(), ["cmd+tab", "ctrl+left", None])
        self.assertEqual(self.keyboard.app_got, [(0, 0)])

    def test_record_twice_keeps_one_tap(self):
        daemon = self.make()
        daemon.record(True)
        daemon.record(True)
        self.keyboard.type(0)
        self.assertEqual(self.recorded(), ["a"])

    def test_refused_tap_reports_an_error_and_leaves_keys_alone(self):
        self.keyboard.refuse = True
        daemon = self.make()
        daemon.record(True)
        self.keyboard.type(0)
        self.assertEqual([e["event"] for e in self.events], ["error"])
        self.assertEqual(self.keyboard.app_got, [(0, 0)])


if __name__ == "__main__":
    unittest.main()
