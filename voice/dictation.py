"""Voice dictation logic without the ML stack (stdlib only, so tests/ can import it).

A Dictation keeps what has been typed into the prompt in step with the transcript, correcting live
partials in place with backspaces. Commands parses a finished phrase into what it means.
"""
import re
from dataclasses import dataclass, field

# How the speech model tends to spell words that matter for wake and command phrases.
SPELLINGS = {"claude": r"claude|claud|clawed|clawd|cloud|clod|klaud|klod|clyde"}


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def phrase_regex(phrase):
    return r"\W+".join(f"(?:{SPELLINGS.get(w, re.escape(w))})" for w in words(phrase))


class Commands:
    """The wake phrase, and the commands said while dictating."""

    def __init__(self, wake_word="hey claude", submit_word="submit"):
        self.wake_re = re.compile(r"\b" + phrase_regex(wake_word) + r"\b[\s,.!?]*", re.I)
        self.submit_re = re.compile(r"[\s,]*\b" + phrase_regex(submit_word) + r"\b[\s,.!?]*$", re.I)
        self.submit_words = words(submit_word)

    def after_wake(self, text, anywhere=True):
        """The text after the wake phrase, or None if it isn't there (with anywhere=False: at the start)."""
        m = self.wake_re.search(text)
        if not m or (not anywhere and m.start() > 2):
            return None
        return text[m.end():]

    def parse(self, phrase):
        """A finished phrase -> (kind, text). kind: "cancel", "scratch", "submit" (text without the
        submit word) or "text"; spoken commands only count as a phrase of their own."""
        ws = words(phrase)
        if ws == ["cancel"]:
            return "cancel", ""
        if ws == ["scratch", "that"]:
            return "scratch", ""
        stripped = self.submit_re.sub("", phrase)
        if stripped != phrase or (ws and ws == self.submit_words):
            return "submit", stripped.strip()
        return "text", phrase


class TalkButton:
    """A dial button for talking: hold it to dictate while it's down, or tap it to start or stop listening."""

    HOLD_SEC = 0.5  # pressed at least this long: a hold, so letting go stops listening

    def __init__(self):
        self.pressed_at = None  # when a press started listening

    def press(self, listening, now):
        """-> "listen" or "stop"."""
        if listening:
            self.pressed_at = None
            return "stop"
        self.pressed_at = now
        return "listen"

    def release(self, now):
        """True if this ends a hold, so listening should stop."""
        held = self.pressed_at is not None and now - self.pressed_at >= self.HOLD_SEC
        self.pressed_at = None
        return held


@dataclass
class Dictation:
    """What we've typed into the prompt. target needs type_text(s), backspace(n), enter() and
    ready() -> bool (False while typing would go to the wrong app; nothing is typed then)."""

    target: object
    phrases: list = field(default_factory=list)  # finished phrases
    shown: str = ""  # exactly what we have typed into the prompt

    def committed(self):
        out = ""
        for p in filter(None, self.phrases):
            if out and out[-1] not in ".?!,;:" and p[0].isupper():
                out += "."  # the model often drops a phrase's final period
            out = f"{out} {p}" if out else p
        return out

    def render(self, partial=""):
        """Make the prompt show the committed phrases plus partial. False if the target isn't ready."""
        base = self.committed()
        want = f"{base} {partial}" if base and partial else base or partial
        if want == self.shown:
            return True
        if not self.target.ready():
            return False
        common = 0
        for a, b in zip(self.shown, want):
            if a != b:
                break
            common += 1
        self.target.backspace(len(self.shown) - common)
        self.target.type_text(want[common:])
        self.shown = want
        return True

    def scratch(self):
        """Drop the last phrase; returns it."""
        dropped = self.phrases.pop() if self.phrases else None
        self.render()
        return dropped

    def clear(self):
        self.phrases.clear()
        return self.render()

    def submit(self):
        """Press Enter on what's dictated. False (and nothing changes) if the target isn't ready."""
        if not self.render() or not self.target.ready():
            return False
        if self.shown:
            self.target.enter()
        self.phrases.clear()
        self.shown = ""
        return True
