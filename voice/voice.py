#!/usr/bin/env python3
"""Voice input for Claude Code: say "hey claude", talk, then say "submit".

Speech is transcribed locally with NVIDIA Canary-Qwen 2.5B and typed live into the frontmost terminal or
editor (claude_dial.TARGET_APPS), correcting itself as you speak. Said as a phrase of their own,
"scratch that" deletes the last phrase and "cancel" deletes everything and stops listening.
The wake phrase can run into the request: "Hey Claude, run the tests. Submit."

Runs in its own environment (make voice-setup). The settings app runs it with --json:
stdout: one JSON event per line
  {"event": "voice", "state": "loading" | "idle" | "listening", "reason": "..."}
      while loading, also "progress" (0..1, or null when unknown), "next" (where this stage ends),
      "eta" (seconds this stage should take) and "left" (seconds for the rest): see loading.py
  {"event": "transcript", "text": "...", "partial": "..."}   typed so far / phrase being spoken
  {"event": "submitted", "text": "..."}
  {"event": "blocked", "app": "com.google.Chrome"}   the frontmost app isn't a target: not typing
  {"event": "error", "message": "..."}
stdin: one JSON command per line
  {"cmd": "toggle"} / {"cmd": "listen"} / {"cmd": "sleep"}
  {"cmd": "press"} / {"cmd": "release"}   the talk button: hold to dictate, tap to start or stop listening
  {"cmd": "wake", "on": false}   stop (or start) listening for the wake phrase; the talk button still works
  {"cmd": "submit"}   press Enter on what's dictated so far
  {"cmd": "cancel"}   delete what's dictated and stop listening
With --json the process exits when stdin closes.
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "scripts")]

from dictation import Commands, Dictation, TalkButton, punctuate  # noqa: E402
from loading import LoadProgress  # noqa: E402

SAMPLE_RATE = 16000
BLOCK = 2560  # 160 ms = 5 Silero VAD frames
VAD_FRAME = 512
BLOCK_SEC = BLOCK / SAMPLE_RATE
PREROLL_BLOCKS = 3  # speech starts a little before the VAD notices
MAX_PHRASE_SEC = 30  # the model was trained on clips up to 40 s
WAKE_WINDOW_SEC = 3.0  # while idle, only the start of each utterance is checked for the wake phrase
RELEASE_TAIL_SEC = 0.3  # keep hearing this long after the talk button is let go: the last word trails off

SOUNDS = {"wake": "Tink", "submit": "Glass", "sleep": "Bottle"}


def chime(name):
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{SOUNDS[name]}.aiff"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class FrontmostTarget:
    """Types into the frontmost app with CGEvents, only when it's a terminal or editor.
    Needs Accessibility permission for the app that runs this (the settings app, or your terminal)."""

    def __init__(self, emit):
        import claude_dial
        self.dial, self.emit, self.blocked = claude_dial, emit, None

    def ready(self):
        app = self.dial.frontmost_app()
        ok = app in self.dial.TARGET_APPS
        if not ok and app != self.blocked:
            self.emit({"event": "blocked", "app": app})
        self.blocked = None if ok else app
        return ok

    def type_text(self, text):
        self.dial.type_text(text)

    def backspace(self, n):
        for _ in range(n):
            self.dial.press("backspace")

    def enter(self):
        self.dial.press("enter")


class VoiceInput:
    def __init__(self, args, emit, target=None, sounds=True):
        progress = LoadProgress(emit)
        progress.stage("libraries")
        import numpy as np
        import torch
        from silero_vad import load_silero_vad

        from transcriber import CanaryTranscriber

        self.np, self.torch = np, torch
        self.args, self.emit = args, emit
        self.chime = chime if sounds else (lambda name: None)
        self.commands = Commands(args.wake_word, args.submit_word)
        self.dictation = Dictation(target or FrontmostTarget(emit))
        self.audio = queue.Queue()
        self.cmds = queue.Queue()

        progress.stage("detector")
        self.vad = load_silero_vad()
        self.asr = CanaryTranscriber(device=args.device, stage=progress.stage)
        progress.stage("warmup")
        self.asr.transcribe(np.random.randn(SAMPLE_RATE).astype(np.float32) * 0.01)  # warm up kernels
        progress.done()
        self.preroll = []
        self.new_phrase()
        self.listening = False
        self.wake_on = None  # listening for the wake phrase; None until the first wake command (on, by default)
        self.talk = TalkButton()
        self.stop_at = None  # the talk button was let go after a hold: stop listening then
        self.last_activity = time.monotonic()
        self.set_state("idle")

    # -- state

    def set_state(self, state, reason=""):
        self.emit({"event": "voice", "state": state, "reason": reason})

    def wake(self, how):
        self.listening = True
        self.ignored = False  # a phrase already under way counts now
        self.last_activity = time.monotonic()
        self.chime("wake")
        self.set_state("listening", how)

    def sleep(self, reason):
        self.listening = False
        self.chime("sleep")
        self.set_state("idle", reason)

    def stop(self, reason):
        """Stop listening, keeping what was being said."""
        self.stop_at = None
        if self.in_speech:
            self.finish_phrase()
        if self.listening:  # (saying "submit" already stopped it)
            self.sleep(reason)

    def new_phrase(self):
        self.phrase = []
        self.in_speech = False
        self.silence = 0.0
        self.last_partial_len = 0
        self.has_wake = False  # the phrase contains the wake phrase: drop it and what came before
        self.ignored = False  # idle, and no wake phrase near the start: don't transcribe the rest

    def show(self, partial=""):
        self.dictation.render(partial)
        self.emit({"event": "transcript", "text": self.dictation.committed(), "partial": punctuate(partial)})

    # -- speech

    def transcribe(self):
        return self.asr.transcribe(self.np.concatenate(self.phrase))

    def for_prompt(self, text):
        """The part of a transcript that belongs in the prompt, or None; wakes up on the wake phrase."""
        rest = self.commands.after_wake(text, anywhere=self.has_wake or not self.listening)
        if rest is not None:
            if not self.listening:
                self.wake("heard the wake phrase")
            self.has_wake = True
            return rest
        if self.has_wake:
            return None  # a partial that lost the wake phrase; wait for a better one
        return text if self.listening else None

    def finish_phrase(self):
        ignored, has_wake = self.ignored, self.has_wake
        text = None if ignored or not self.phrase else self.transcribe()
        self.new_phrase()
        self.vad.reset_states()
        if text is None:
            return
        self.has_wake = has_wake
        text = self.for_prompt(text)
        self.has_wake = False
        if text is None:
            return
        self.last_activity = time.monotonic()
        kind, text = self.commands.parse(text)
        if kind == "cancel":
            self.cancel()
        elif kind == "scratch":
            self.dictation.scratch()
            self.show()
        elif kind == "submit":
            self.dictation.phrases.append(text)
            self.submit()
        elif text.strip():
            self.dictation.phrases.append(text)
            self.show()
        else:
            self.show()

    def submit(self):
        if self.in_speech:  # e.g. the dial's submit while still talking: keep what was said
            text = self.for_prompt(self.transcribe()) if self.listening else None
            self.new_phrase()
            if text:
                self.dictation.phrases.append(self.commands.parse(text)[1])
        text = self.dictation.committed()
        if not self.dictation.submit():
            self.emit({"event": "error", "message": "not sent: bring the terminal with Claude Code to the front"})
            return
        if text:
            self.chime("submit")
            self.emit({"event": "submitted", "text": text})
        self.show()
        self.sleep("sent")

    def cancel(self):
        self.new_phrase()
        self.dictation.clear()
        self.show()
        if self.listening:
            self.sleep("cancelled")

    def maybe_partial(self):
        n = sum(len(b) for b in self.phrase)
        if self.ignored or n < SAMPLE_RATE or n - self.last_partial_len < self.args.partial_every * SAMPLE_RATE:
            return
        if not self.listening and not self.has_wake and n > WAKE_WINDOW_SEC * SAMPLE_RATE:
            self.ignored = True  # someone talking, but not to us
            return
        if self.audio.qsize() > 2:  # falling behind real time: skip this one
            return
        self.last_partial_len = n
        text = self.for_prompt(self.transcribe())
        if text:
            self.show(text)

    def is_speech(self, block):
        t = self.torch.from_numpy(block)
        return max(self.vad(t[i:i + VAD_FRAME], SAMPLE_RATE).item()
                   for i in range(0, len(t), VAD_FRAME)) > self.args.vad_threshold

    def process(self, block):
        if self.is_speech(block):
            if not self.in_speech:
                self.in_speech = True
                self.ignored = not self.listening and self.wake_on is False
                self.phrase = list(self.preroll)
                self.last_partial_len = 0
            self.phrase.append(block)
            self.silence = 0.0
            if self.listening:
                self.last_activity = time.monotonic()
            self.maybe_partial()
        elif self.in_speech:
            self.phrase.append(block)
            self.silence += BLOCK_SEC
            if self.silence >= self.args.end_silence:
                self.finish_phrase()
        else:
            self.preroll = (self.preroll + [block])[-PREROLL_BLOCKS:]
            if self.listening and time.monotonic() - self.last_activity > self.args.idle_timeout:
                self.sleep("timed out; the text stays in the prompt")
        if self.in_speech and sum(len(b) for b in self.phrase) > MAX_PHRASE_SEC * SAMPLE_RATE:
            self.finish_phrase()

    # -- commands

    def command(self, cmd):
        kind = cmd.get("cmd")
        if kind == "toggle":
            kind = "sleep" if self.listening else "listen"
        if kind == "listen" and not self.listening:
            self.wake("dial")
        elif kind == "sleep" and self.listening:
            self.stop("stopped")
        elif kind == "press":
            if self.talk.press(self.listening, time.monotonic()) == "listen":
                self.stop_at = None
                self.wake("talk button")
            else:
                self.stop("stopped")
        elif kind == "release":
            if self.talk.release(time.monotonic()) and self.listening:
                self.stop_at = time.monotonic() + RELEASE_TAIL_SEC
        elif kind == "wake":
            on = bool(cmd.get("on", True))
            if self.wake_on is not None and on != self.wake_on:
                self.chime("wake" if on else "sleep")  # the wake button: say what it did
            self.wake_on = on
        elif kind == "submit":
            self.submit()
        elif kind == "cancel":
            self.cancel()
        elif kind == "bad":
            self.emit({"event": "error", "message": f"bad command: {cmd['error']}"})
        elif kind not in ("listen", "sleep"):
            self.emit({"event": "error", "message": f"unknown command {kind!r}"})

    def run(self):
        import sounddevice as sd

        silent_blocks = 0
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=BLOCK,
                            device=self.args.mic, callback=lambda data, *_: self.audio.put(data[:, 0].copy())):
            while True:
                while not self.cmds.empty():
                    cmd = self.cmds.get()
                    if cmd is None:
                        return
                    self.command(cmd)
                if self.stop_at and time.monotonic() >= self.stop_at:
                    self.stop("talk button let go")
                try:
                    block = self.audio.get(timeout=0.1)
                except queue.Empty:
                    continue
                # macOS hands out silence instead of failing when microphone access is denied
                silent_blocks = silent_blocks + 1 if not block.any() else -1
                if silent_blocks == int(3 / BLOCK_SEC):
                    self.emit({"event": "error", "message": "the microphone is silent: allow microphone access "
                               "(System Settings > Privacy & Security > Microphone) and restart"})
                self.process(block)


def read_commands(q):
    for line in sys.stdin:
        try:
            q.put(json.loads(line))
        except ValueError as e:
            q.put({"cmd": "bad", "error": str(e)})
    q.put(None)  # stdin closed: the app went away


def human(event):
    kind = event["event"]
    if kind == "voice":
        icon = {"loading": "⏳", "idle": "💤", "listening": "🎙 "}[event["state"]]
        reason = f" ({event['reason']})" if event.get("reason") else ""
        print(f"\r\033[K{icon} {event['state']}{reason}", flush=True)
    elif kind == "transcript":
        print(f"\r\033[K   {event['text']} … {event['partial']}"[-120:], end="", flush=True)
    elif kind == "submitted":
        print(f"\r\033[K📨 {event['text']}", flush=True)
    else:
        print(f"\r\033[K{kind}: {event.get('message') or event.get('app')}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="JSON events on stdout, commands on stdin")
    ap.add_argument("--wake-word", default="hey claude")
    ap.add_argument("--submit-word", default="submit")
    ap.add_argument("--end-silence", type=float, default=0.8, help="seconds of silence that end a phrase")
    ap.add_argument("--idle-timeout", type=float, default=20, help="seconds without speech before going idle")
    ap.add_argument("--partial-every", type=float, default=0.6, help="seconds between live re-transcriptions")
    ap.add_argument("--vad-threshold", type=float, default=0.5)
    ap.add_argument("--device", help="torch device: mps, cuda or cpu (default: best available)")
    ap.add_argument("--mic", help="input device name or index (python -m sounddevice lists them)")
    args = ap.parse_args()
    if args.mic is not None and args.mic.isdigit():
        args.mic = int(args.mic)

    if args.json:
        out, sys.stdout = sys.stdout, sys.stderr  # stdout carries only events: libraries' chatter goes to stderr
        emit = lambda e: print(json.dumps(e), file=out, flush=True)  # noqa: E731
    else:
        emit = human
    voice = VoiceInput(args, emit)
    if args.json:
        threading.Thread(target=read_commands, args=(voice.cmds,), daemon=True).start()
    else:
        print(f'Say "{args.wake_word}", talk, then "{args.submit_word}". Ctrl-C to quit.', flush=True)
    try:
        voice.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
