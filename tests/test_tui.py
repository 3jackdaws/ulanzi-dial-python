import unittest

import dial_tui
from dial_tui import State, adjust_haptics, fmt_motor, fmt_status


class FakeDial:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def call(self, name, *args):
        self.calls.append((name, *args))
        return self.ok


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
    def state(self, value):
        st = State()
        st.connected = "dev"
        st.status["deviceMotorStrength"] = {"type": "deviceMotorStrength", "value": value}
        return st

    def test_step_up_and_down(self):
        dial, st = FakeDial(), self.state(128)
        adjust_haptics(dial, st, dial_tui.HAPTIC_STEP)
        self.assertEqual(dial.calls[-1], ("setDeviceMotorStrength", "dev", 128 + dial_tui.HAPTIC_STEP))
        self.assertEqual(st.status["deviceMotorStrength"]["value"], 128 + dial_tui.HAPTIC_STEP)

    def test_clamped_to_range(self):
        dial, st = FakeDial(), self.state(250)
        adjust_haptics(dial, st, 16)
        self.assertEqual(st.status["deviceMotorStrength"]["value"], 255)
        st = self.state(5)
        adjust_haptics(dial, st, -16)
        self.assertEqual(st.status["deviceMotorStrength"]["value"], 0)

    def test_no_write_at_limit(self):
        dial = FakeDial()
        adjust_haptics(dial, self.state(255), 16)
        self.assertEqual(dial.calls, [])

    def test_no_write_before_strength_is_known(self):
        dial, st = FakeDial(), State()
        st.connected = "dev"
        adjust_haptics(dial, st, 16)
        self.assertEqual(dial.calls, [])

    def test_failed_write_keeps_old_value(self):
        dial, st = FakeDial(ok=False), self.state(128)
        adjust_haptics(dial, st, 16)
        self.assertEqual(st.status["deviceMotorStrength"]["value"], 128)


if __name__ == "__main__":
    unittest.main()
