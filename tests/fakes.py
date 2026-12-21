"""Stateful stand-ins for the dial SDK and for Claude Code, so tests can assert on state."""
import json
from dataclasses import dataclass, field

from ulanzi import Dial

DEVICE = "dev"


class FakeFunction:
    def __init__(self, impl):
        self.impl = impl
        self.restype = None  # Dial.call sets this, like on a ctypes function

    def __call__(self, *args):
        return self.impl(*args)


class FakeSDK:
    """Holds device settings and answers getDeviceX/setDeviceX the way the real SDK does:
    getters return a bool and deliver the value as a JSON message, setters change the
    setting and send an ack. Only settings passed in exist."""

    REPLY_TYPES = {"ChargingStatus": "deviceCharging"}  # replies that don't match the getter name

    def __init__(self, dial, device=DEVICE, **settings):
        self.__dict__.update(dial=dial, device=device, settings=settings)

    def __getattr__(self, name):
        for prefix, impl in (("getDevice", self._get), ("setDevice", self._set)):
            what = name[len(prefix):]
            if name.startswith(prefix) and what in self.settings:
                return FakeFunction(lambda dev, *args, what=what, impl=impl: impl(what, dev, *args))
        raise AttributeError(name)

    def _reply(self, what, access, dev):
        value = self.settings[what]
        body = dict(value) if isinstance(value, dict) else {"value": value}
        body.update(type=self.REPLY_TYPES.get(what, "device" + what), access=access)
        self.dial._message(dev, json.dumps(body).encode())

    def _get(self, what, dev):
        if dev.decode() != self.device:
            return False
        self._reply(what, 1, dev)
        return True

    def _set(self, what, dev, value):
        if dev.decode() != self.device:
            return False
        self.settings[what] = value
        self._reply(what, 0, dev)
        return True


def fake_dial(**settings):
    """A real Dial wired to a FakeSDK instead of the vendor dylib."""
    d = Dial.__new__(Dial)
    d.lib = FakeSDK(d, **settings)
    d.devices, d.messages, d.on_message = [DEVICE], [], None
    d.pump = lambda seconds: None
    return d


@dataclass
class FakeClaudePrompt:
    """A Claude Code permission prompt plus the bits of UI the default bindings touch."""
    options: int = 3
    selected: int = 1        # highlighted option, 1-based
    chosen: int = None       # option confirmed with enter or a digit
    interrupts: int = 0      # esc presses
    mode: int = 0            # permission mode, cycled by shift+tab
    transcript: bool = False

    def send(self, combo):
        if combo == "up":
            self.selected = max(1, self.selected - 1)
        elif combo == "down":
            self.selected = min(self.options, self.selected + 1)
        elif combo == "enter":
            self.chosen = self.selected
        elif combo.isdigit() and 1 <= int(combo) <= self.options:
            self.chosen = int(combo)
        elif combo == "esc":
            self.interrupts += 1
        elif combo == "shift+tab":
            self.mode = (self.mode + 1) % 3
        elif combo == "ctrl+o":
            self.transcript = not self.transcript


class FakeKeyboard:
    """The system keyboard with event taps: a key goes to the live taps if there are any (they
    swallow it), else to the frontmost app. Pass .tap as Daemon(tap=...); refuse=True acts like
    macOS without Accessibility permission."""

    def __init__(self, refuse=False):
        self.refuse, self.taps, self.app_got = refuse, [], []

    def tap(self, on_key):
        if self.refuse:
            raise OSError("can't create a keyboard event tap")
        keyboard = self

        class Tap:
            def stop(self):
                keyboard.taps.remove(self)

        t = Tap()
        t.on_key = on_key
        self.taps.append(t)
        return t

    def type(self, keycode, flags=0):
        if not self.taps:
            self.app_got.append((keycode, flags))
        for t in self.taps:
            t.on_key(keycode, flags)


@dataclass
class FakeTextPrompt:
    """Claude Code's text prompt as voice input types into it. front=False means another app is in
    front, where nothing may be typed."""
    text: str = ""
    sent: list = field(default_factory=list)  # prompts submitted with Enter
    front: bool = True

    def ready(self):
        return self.front

    def type_text(self, s):
        assert self.front, "typed into the wrong app"
        self.text += s

    def backspace(self, n):
        assert self.front, "typed into the wrong app"
        self.text = self.text[:len(self.text) - n]

    def enter(self):
        assert self.front, "typed into the wrong app"
        self.sent.append(self.text)
        self.text = ""
