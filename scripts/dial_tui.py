#!/usr/bin/env python3
"""Live view of a Ulanzi D100H: status panel, per-input activity, and event log.

  q quit   r refresh status   c clear counters   +/- haptic strength
"""
import curses
import json
import time
from collections import deque

from ulanzi import Dial

STATUS_QUERIES = ("Version", "Battery", "SN", "DialMiniLedParams", "MotorStrength")
REFRESH_EVERY = 60  # seconds
FLASH = 0.3  # how long an input stays highlighted after an event
HAPTIC_STEP = 16  # motor strength is 0 (off) .. 255 (default)

# Known key-event indexes; unknown ones are still shown by number.
INPUT_NAMES = {9: "knob left", 10: "knob right", 7: "knob press",
               **{i: f"button {i}" for i in (1, 2, 3, 4, 5, 6, 8)}}


class State:
    def __init__(self):
        self.status = {}  # message type -> latest message
        self.inputs = {}  # index -> {"count", "status", "last"}
        self.log = deque(maxlen=200)
        self.connected = None
        self.last_refresh = 0

    def on_message(self, dev, msg):
        t = msg.get("type", "?")
        if t == "deviceKeyEvent":
            i = msg.get("index")
            inp = self.inputs.setdefault(i, {"count": 0, "status": None, "last": 0})
            inp["count"] += 1
            inp["status"] = msg.get("status")
            inp["last"] = time.time()
        elif t == "disconnected":
            self.connected = None
        else:
            self.status[t] = msg
        self.log.append((time.strftime("%H:%M:%S"), json.dumps(msg)))


def refresh_status(dial):
    if not dial.devices:
        return
    for what in STATUS_QUERIES:
        dial.call(f"getDevice{what}", dial.devices[0])
        dial.pump(0.15)


def fmt_status(s):
    v = s.get("deviceVersion", {})
    b = s.get("deviceBattery", {})
    led = s.get("deviceDialMiniLedParams", {})
    rows = [
        ("Firmware", v.get("version", "…")),
        ("Serial", s.get("deviceSN", {}).get("code", "…")),
        ("Battery", f"{b['battery']}%  {b['voltage']} mV" if b else "…"),
        ("Charging", ("yes" if b.get("charging") else "no") + (" (full)" if b.get("chargeFull") else "")
         + ("  LOW" if b.get("lowbat") else "") if b else "…"),
        ("Haptics", fmt_motor(s.get("deviceMotorStrength", {}).get("value"))),
        ("LED", "mode {currentMode}  type {workModeType}  speed {breatheSpeed}  bright {brightness}".format(**led)
         if led else "…"),
    ]
    return rows


def fmt_motor(v):
    if v is None:
        return "…"
    filled = round(v / 255 * 16)
    return f"{'█' * filled}{'░' * (16 - filled)} {v}/255" + ("  (off)" if v == 0 else "")


def adjust_haptics(dial, st, delta):
    cur = st.status.get("deviceMotorStrength", {}).get("value")
    if cur is None or not st.connected:
        return
    new = max(0, min(255, cur + delta))
    if new != cur and dial.call("setDeviceMotorStrength", st.connected, new):
        # the dial acks with a deviceMotorStrength message; show the new value right away
        st.status["deviceMotorStrength"] = {"type": "deviceMotorStrength", "value": new}


def put(win, y, x, text, attr=0):
    h, w = win.getmaxyx()
    if 0 <= y < h and x < w:
        win.addnstr(y, x, str(text), max(0, w - x - 1), attr)


def draw(scr, dial, st):
    scr.erase()
    h, w = scr.getmaxyx()
    now = time.time()
    hi = curses.color_pair(1) | curses.A_BOLD
    dim = curses.A_DIM

    dev = dial.devices[0] if dial.devices else None
    put(scr, 0, 0, " Ulanzi D100H ", curses.A_REVERSE | curses.A_BOLD)
    put(scr, 0, 15, f" {dev or 'not connected'}", curses.color_pair(2 if dev else 3))
    keys = "q quit  r refresh  c clear  +/- haptics"
    put(scr, 0, max(0, w - len(keys) - 1), keys, dim)

    y = 2
    put(scr, y, 0, "STATUS", curses.A_BOLD)
    for label, val in fmt_status(st.status):
        y += 1
        put(scr, y, 2, f"{label:<9}", dim)
        put(scr, y, 12, val)

    y += 2
    put(scr, y, 0, "INPUTS", curses.A_BOLD)
    if not st.inputs:
        put(scr, y + 1, 2, "turn or press the dial…", dim)
        y += 1
    for idx in sorted(st.inputs, key=lambda k: (k is None, k)):
        inp = st.inputs[idx]
        y += 1
        active = now - inp["last"] < FLASH
        name = INPUT_NAMES.get(idx, f"input {idx}")
        ago = f"{now - inp['last']:.1f}s ago"
        put(scr, y, 2, "●" if active else "○", hi if active else dim)
        put(scr, y, 4, f"{name:<14} idx {idx!s:<4} status {inp['status']!s:<3} count {inp['count']:<6} {ago}",
            hi if active else 0)

    y += 2
    put(scr, y, 0, "EVENTS", curses.A_BOLD)
    room = h - y - 2
    for i, (ts, line) in enumerate(list(st.log)[-room:][::-1] if room > 0 else []):
        put(scr, y + 1 + i, 2, f"{ts}  {line}", 0 if i == 0 else dim)
    scr.refresh()


def main(scr):
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_GREEN, -1)
    curses.init_pair(2, curses.COLOR_CYAN, -1)
    curses.init_pair(3, curses.COLOR_RED, -1)
    scr.nodelay(True)

    st = State()
    dial = Dial()
    dial.on_message = st.on_message

    while True:
        dial.pump(0.03)
        if dial.devices and st.connected != dial.devices[0]:
            st.connected = dial.devices[0]
            st.last_refresh = 0
        if st.connected and time.time() - st.last_refresh > REFRESH_EVERY:
            st.last_refresh = time.time()
            refresh_status(dial)

        key = scr.getch()
        if key in (ord("q"), 27):
            return
        if key == ord("r"):
            st.last_refresh = 0
        if key in (ord("+"), ord("=")):
            adjust_haptics(dial, st, HAPTIC_STEP)
        if key in (ord("-"), ord("_")):
            adjust_haptics(dial, st, -HAPTIC_STEP)
        if key == ord("c"):
            st.inputs.clear()
            st.log.clear()
        draw(scr, dial, st)


if __name__ == "__main__":
    curses.wrapper(main)
