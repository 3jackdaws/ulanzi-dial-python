import os
import socket
import unittest

import hiddial
import protocol as P


class FakeDial:
    """The dial's end of a hidraw node: answers the challenge, counts heartbeats, sends inputs."""

    def __init__(self, fd, encrypted):
        self.fd, self.encrypted = fd, encrypted
        self.heartbeats, self.received = 0, []

    def send(self, msg, report=0xFB):
        os.write(self.fd, bytes([report]) + (P.encrypt(msg) if self.encrypted and report == 0xFB else msg))

    def serve(self):
        """Handle what the host has written so far."""
        while True:
            try:
                data = os.read(self.fd, 65)
            except BlockingIOError:
                return
            raw = data[1:]
            msg = P.decrypt(raw) if self.encrypted else raw
            if msg[0] not in (P.T_DEVICE, P.T_CONNECTION):  # written in the other encryption mode: garbage
                continue
            self.received.append(msg)
            if msg[:3] == bytes([P.T_CONNECTION, 0x02, 0x05]):
                c = int.from_bytes(msg[5:9], "little")
                self.send(P.auth_reply(c, index=c % 16))
            elif msg == P.HEARTBEAT:
                self.heartbeats += 1


class DialTest(unittest.TestCase):
    def session(self, encrypted):
        host, dev = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)  # keeps report boundaries, like hidraw
        self.addCleanup(host.close)
        self.addCleanup(dev.close)
        dev.setblocking(False)
        self.now = 0.0
        dial = hiddial.Dial(host.fileno(), clock=lambda: self.now)
        return dial, FakeDial(dev.fileno(), encrypted), host

    def pump(self, dial, fake, host, seconds=0.0):
        """Advance time, let the dial answer, and collect the host's events."""
        self.now += seconds
        dial.tick()
        fake.serve()
        events = []
        while True:
            try:
                events += dial.receive(host.recv(65, socket.MSG_DONTWAIT))
            except BlockingIOError:
                return events

    def test_handshake_then_heartbeats(self):
        for encrypted in (False, True):
            with self.subTest(encrypted=encrypted):
                dial, fake, host = self.session(encrypted)
                self.assertEqual(self.pump(dial, fake, host), [{"type": "connected", "encrypted": encrypted}])
                self.assertEqual(dial.encrypted, encrypted)
                self.pump(dial, fake, host)  # heartbeat straight away
                self.pump(dial, fake, host, 0.5)  # not yet
                self.pump(dial, fake, host, 0.5)
                self.assertEqual(fake.heartbeats, 2)

    def test_a_wrong_answer_is_not_accepted(self):
        dial, fake, host = self.session(False)
        dial.tick()
        fake.send(P.auth_reply(dial.challenge ^ 1))
        self.assertEqual(dial.receive(host.recv(65)), [])
        self.assertFalse(dial.authed)

    def test_inputs(self):
        dial, fake, host = self.session(True)
        self.pump(dial, fake, host)
        fake.send(P.message(0x0B, 0x10, 4, 1, 4))
        fake.send(P.message(0x0B, 0x1E, payload=bytes([0xFE])))  # two clicks left
        fake.send(bytes.fromhex("0000040000000000"), report=0x01)  # its own keyboard report
        events = self.pump(dial, fake, host)
        self.assertEqual(events, [{"type": "key", "index": 4, "status": 1},
                                  {"type": "key", "index": 9, "status": 1}, {"type": "key", "index": 9, "status": 1},
                                  {"type": "native", "report": 1, "data": "0000040000000000"}])

    def test_haptics_are_sent_in_the_dials_mode(self):
        dial, fake, host = self.session(True)
        self.pump(dial, fake, host)
        dial.set_haptics(77)
        fake.serve()
        self.assertEqual(fake.received[-1], P.set_haptics(77))

    def test_the_dial_going_away(self):
        dial, _, _ = self.session(False)
        with self.assertRaises(OSError):
            dial.receive(b"")
