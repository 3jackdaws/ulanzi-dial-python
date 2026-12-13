import unittest

from dial_tui import HAPTIC_STEP, State, adjust_haptics, fmt_motor, fmt_status
from tests.fakes import DEVICE, fake_dial


class StateTest(unittest.TestCase):
    def test_key_events_are_counted_per_index(self):
        st = State()
        for status in (1, 0, 1):
            st.on_message("dev", {"type": "deviceKeyEvent", "index": 7, "status": status})
        st.on_message("dev", {"type": "deviceKeyEvent", "index": 9, "status": 1})
        self.assertEqual(st.inputs[7]["count"], 3)
        self.assertEqual(st.inputs[7]["status"], 1)
        self.assertEqual(st.inputs[9]["count"], 1)
        self.assertEqual(len(st.log), 4)

    def test_status_messages_are_stored_by_type(self):
        st = State()
        st.on_message("dev", {"type": "deviceBattery", "battery": 90, "voltage": 4050})
        self.assertEqual(st.status["deviceBattery"]["battery"], 90)

    def test_disconnect_clears_connection(self):
        st = State()
        st.connected = "dev"
        st.on_message("dev", {"type": "disconnected"})
        self.assertIsNone(st.connected)


class FormatTest(unittest.TestCase):
    def test_fmt_motor(self):
        self.assertEqual(fmt_motor(None), "…")
        self.assertEqual(fmt_motor(255), "█" * 16 + " 255/255")
        self.assertEqual(fmt_motor(0), "░" * 16 + " 0/255  (off)")
        self.assertIn("128/255", fmt_motor(128))

    def test_fmt_status_before_any_replies(self):
        self.assertTrue(all(val == "…" for _, val in fmt_status({})))

    def test_fmt_status_with_replies(self):
        rows = dict(fmt_status({
            "deviceVersion": {"version": "1.3.8.1"},
            "deviceBattery": {"battery": 90, "voltage": 4052, "charging": 1, "chargeFull": 0, "lowbat": 0},
            "deviceDialMiniLedParams": {"currentMode": 0, "workModeType": 1, "breatheSpeed": 0, "brightness": 5},
            "deviceMotorStrength": {"value": 0},
        }))
        self.assertEqual(rows["Firmware"], "1.3.8.1")
        self.assertEqual(rows["Battery"], "90%  4052 mV")
        self.assertEqual(rows["Charging"], "yes")
        self.assertIn("type 1", rows["LED"])
        self.assertIn("(off)", rows["Haptics"])


class HapticsTest(unittest.TestCase):
    def setup(self, value, known=True, connected=DEVICE):
        """A dial with this motor strength, and TUI state that has (or hasn't) read it."""
        dial, st = fake_dial(MotorStrength=value), State()
        st.connected = connected
        if known:
            st.status["deviceMotorStrength"] = {"type": "deviceMotorStrength", "value": value}
        return dial, st

    def strengths(self, dial, st):
        """(value on the device, value the TUI shows)"""
        return dial.lib.settings["MotorStrength"], st.status.get("deviceMotorStrength", {}).get("value")

    def test_step_up_and_down(self):
        dial, st = self.setup(128)
        adjust_haptics(dial, st, HAPTIC_STEP)
        self.assertEqual(self.strengths(dial, st), (128 + HAPTIC_STEP,) * 2)
        adjust_haptics(dial, st, -HAPTIC_STEP)
        self.assertEqual(self.strengths(dial, st), (128, 128))

    def test_clamped_to_range(self):
        dial, st = self.setup(250)
        adjust_haptics(dial, st, 16)
        self.assertEqual(self.strengths(dial, st), (255, 255))
        dial, st = self.setup(5)
        adjust_haptics(dial, st, -16)
        self.assertEqual(self.strengths(dial, st), (0, 0))

    def test_unchanged_before_strength_is_known(self):
        dial, st = self.setup(128, known=False)
        adjust_haptics(dial, st, 16)
        self.assertEqual(self.strengths(dial, st), (128, None))

    def test_failed_write_keeps_old_value(self):
        dial, st = self.setup(128, connected="someone-else")
        adjust_haptics(dial, st, 16)
        self.assertEqual(self.strengths(dial, st), (128, 128))


if __name__ == "__main__":
    unittest.main()
