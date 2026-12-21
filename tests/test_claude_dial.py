import unittest

from claude_dial import (BINDINGS, KEYCODES, MODIFIERS, _cg, bad_bindings, combo_for, handle_event, key_events,
                         media_event_fields, media_events, text_chunks)
from tests.fakes import FakeClaudePrompt

TERMINAL = "com.apple.Terminal"


def key(index, status=1):
    return {"type": "deviceKeyEvent", "index": index, "status": status}


class BindingsTest(unittest.TestCase):
    def test_default_bindings_are_all_sendable(self):
        self.assertEqual(bad_bindings(BINDINGS), [])

    def test_bad_bindings_are_reported(self):
        self.assertEqual(bad_bindings({1: "hyper+a", 2: "esc nope", 3: "shift+tab"}), ["hyper+a", "nope"])

    def test_voice_actions_are_sendable(self):
        self.assertEqual(bad_bindings({1: "voice:toggle", 2: "voice:submit esc", 3: "voice:nope"}), ["voice:nope"])


class MediaKeysTest(unittest.TestCase):
    def test_media_keys_are_sendable(self):
        self.assertEqual(bad_bindings({9: "volumedown", 10: "alt+shift+volumeup", 7: "playpause", 1: "volume"}),
                         ["volume"])

    def test_event_fields_like_the_keyboards_own(self):
        self.assertEqual(media_event_fields("playpause", True), (0xa00, 0x100a00))
        self.assertEqual(media_event_fields("shift+volumeup", False), (0xb00 | 0x20000, 0x00b00))

    def test_events_are_system_defined_down_then_up(self):  # built, not posted
        events = media_events("mute")
        try:
            self.assertEqual([_cg.CGEventGetType(e) for e in events], [14, 14])
        finally:
            for e in events:
                _cg.CFRelease(e)

    def test_media_keys_work_whatever_app_is_in_front(self):
        sent = []
        for spec in ("volumeup", "esc"):
            handle_event(key(1), send=sent.append, frontmost=lambda: "com.google.Chrome", bindings={1: spec},
                         targets={TERMINAL})
        self.assertEqual(sent, ["volumeup"])


class TextChunksTest(unittest.TestCase):
    """type_text sends text in key events of at most 20 UTF-16 units each."""

    def decode(self, chunks):
        return b"".join(u.to_bytes(2, "little") for c in chunks for u in c).decode("utf-16-le")

    def test_long_text_is_split_losslessly(self):
        text = "Refactor the login handler to use async/await — and add tests."
        chunks = text_chunks(text)
        self.assertEqual(self.decode(chunks), text)
        self.assertTrue(all(len(c) <= 20 for c in chunks))

    def test_characters_outside_the_bmp_are_never_split(self):
        chunks = text_chunks("a" * 19 + "😀b")
        self.assertEqual([len(c) for c in chunks], [19, 3])
        self.assertEqual(self.decode(chunks), "a" * 19 + "😀b")


class ComboForTest(unittest.TestCase):
    """combo_for turns a recorded key event back into the combo press() sends."""

    def test_system_shortcuts(self):
        self.assertEqual(combo_for(KEYCODES["tab"], MODIFIERS["cmd"]), "cmd+tab")
        # arrow keys also carry the numeric-pad and fn flags, which aren't modifiers
        self.assertEqual(combo_for(KEYCODES["left"], MODIFIERS["ctrl"] | 0x200000 | 0x800000), "ctrl+left")

    def test_modifiers_come_in_a_fixed_order(self):
        flags = sum(MODIFIERS.values())
        self.assertEqual(combo_for(KEYCODES["z"], flags), "cmd+ctrl+alt+shift+z")

    def test_unknown_keys_give_none(self):
        self.assertIsNone(combo_for(57, 0))  # caps lock


class KeyEventsTest(unittest.TestCase):
    """The events press() would post, built but never posted; read back as combo_for sees them."""

    def typed(self, combo):
        events = key_events(combo)
        out = [(combo_for(_cg.CGEventGetIntegerValueField(ev, 9), _cg.CGEventGetFlags(ev)),  # 9: keycode
                _cg.CGEventGetFlags(ev)) for ev in events]
        for ev in events:
            _cg.CFRelease(ev)
        return out

    def test_modifiers_are_pressed_around_the_key(self):
        cmd = MODIFIERS["cmd"]
        self.assertEqual([c for c, _ in self.typed("cmd+tab")], [None, "cmd+tab", "cmd+tab", None])
        self.assertEqual([bool(f & cmd) for _, f in self.typed("cmd+tab")], [True, True, True, False])

    def test_arrows_keep_fn_and_numeric_pad(self):
        fn_numpad = 0x800000 | 0x200000
        key_down = self.typed("ctrl+left")[1]
        self.assertEqual(key_down[0], "ctrl+left")
        self.assertEqual(key_down[1] & fn_numpad, fn_numpad)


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
