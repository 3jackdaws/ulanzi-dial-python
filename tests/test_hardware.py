"""Tests against a real, connected D100H. Run with: make test-hw (sets ULANZI_HW=1)."""
import os
import unittest

HW = os.environ.get("ULANZI_HW") == "1"


@unittest.skipUnless(HW, "set ULANZI_HW=1 with the dial connected and Ulanzi Studio closed")
class HardwareTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ulanzi import Dial
        cls.dial = Dial()
        cls.dial.wait_connected()

    def test_version(self):
        reply = self.dial.get("Version")
        self.assertRegex(reply["version"], r"^\d+(\.\d+)+$")

    def test_battery(self):
        reply = self.dial.get("Battery")
        self.assertEqual(reply["type"], "deviceBattery")
        self.assertTrue(0 <= reply["battery"] <= 100)

    def test_led_params(self):
        reply = self.dial.get("DialMiniLedParams")
        for field in ("currentMode", "workModeType", "breatheSpeed", "brightness"):
            self.assertIn(field, reply)

    def test_motor_strength_roundtrip(self):
        original = self.dial.get("MotorStrength")["value"]
        trial = 100 if original != 100 else 101
        try:
            self.assertTrue(self.dial.set("MotorStrength", trial))
            self.assertEqual(self.dial.get("MotorStrength")["value"], trial)
        finally:
            self.dial.set("MotorStrength", original)
        self.assertEqual(self.dial.get("MotorStrength")["value"], original)


if __name__ == "__main__":
    unittest.main()
