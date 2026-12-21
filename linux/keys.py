"""Send key combos on Linux through a uinput virtual keyboard (works on X11 and Wayland).

Bindings use the same syntax as the macOS app: "esc", "ctrl+shift+z", "esc esc" (a sequence), and media keys
("playpause", "volumeup"...). "cmd" is the Super/Meta key here. Needs write access to /dev/uinput
(see README: a udev rule, or the input group).
"""
import fcntl
import os
import struct
import time

# Linux input event codes (linux/input-event-codes.h)
KEYCODES = {
    "esc": 1, "backspace": 14, "tab": 15, "enter": 28, "space": 57, "delete": 111,
    "home": 102, "up": 103, "pageup": 104, "left": 105, "right": 106, "end": 107, "down": 108, "pagedown": 109,
    "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11,
    "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22, "i": 23, "o": 24, "p": 25,
    "a": 30, "s": 31, "d": 32, "f": 33, "g": 34, "h": 35, "j": 36, "k": 37, "l": 38,
    "z": 44, "x": 45, "c": 46, "v": 47, "b": 48, "n": 49, "m": 50,
    "-": 12, "=": 13, "[": 26, "]": 27, ";": 39, "'": 40, "`": 41, "\\": 43, ",": 51, ".": 52, "/": 53,
    "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68,
    "f11": 87, "f12": 88,
}
MEDIA_KEYS = {"mute": 113, "volumedown": 114, "volumeup": 115, "nexttrack": 163, "playpause": 164,
              "prevtrack": 165, "brightnessdown": 224, "brightnessup": 225}
MODIFIERS = {"ctrl": 29, "shift": 42, "alt": 56, "cmd": 125, "super": 125}

EV_SYN, EV_KEY, SYN_REPORT = 0, 1, 0
UI_SET_EVBIT, UI_SET_KEYBIT = 0x40045564, 0x40045565  # _IOW('U', 100/101, int)
UI_DEV_SETUP = 0x405C5503  # _IOW('U', 3, struct uinput_setup), 92 bytes
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
BUS_VIRTUAL = 6
DEVICE_NAME = "Ulanzi Dial keys"


def parse(spec):
    """'ctrl+c esc' -> [[29, 46], [1]]: per combo, modifier codes then the key. Raises KeyError."""
    combos = []
    for combo in spec.lower().split():
        *mods, key = combo.split("+")
        combos.append([MODIFIERS[m] for m in mods] + [KEYCODES.get(key) or MEDIA_KEYS[key]])
    return combos


def bad(spec):
    """True if spec can't be sent."""
    try:
        parse(spec)
        return False
    except (KeyError, ValueError):
        return True


def events(spec):
    """(code, value) key events that type spec: each combo's keys down in order, then up in reverse."""
    out = []
    for codes in parse(spec):
        out += [(code, 1) for code in codes] + [(code, 0) for code in reversed(codes)]
    return out


class Keyboard:
    """A uinput virtual keyboard. press(spec) types a binding."""

    def __init__(self, path="/dev/uinput"):
        self.fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        for code in {*KEYCODES.values(), *MEDIA_KEYS.values(), *MODIFIERS.values()}:
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
        setup = struct.pack("HHHH80sI", BUS_VIRTUAL, 0xFFF1, 0x82, 1, DEVICE_NAME.encode(), 0)
        fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        time.sleep(0.1)  # give udev and the desktop a moment to pick up the new device

    def emit(self, kind, code, value):
        # struct input_event: a struct timeval (two native longs; the kernel fills it in), type, code, value
        os.write(self.fd, struct.pack("llHHi", 0, 0, kind, code, value))

    def press(self, spec):
        for code, value in events(spec):
            self.emit(EV_KEY, code, value)
            self.emit(EV_SYN, SYN_REPORT, 0)
            time.sleep(0.005)

    def close(self):
        fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        os.close(self.fd)
