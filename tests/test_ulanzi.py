import unittest
from types import SimpleNamespace

import ulanzi
from dial_tui import State
from tests.fakes import fake_dial
from ulanzi import _fn_name, _parse

BATTERY = {"battery": 90, "voltage": 4052, "charging": 0}


class ParseTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(_parse("on"), 1)
        self.assertEqual(_parse("OFF"), 0)
        self.assertEqual(_parse("true"), 1)
        self.assertEqual(_parse("12"), 12)
        self.assertEqual(_parse("0x10"), 16)
        self.assertEqual(_parse("-3"), -3)
        self.assertEqual(_parse("Battery"), "Battery")


class FnNameTest(unittest.TestCase):
    def test_prefers_device_variant(self):
        lib = SimpleNamespace(getDeviceBattery=1, getBattery=1)
        self.assertEqual(_fn_name("get", "Battery", lib), "getDeviceBattery")

    def test_falls_back_to_plain_name(self):
        lib = SimpleNamespace(getHeadphoneJackMode=1)
        self.assertEqual(_fn_name("get", "HeadphoneJackMode", lib), "getHeadphoneJackMode")

    def test_missing_exits(self):
        with self.assertRaises(SystemExit):
            _fn_name("set", "Nope", SimpleNamespace())


LIB = next((p for p in ulanzi.LIB_PATHS if p and ulanzi.os.path.exists(p)), None)


@unittest.skipUnless(LIB, "no Ulanzi_Studio.dylib (make lib)")
class SDKTest(unittest.TestCase):
    """Loads the real dylib without sdkInit, so nothing touches Bluetooth."""

    def test_functions_by_old_name(self):
        lib = ulanzi.load_sdk(LIB)
        for name in ("sdkInit", "registerDeviceMessageCallbackListener", "getDeviceBattery",
                     "setDeviceMotorStrength", "getDeviceDialMiniLedParams"):
            self.assertTrue(hasattr(lib, name), name)
        lib.getSdkVersion.restype = ulanzi.C.c_char_p
        self.assertRegex(lib.getSdkVersion().decode(), r"^\d+\.\d+\.\d+$")


class MessageTest(unittest.TestCase):
    def test_json_message_is_stored(self):
        d = fake_dial()
        d._message(b"dev", b'{"type": "deviceKeyEvent", "index": 9, "status": 1}')
        self.assertEqual(d.messages, [{"type": "deviceKeyEvent", "index": 9, "status": 1}])

    def test_messages_reach_the_listener(self):
        d, st = fake_dial(), State()
        d.on_message = st.on_message
        d._message(b"dev", b'{"type": "deviceKeyEvent", "index": 9, "status": 1}')
        self.assertEqual(st.inputs[9]["count"], 1)

    def test_non_json_message_is_wrapped(self):
        d = fake_dial()
        d._message(b"dev", b"not json")
        self.assertEqual(d.messages, [{"type": "raw", "data": "not json"}])

    def test_connect_and_disconnect(self):
        d = fake_dial()
        d.devices = []
        d._connected(b"abc", 1)
        self.assertEqual(d.devices, ["abc"])
        d._disconnected(b"abc", 1)
        self.assertEqual(d.devices, [])
        self.assertEqual(d.messages[-1], {"type": "disconnected"})


class GetSetTest(unittest.TestCase):
    def test_get_returns_device_value(self):
        d = fake_dial(Battery=BATTERY)
        self.assertEqual(d.get("Battery", timeout=0.2)["battery"], 90)

    def test_get_handles_differently_named_reply(self):
        d = fake_dial(ChargingStatus={"status": 1})
        reply = d.get("ChargingStatus", timeout=0.2)
        self.assertEqual((reply["type"], reply["status"]), ("deviceCharging", 1))

    def test_get_returns_none_for_unknown_device(self):
        d = fake_dial(Battery=BATTERY)
        d.devices = ["someone-else"]
        self.assertIsNone(d.get("Battery", timeout=0.2))

    def test_set_changes_device_setting(self):
        d = fake_dial(MotorStrength=255)
        self.assertTrue(d.set("MotorStrength", 128, settle=0))
        self.assertEqual(d.lib.settings["MotorStrength"], 128)
        self.assertEqual(d.get("MotorStrength", timeout=0.2)["value"], 128)

    def test_set_on_unknown_device_leaves_setting(self):
        d = fake_dial(MotorStrength=255)
        d.devices = ["someone-else"]
        self.assertFalse(d.set("MotorStrength", 128, settle=0))
        self.assertEqual(d.lib.settings["MotorStrength"], 255)


class LibPathTest(unittest.TestCase):
    def test_project_lib_is_a_candidate(self):
        self.assertTrue(any(p.endswith("lib/Ulanzi_Studio.dylib") for p in ulanzi.LIB_PATHS))


if __name__ == "__main__":
    unittest.main()
