import unittest

import dial
import protocol as P

# Notifications recorded from a real D100H (with Ulanzi's SDK connected)
RECORDED = {
    "button 1 down": "8e8f5e16ec67281e 3890c499a360aaad 00000000",
    "button 1 up": "028db36602 24d0c7 3890c499a360aaad 00000000",
    "knob press": "838cc9ca145c72ed 3890c499a360aaad 00000000",
    "knob left": "b06be536dbe92e9d 3890c499a360aaad 00000000",
    "knob right": "3edd5f9e876af42c 3890c499a360aaad 00000000",
    "battery": "a021b8c4212b1a95 3890c499a360aaad 00000000",
    "heartbeat reply": "21f45eb71c3587ab 3890c499a360aaad 00000000",
}


def recorded(name):
    return bytes.fromhex(RECORDED[name].replace(" ", ""))


class FakeDial:
    """The dial's end: answers each heartbeat, like the real one."""

    def __init__(self):
        self.heartbeats, self.received = 0, []

    def write(self, data):
        """Handle one packet the host wrote; returns the notifications the dial sends back."""
        assert len(data) == dial.PACKET
        msg = P.decrypt(data)
        self.received.append(msg)
        if msg[:5] == P.HEARTBEAT[:5]:
            self.heartbeats += 1
            return [recorded("heartbeat reply")]
        return []


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.session = dial.Session(clock=lambda: self.now)
        self.dial = FakeDial()

    def pump(self, seconds=0.0):
        """Advance time, write what's due, and return the events from the dial's answers."""
        self.now += seconds
        events = []
        for data in self.session.due():
            for reply in self.dial.write(data):
                events += self.session.receive(reply)
        return events

    def test_recorded_inputs(self):
        events = {name: self.session.receive(recorded(name)) for name in RECORDED}
        self.assertEqual(events["button 1 down"], [{"type": "key", "index": 1, "status": 1}])
        self.assertEqual(events["button 1 up"], [{"type": "key", "index": 1, "status": 0}])
        self.assertEqual(events["knob press"], [{"type": "key", "index": 7, "status": 1}])
        self.assertEqual(events["knob left"], [{"type": "key", "index": 9, "status": 1}])
        self.assertEqual(events["knob right"], [{"type": "key", "index": 10, "status": 1}])
        self.assertEqual(events["battery"], [{"type": "battery", "level": 90, "charging": False}])

    def test_a_heartbeat_every_second(self):
        self.assertEqual(self.pump(), [{"type": "connected"}])  # on the dial's first answer
        self.pump(0.5)  # not yet
        self.assertEqual(self.pump(0.5), [])
        self.assertEqual(self.dial.heartbeats, 2)

    def test_queued_messages_are_written(self):
        self.pump()
        self.session.send(P.set_haptics(77))
        self.pump()
        self.assertIn(P.set_haptics(77)[:20], [m[:20] for m in self.dial.received])


class FindAddressTest(unittest.TestCase):
    def test_reads_bluetoothctl(self):
        out = "Device 11:22:33:44:55:66 Keyboard\nDevice AA:BB:CC:DD:EE:FF Ulanzi Dial\n"
        run = dial.subprocess.run
        dial.subprocess.run = lambda *a, **k: type("R", (), {"stdout": out})()
        try:
            self.assertEqual(dial.find_address(), "AA:BB:CC:DD:EE:FF")
        finally:
            dial.subprocess.run = run
