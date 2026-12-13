#!/usr/bin/env python3
"""Stand-in for scripts/dial_daemon.py in the Electron smoke test (app/test/smoke.js).

Runs the real Daemon (config validation, saving, layers) without the SDK or a dial, and sends keys
to a FakeClaudePrompt instead of the frontmost app. Extra commands for the test:
  {"cmd": "press", "index": n}   simulate pressing and releasing dial input n
  {"cmd": "prompt"}              report the fake prompt's state as {"event": "prompt", ...}
"""
import argparse
import dataclasses
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]

from dial_daemon import Daemon  # noqa: E402
from tests.fakes import FakeClaudePrompt  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--ignore-app", action="append", default=[])
    args = ap.parse_args()

    prompt = FakeClaudePrompt()
    daemon = Daemon(args.config, send=prompt.send, frontmost=lambda: "com.apple.Terminal",
                    ignore_apps=args.ignore_app)
    daemon.announce()
    daemon.emit({"event": "accessibility", "trusted": True})
    daemon.emit({"event": "connected"})
    for line in sys.stdin:
        cmd = json.loads(line)
        if cmd.get("cmd") == "press":
            for status in (1, 0):
                daemon.on_message("fake", {"type": "deviceKeyEvent", "index": cmd["index"], "status": status})
        elif cmd.get("cmd") == "prompt":
            daemon.emit({"event": "prompt", **dataclasses.asdict(prompt)})
        else:
            daemon.command(cmd)


if __name__ == "__main__":
    main()
