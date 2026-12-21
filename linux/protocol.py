"""The dial's vendor HID protocol, worked out from Ulanzi's SDK (Kehwin "KehwinDeviceManager" 2.0.55).

Messages are 64 bytes:
  byte 0  message type (low 5 bits): 1 device settings, 6 connection, 0x0b events from the dial
  byte 1  class (low nibble), or for events the event kind
  byte 2  command
  byte 3  access flags: bit 0 = a read (reply carries a value), bit 4 = set on replies from the dial
  4..63   payload
Over Bluetooth (the D100H: GATT service 1971) messages are cut to 20 bytes and TEA-encrypted (whole 8-byte
blocks only, so the last 4 bytes stay plain). The host sends a heartbeat every second, and the dial answers it.
(The SDK also has a challenge handshake, but only for USB dongles.)
"""
import struct

SIZE = 64
TEA_KEY = struct.unpack("<4I", bytes.fromhex("cabaa5ca6d8a2abcba9e5acaca8bb89b"))
DELTA, MASK = 0x9E3779B9, 0xFFFFFFFF

T_DEVICE, T_CONNECTION, T_EVENT = 0x01, 0x06, 0x0B
EVENT_KEY, EVENT_WHEEL, EVENT_BATTERY, EVENT_POWER_ON = 0x10, 0x1E, 0x7B, 0xF0


def message(*header, payload=b""):
    """A 64-byte message from its header bytes and payload."""
    return bytes([*header, *payload]).ljust(SIZE, b"\0")


def _tea(block, decrypt):
    v0, v1 = struct.unpack("<2I", block)
    k0, k1, k2, k3 = TEA_KEY
    if decrypt:
        total = (DELTA * 32) & MASK
        for _ in range(32):
            v1 = (v1 - (((v0 << 4) + k2) ^ (v0 + total) ^ ((v0 >> 5) + k3))) & MASK
            v0 = (v0 - (((v1 << 4) + k0) ^ (v1 + total) ^ ((v1 >> 5) + k1))) & MASK
            total = (total - DELTA) & MASK
    else:
        total = 0
        for _ in range(32):
            total = (total + DELTA) & MASK
            v0 = (v0 + (((v1 << 4) + k0) ^ (v1 + total) ^ ((v1 >> 5) + k1))) & MASK
            v1 = (v1 + (((v0 << 4) + k2) ^ (v0 + total) ^ ((v0 >> 5) + k3))) & MASK
    return struct.pack("<2I", v0, v1)


def encrypt(data):
    return b"".join(_tea(data[i:i + 8], False) for i in range(0, len(data) - 7, 8)) + data[len(data) // 8 * 8:]


def decrypt(data):
    return b"".join(_tea(data[i:i + 8], True) for i in range(0, len(data) - 7, 8)) + data[len(data) // 8 * 8:]


# Requests
HEARTBEAT = message(T_CONNECTION, 0x01, 0x23, 0x00, 0x01)
GET_BATTERY = message(T_DEVICE, 0x01, 0x02, 0x01)
GET_HAPTICS = message(T_DEVICE, 0x06, 0x40, 0x01)


def set_haptics(strength):
    return message(T_DEVICE, 0x06, 0x40, 0x04, payload=bytes([max(0, min(255, strength)), 0]))


# Replies and events
def parse(msg):
    """A plain (decrypted) message from the dial -> list of event dicts (often empty).

    {"type": "key", "index", "status"}     button 1-6/8 (status 1 down, 0 up), knob press 7
    {"type": "wheel", "steps"}             knob turned: signed steps (one per click)
    {"type": "battery", "level", "charging"}
    {"type": "haptics", "value"}           reply to GET_HAPTICS
    """
    kind = msg[0] & 0x1F
    if kind == T_EVENT:
        if msg[1] == EVENT_KEY:
            return [{"type": "key", "index": msg[2], "status": msg[3]}]
        if msg[1] == EVENT_WHEEL:
            return [{"type": "wheel", "steps": s} for s in struct.unpack_from("<8b", msg, 2) if s]
        if msg[1] == EVENT_BATTERY:
            return [{"type": "battery", "level": msg[5], "charging": bool(msg[4] & 0x08)}]
        if msg[1] == EVENT_POWER_ON:
            return [{"type": "power-on"}]
        return []
    if not msg[3] & 0x10:  # not a reply
        return []
    if kind == T_DEVICE and msg[1] & 0x0F == 0x06 and msg[2] == 0x40 and msg[3] & 1:
        return [{"type": "haptics", "value": msg[4]}]
    if kind == T_DEVICE and msg[1] & 0x0F == 0x01 and msg[2] == 0x02 and msg[3] & 1:
        return [{"type": "battery", "level": struct.unpack_from("<H", msg, 6)[0], "charging": bool(msg[10])}]
    return []

