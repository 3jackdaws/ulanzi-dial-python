"""The Ulanzi D100H over Bluetooth on Linux, without Ulanzi's SDK (protocol in protocol.py).

The dial is connected to the computer as a Bluetooth keyboard. Besides that, it has a GATT service (1971):
messages go to it by writing characteristic FD01 and come back as notifications on FD00, TEA-encrypted.
Like the SDK, we send a heartbeat every second; the dial answers each one. (The SDK's challenge handshake is
only for USB dongles.)

Session holds the protocol state and is tested without Bluetooth; connect() runs it over BlueZ with bleak.
"""
import asyncio
import re
import subprocess
import time

import protocol as P

SERVICE = "00001971-0000-1000-8000-00805f9b34fb"
NOTIFY = "0000fd00-0000-1000-8000-00805f9b34fb"
WRITE = "0000fd01-0000-1000-8000-00805f9b34fb"
PACKET = 20  # what the dial sends: two encrypted 8-byte blocks and 4 bytes of padding
NAME = "Ulanzi Dial"
TICK = 0.1


def packet(msg):
    """A message as written to the dial: its first PACKET bytes, encrypted."""
    return P.encrypt(msg[:PACKET].ljust(PACKET, b"\0"))


class Session:
    """The dial's protocol state: what to write when (due()), and what the dial said (receive())."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.connected = False
        self.next_beat = 0.0
        self.queued = []

    def send(self, msg):
        """Queue a message (e.g. protocol.set_haptics(...)) for the next due()."""
        self.queued.append(msg)

    def due(self):
        """Packets to write now: queued messages, and a heartbeat every second."""
        out, self.queued = [packet(m) for m in self.queued], []
        now = self.clock()
        if now >= self.next_beat:
            self.next_beat = now + 1.0
            out.append(packet(P.HEARTBEAT))
        return out

    def receive(self, data):
        """One notification from the dial -> events (see protocol.parse; plus "connected" on the first reply)."""
        msg = P.decrypt(bytes(data)).ljust(P.SIZE, b"\0")
        events = []
        if not self.connected and msg[:3] == P.HEARTBEAT[:3] and msg[3] & 0x10:
            self.connected = True
            events.append({"type": "connected"})
        for event in P.parse(msg):
            if event["type"] == "wheel":  # the D100H reports turns as keys 9/10; just in case
                events += [{"type": "key", "index": 10 if event["steps"] > 0 else 9, "status": 1}] * abs(event["steps"])
            else:
                events.append(event)
        return events


def find_address():
    """The Bluetooth address of a paired dial (from bluetoothctl), or None."""
    try:
        out = subprocess.run(["bluetoothctl", "devices"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        m = re.match(r"Device ([0-9A-F:]{17}) (.*)", line.strip())
        if m and m[2].startswith(NAME):
            return m[1]
    return None


async def connect(address, on_event):
    """Run a session with the dial at address until it disconnects. on_event(event, session) for each event."""
    from bleak import BleakClient  # noqa: PLC0415 (tests don't need bleak)

    session = Session()
    received = asyncio.Queue()
    async with BleakClient(address) as client:
        await client.start_notify(NOTIFY, lambda _, data: received.put_nowait(bytes(data)))
        while client.is_connected:
            for data in session.due():
                await client.write_gatt_char(WRITE, data, response=False)
            try:
                data = await asyncio.wait_for(received.get(), TICK)
            except asyncio.TimeoutError:
                continue
            for event in session.receive(data):
                on_event(event, session)
