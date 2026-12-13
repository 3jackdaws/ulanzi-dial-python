import unittest

from claude_dial import BINDINGS, bad_bindings, handle_event

TERMINAL = "com.apple.Terminal"


def key(index, status=1):
    return {"type": "deviceKeyEvent", "index": index, "status": status}


class BindingsTest(unittest.TestCase):
    def test_default_bindings_are_all_sendable(self):
        self.assertEqual(bad_bindings(BINDINGS), [])

    def test_bad_bindings_are_reported(self):
        self.assertEqual(bad_bindings({1: "hyper+a", 2: "esc nope", 3: "shift+tab"}), ["hyper+a", "nope"])


class HandleEventTest(unittest.TestCase):
    def run_event(self, msg, app=TERMINAL, bindings=None, targets=(TERMINAL,)):
        sent = []
        line = handle_event(msg, send=sent.append, frontmost=lambda: app,
                            bindings=bindings, targets=targets)
        return line, sent

    def test_knob_turns_send_arrows(self):
        self.assertEqual(self.run_event(key(9))[1], ["up"])
        self.assertEqual(self.run_event(key(10))[1], ["down"])

    def test_chained_keys_are_sent_in_order(self):
        _, sent = self.run_event(key(1), bindings={1: "esc esc"})
        self.assertEqual(sent, ["esc", "esc"])

    def test_release_and_other_messages_are_ignored(self):
        self.assertEqual(self.run_event(key(7, status=0)), (None, []))
        self.assertEqual(self.run_event({"type": "deviceBattery", "battery": 90}), (None, []))

    def test_unbound_input_sends_nothing(self):
        line, sent = self.run_event(key(42))
        self.assertEqual(sent, [])
        self.assertIn("unbound input 42", line)

    def test_non_target_app_is_skipped(self):
        line, sent = self.run_event(key(7), app="com.apple.Safari")
        self.assertEqual(sent, [])
        self.assertIn("skip", line)

    def test_no_target_filter_allows_any_app(self):
        _, sent = self.run_event(key(7), app="com.apple.Safari", targets=None)
        self.assertEqual(sent, ["enter"])


if __name__ == "__main__":
    unittest.main()
