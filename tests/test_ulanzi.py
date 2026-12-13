import json
import unittest
from types import SimpleNamespace

import ulanzi
from ulanzi import Dial, _fn_name, _parse


class FakeFn:
    """Stands in for a ctypes function: records calls, optionally emits a reply."""

    def __init__(self, dial=None, reply=None, ret=True):
        self.dial, self.reply, self.ret, self.calls = dial, reply, ret, []
        self.restype = None

    def __call__(self, *args):
        self.calls.append(args)
        if self.reply is not None:
            self.dial._message(b"dev", json.dumps(self.reply).encode())
        return self.ret


def bare_dial(**fns):
    """A Dial with a fake library, without loading the real SDK."""
    d = Dial.__new__(Dial)
    d.lib = SimpleNamespace(**fns)
    d.devices, d.messages, d.on_message = ["dev"], [], None
    d.pump = lambda seconds: None
    return d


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


class MessageTest(unittest.TestCase):
    def test_json_message_is_parsed_and_forwarded(self):
        d = bare_dial()
        seen = []
        d.on_message = lambda dev, msg: seen.append((dev, msg))
        d._message(b"dev", b'{"type": "deviceKeyEvent", "index": 9, "status": 1}')
        self.assertEqual(seen, [("dev", {"type": "deviceKeyEvent", "index": 9, "status": 1})])

    def test_non_json_message_is_wrapped(self):
        d = bare_dial()
        d._message(b"dev", b"not json")
        self.assertEqual(d.messages, [{"type": "raw", "data": "not json"}])

    def test_connect_and_disconnect(self):
        d = bare_dial()
        d.devices = []
        d._connected(b"abc", 1)
        self.assertEqual(d.devices, ["abc"])
        d._disconnected(b"abc", 1)
        self.assertEqual(d.devices, [])
        self.assertEqual(d.messages[-1], {"type": "disconnected"})


class GetSetTest(unittest.TestCase):
    def test_get_returns_matching_reply(self):
        d = bare_dial()
        reply = {"type": "deviceBattery", "battery": 90}
        d.lib.getDeviceBattery = FakeFn(d, reply)
        self.assertEqual(d.get("Battery", timeout=0.2), reply)
        self.assertEqual(d.lib.getDeviceBattery.calls, [(b"dev",)])

    def test_get_falls_back_to_differently_named_reply(self):
        d = bare_dial()
        reply = {"type": "deviceCharging", "status": 0}
        d.lib.getDeviceChargingStatus = FakeFn(d, reply)
        self.assertEqual(d.get("ChargingStatus", timeout=0.2), reply)

    def test_get_returns_none_when_call_fails(self):
        d = bare_dial(getDeviceBattery=FakeFn(ret=False))
        self.assertIsNone(d.get("Battery", timeout=0.2))

    def test_set_passes_device_and_args(self):
        fn = FakeFn()
        d = bare_dial(setDeviceMotorStrength=fn)
        self.assertTrue(d.set("MotorStrength", 128, settle=0))
        self.assertEqual(fn.calls, [(b"dev", 128)])


class LibPathTest(unittest.TestCase):
    def test_project_lib_is_a_candidate(self):
        self.assertTrue(any(p.endswith("lib/Ulanzi_Studio.dylib") for p in ulanzi.LIB_PATHS))


if __name__ == "__main__":
    unittest.main()
