#!/usr/bin/env python3
"""Stand-in for voice/voice.py in the Electron smoke test (app/test/smoke.js): speaks its --json protocol
without a microphone or the speech model. Listening "hears" one phrase straight away."""
import argparse
import json
import sys

PHRASE = "Run the tests"


def emit(event):
    print(json.dumps(event), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--wake-word")
    ap.add_argument("--submit-word")
    ap.parse_args()

    emit({"event": "voice", "state": "loading", "reason": ""})
    emit({"event": "voice", "state": "idle", "reason": ""})
    listening = False
    for line in sys.stdin:
        cmd = json.loads(line)["cmd"]
        if cmd in ("toggle", "press"):
            cmd = "sleep" if listening else "listen"
        if cmd == "listen":
            listening = True
            emit({"event": "voice", "state": "listening", "reason": "dial"})
            emit({"event": "transcript", "text": PHRASE, "partial": ""})
        elif cmd in ("sleep", "cancel"):
            listening = False
            emit({"event": "voice", "state": "idle", "reason": cmd})
        elif cmd == "submit":
            listening = False
            emit({"event": "submitted", "text": PHRASE})
            emit({"event": "voice", "state": "idle", "reason": "sent"})


if __name__ == "__main__":
    main()
