import unittest

from claude_dial import BINDINGS, bad_bindings, handle_event
from tests.fakes import FakeClaudePrompt

TERMINAL = "com.apple.Terminal"


def key(index, status=1):
    return {"type": "deviceKeyEvent", "index": index, "status": status}


class BindingsTest(unittest.TestCase):
    def test_default_bindings_are_all_sendable(self):
        self.assertEqual(bad_bindings(BINDINGS), [])

    def test_bad_bindings_are_reported(self):
        self.assertEqual(bad_bindings({1: "hyper+a", 2: "esc nope", 3: "shift+tab"}), ["hyper+a", "nope"])


class HandleEventTest(unittest.TestCase):
    """Dial events go through the default bindings into a fake Claude Code prompt."""

    def setUp(self):
        self.prompt = FakeClaudePrompt()

    def dial(self, *msgs, app=TERMINAL, bindings=None, targets=(TERMINAL,)):
        lines = [handle_event(m, send=self.prompt.send, frontmost=lambda: app,
                              bindings=bindings, targets=targets) for m in msgs]
        return lines[-1]

    def test_turn_and_press_picks_an_option(self):
        self.dial(key(10), key(10), key(7))  # right, right, press
        self.assertEqual((self.prompt.selected, self.prompt.chosen), (3, 3))

    def test_turning_stops_at_the_ends(self):
        self.dial(key(9), key(9), key(7))  # left past the top
        self.assertEqual(self.prompt.chosen, 1)

    def test_permission_buttons_choose_directly(self):
        self.dial(key(6))
        self.assertEqual(self.prompt.chosen, 3)  # button 6 = "no"
        self.dial(key(3))
        self.assertEqual(self.prompt.chosen, 1)  # button 3 = "yes"

    def test_mode_and_transcript_buttons(self):
        self.dial(key(2), key(2), key(8))
        self.assertEqual((self.prompt.mode, self.prompt.transcript), (2, True))

    def test_chained_keys_all_apply(self):
        self.dial(key(5))  # "esc esc"
        self.assertEqual(self.prompt.interrupts, 2)

    def test_release_and_other_messages_change_nothing(self):
        self.assertIsNone(self.dial(key(7, status=0), {"type": "deviceBattery", "battery": 90}))
        self.assertEqual(self.prompt, FakeClaudePrompt())

    def test_unbound_input_changes_nothing(self):
        self.assertIn("unbound input 42", self.dial(key(42)))
        self.assertEqual(self.prompt, FakeClaudePrompt())

    def test_non_target_app_changes_nothing(self):
        self.assertIn("skip", self.dial(key(7), app="com.apple.Safari"))
        self.assertEqual(self.prompt, FakeClaudePrompt())

    def test_no_target_filter_allows_any_app(self):
        self.dial(key(7), app="com.apple.Safari", targets=None)
        self.assertEqual(self.prompt.chosen, 1)


if __name__ == "__main__":
    unittest.main()
