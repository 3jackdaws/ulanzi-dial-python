import unittest

import protocol as P

# The encrypted first 16 bytes of each request, computed from the SDK's own routines by re-implementing
# them separately from this module.
VECTORS = {
    "battery": (P.GET_BATTERY, "189309dbea8fc528 3890c499a360aaad"),
    "get haptics": (P.GET_HAPTICS, "eb5624ed9b6a0643 3890c499a360aaad"),
    "set haptics 128": (P.set_haptics(128), "9369db12ecd354cf 3890c499a360aaad"),
    "heartbeat": (P.HEARTBEAT, "24569ef228e145a1 3890c499a360aaad"),
    "auth": (P.auth_request(0x12345678), "65bc76f2f0164954 192cc3926a9c08d3"),
}


class MessageTest(unittest.TestCase):
    def test_requests(self):
        self.assertEqual(P.set_haptics(128)[:6], bytes.fromhex("0106400480 00".replace(" ", "")))
        self.assertEqual(P.auth_request(0x12345678)[:9], bytes.fromhex("0602050108 78563412".replace(" ", "")))
        self.assertEqual(len(P.HEARTBEAT), 64)

    def test_encryption_matches_the_sdk(self):
        for name, (msg, want) in VECTORS.items():
            with self.subTest(name):
                self.assertEqual(P.encrypt(msg)[:16].hex(), want.replace(" ", ""))
                self.assertEqual(P.decrypt(P.encrypt(msg)), msg)


class ParseTest(unittest.TestCase):
    def test_key_events(self):
        self.assertEqual(P.parse(P.message(0x0B, 0x10, 3, 1, 3)), [{"type": "key", "index": 3, "status": 1}])

    def test_wheel_events_are_signed_steps(self):
        msg = P.message(0x0B, 0x1E, payload=bytes([1, 0xFF, 0, 0, 0, 0, 0, 0]))
        self.assertEqual(P.parse(msg), [{"type": "wheel", "steps": 1}, {"type": "wheel", "steps": -1}])

    def test_replies(self):
        self.assertEqual(P.parse(P.message(0x01, 0x06, 0x40, 0x11, 200)), [{"type": "haptics", "value": 200}])
        self.assertEqual(P.parse(P.message(0x01, 0x06, 0x40, 0x01, 200)), [])  # our own request echoed: no
        self.assertEqual(P.parse(P.message(0x01, 0x06, 0x40, 0x10)), [])  # a write ack

    def test_auth(self):
        self.assertTrue(P.auth_ok(P.auth_reply(0xDEADBEEF, index=7), 0xDEADBEEF))
        self.assertFalse(P.auth_ok(P.auth_reply(0xDEADBEEF, index=7), 0xDEADBEEE))

    def test_decode_accepts_plain_and_encrypted(self):
        key = P.message(0x0B, 0x10, 2, 0, 2)
        self.assertEqual(P.decode(key), (key, False))
        self.assertEqual(P.decode(P.encrypt(key)), (key, True))
        self.assertEqual(P.decode(P.encrypt(P.auth_reply(5)))[1], True)
