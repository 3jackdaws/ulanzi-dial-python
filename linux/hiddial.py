"""The Ulanzi D100H over Linux hidraw, without Ulanzi's SDK (protocol in protocol.py).

Like the SDK, it answers the dial's challenge, then sends a heartbeat every second; while it does, the dial
reports its inputs to us instead of typing its own keys.
"""
import glob
import os
import random
import select
import time

import protocol as P

VID, PID = 0xFFF1, 0x0082
REPORT_OUT = 0xFB  # the vendor report the SDK writes to
VENDOR_REPORTS = (0xFB, 0xFC)
KNOB_LEFT, KNOB_RIGHT = 9, 10
TICK = 0.1


def find():
    """/dev/hidrawN of the first connected dial, or None."""
    for uevent in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
        with open(uevent) as f:
            fields = dict(line.strip().split("=", 1) for line in f if "=" in line)
        bus_vid_pid = fields.get("HID_ID", "").split(":")
        if len(bus_vid_pid) == 3 and int(bus_vid_pid[1], 16) == VID and int(bus_vid_pid[2], 16) == PID:
            return "/dev/" + uevent.split("/")[4]
    return None


class Dial:
    """A dial session on an open hidraw file descriptor. events() runs it."""

    def __init__(self, fd, path="", clock=time.monotonic):
        self.fd, self.path, self.clock = fd, path, clock
        self.encrypted = None  # unknown until the dial answers
        self.authed = False
        self.challenge = random.getrandbits(32)
        self.next_send = 0.0

    @classmethod
    def open(cls, path=None):
        path = path or find()
        return cls(os.open(path, os.O_RDWR), path) if path else None

    def close(self):
        os.close(self.fd)

    def write(self, msg):
        modes = [self.encrypted] if self.encrypted is not None else [False, True]  # try both until we know
        for encrypted in modes:
            os.write(self.fd, bytes([REPORT_OUT]) + (P.encrypt(msg) if encrypted else msg))

    def set_haptics(self, strength):
        self.write(P.set_haptics(strength))

    def tick(self):
        """Every second: the challenge until the dial has answered it, then the heartbeat."""
        now = self.clock()
        if now < self.next_send:
            return
        self.next_send = now + 1.0
        self.write(P.HEARTBEAT if self.authed else P.auth_request(self.challenge))

    def receive(self, report):
        """One hidraw report (report ID first) -> events."""
        if not report:
            raise OSError("the dial went away")
        if report[0] not in VENDOR_REPORTS:  # its plain keyboard/mouse/media reports
            return [{"type": "native", "report": report[0], "data": report[1:].hex()}]
        msg, encrypted = P.decode(report[1:])
        if P.plausible(msg):
            self.encrypted = encrypted
        events = []
        for event in P.parse(msg):
            if event["type"] == "auth":
                if not self.authed and P.auth_ok(msg, self.challenge):
                    self.authed = True
                    self.next_send = 0.0  # heartbeat straight away
                    events.append({"type": "connected", "encrypted": encrypted})
            elif event["type"] == "wheel":  # one key event per click, like the SDK reports to the macOS app
                index = KNOB_RIGHT if event["steps"] > 0 else KNOB_LEFT
                events += [{"type": "key", "index": index, "status": 1}] * abs(event["steps"])
            else:
                events.append(event)
        return events

    def events(self):
        """Run the session, yielding the dial's events. Raises OSError when the dial goes away."""
        while True:
            self.tick()
            if select.select([self.fd], [], [], TICK)[0]:
                yield from self.receive(os.read(self.fd, 1 + P.SIZE))
