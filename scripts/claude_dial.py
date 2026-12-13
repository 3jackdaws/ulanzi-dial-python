#!/usr/bin/env python3
"""Drive Claude Code (or any terminal app) from the Ulanzi D100H.

Dial events become keypresses posted to the frontmost app, but only when that app is
one of TARGET_APPS so the dial can't type into a browser by accident.

Needs Accessibility permission for the app that runs this script (System Settings >
Privacy & Security > Accessibility), otherwise macOS silently drops the keys.
"""
import ctypes as C
import json
import sys
import time

from ulanzi import Dial

# dial event index -> key. Keys: name from KEYCODES, optionally prefixed "shift+", "ctrl+", "alt+", "cmd+".
# Several keys can be chained with spaces, e.g. "esc esc".
BINDINGS = {
    9: "up",          # knob left
    10: "down",       # knob right
    7: "enter",       # knob press
    1: "esc",         # interrupt Claude / back out of a menu
    2: "shift+tab",   # cycle permission mode (default / accept edits / plan)
    3: "1",           # permission prompt: yes
    4: "2",           # permission prompt: yes, don't ask again
    6: "3",           # permission prompt: no
    5: "esc esc",     # rewind / clear input
    8: "ctrl+o",      # toggle transcript view
}

# Bundle IDs that may receive keys; set to None to allow any app.
TARGET_APPS = {
    "com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty", "net.kovidgoyal.kitty",
    "com.github.wez.wezterm", "org.alacritty", "dev.warp.Warp-Stable",
    "com.microsoft.VSCode", "com.todesktop.230313mzl4w4u92",  # VS Code, Cursor
}

# macOS virtual keycodes (US layout positions)
KEYCODES = {
    "enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "delete": 117,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25, "0": 29,
    "a": 0, "b": 11, "c": 8, "d": 2, "e": 14, "f": 3, "g": 5, "h": 4, "i": 34, "j": 38, "k": 40,
    "l": 37, "m": 46, "n": 45, "o": 31, "p": 35, "q": 12, "r": 15, "s": 1, "t": 17, "u": 32,
    "v": 9, "w": 13, "x": 7, "y": 16, "z": 6,
    "-": 27, "=": 24, "[": 33, "]": 30, ";": 41, "'": 39, "\\": 42, ",": 43, ".": 47, "/": 44, "`": 50,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}
MODIFIERS = {"shift": 0x20000, "ctrl": 0x40000, "alt": 0x80000, "cmd": 0x100000}

_cg = C.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
_cg.CGEventCreateKeyboardEvent.restype = C.c_void_p
_cg.CGEventCreateKeyboardEvent.argtypes = [C.c_void_p, C.c_uint16, C.c_bool]
_cg.CGEventSetFlags.argtypes = [C.c_void_p, C.c_uint64]
_cg.CGEventPost.argtypes = [C.c_uint32, C.c_void_p]
_cg.CFRelease.argtypes = [C.c_void_p]
_cg.AXIsProcessTrusted.restype = C.c_bool

_objc = C.CDLL("/usr/lib/libobjc.A.dylib")
C.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
_objc.objc_getClass.restype = C.c_void_p
_objc.sel_registerName.restype = C.c_void_p
_msg = C.CFUNCTYPE(C.c_void_p, C.c_void_p, C.c_void_p)(("objc_msgSend", _objc))
_msg_str = C.CFUNCTYPE(C.c_char_p, C.c_void_p, C.c_void_p)(("objc_msgSend", _objc))


def frontmost_app():
    sel = _objc.sel_registerName
    ws = _msg(_objc.objc_getClass(b"NSWorkspace"), sel(b"sharedWorkspace"))
    app = _msg(ws, sel(b"frontmostApplication"))
    bid = _msg(app, sel(b"bundleIdentifier")) if app else None
    return _msg_str(bid, sel(b"UTF8String")).decode() if bid else None


def press(combo):
    *mods, key = combo.lower().split("+")
    flags = 0
    for m in mods:
        flags |= MODIFIERS[m]
    for down in (True, False):
        ev = _cg.CGEventCreateKeyboardEvent(None, KEYCODES[key], down)
        _cg.CGEventSetFlags(ev, flags)
        _cg.CGEventPost(0, ev)  # kCGHIDEventTap
        _cg.CFRelease(ev)


def bad_bindings(bindings):
    """Return the key combos in bindings that press() can't send."""
    bad = []
    for spec in bindings.values():
        for combo in spec.split():
            *mods, key = combo.lower().split("+")
            if key not in KEYCODES or any(m not in MODIFIERS for m in mods):
                bad.append(combo)
    return bad


def handle_event(msg, send=press, frontmost=frontmost_app, bindings=None, targets=TARGET_APPS):
    """Turn one dial message into keypresses. Returns a log line, or None if ignored."""
    bindings = BINDINGS if bindings is None else bindings
    if msg.get("type") != "deviceKeyEvent" or msg.get("status") != 1:
        return None  # act on press only
    spec = bindings.get(msg.get("index"))
    if not spec:
        return f"unbound input {msg.get('index')}"
    app = frontmost()
    if targets is not None and app not in targets:
        return f"skip {spec} (frontmost: {app})"
    for combo in spec.split():
        send(combo)
    return f"{time.strftime('%H:%M:%S')} {msg['index']:>2} -> {spec}"


def main():
    bad = bad_bindings(BINDINGS)
    if bad:
        sys.exit(f"bad bindings: {bad}")
    if not _cg.AXIsProcessTrusted():
        print("warning: no Accessibility permission, keys will be dropped.\n"
              "  System Settings > Privacy & Security > Accessibility > enable your terminal app",
              file=sys.stderr)

    dial = Dial()

    def on_message(dev, msg):
        line = handle_event(msg)
        if line:
            print(line, flush=True)

    dial.on_message = on_message
    dev = dial.wait_connected()
    print(f"connected to {dev}; bindings: {json.dumps(BINDINGS)}\nctrl-c to stop", flush=True)
    try:
        while True:
            dial.pump(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
