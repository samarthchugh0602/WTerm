"""A stand-in for bridge.js that speaks the same JSON-lines protocol.

It exists to test the Python <-> subprocess plumbing (framing, crashes, garbage, timeouts).
It does NOT talk to WhatsApp and proves nothing about live WhatsApp behaviour.
Behaviour is chosen with FAKE_MODE.
"""
import json
import os
import sys
import time

mode = os.environ.get("FAKE_MODE", "normal")


def out(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


if mode == "bad_protocol":
    out({"event": "hello", "protocol": 99})
    time.sleep(5)
    sys.exit(0)

if mode == "garbage":
    sys.stdout.write("this is not json\n[1,2,3]\n{\"foo\": 1}\n")
    sys.stdout.flush()

out({"event": "hello", "protocol": 1})

if mode == "always_crash":
    sys.exit(1)

if mode == "crash_once":
    flag = os.environ["FAKE_FLAG"]
    if not os.path.exists(flag):
        open(flag, "w").close()
        sys.exit(1)

if mode == "fatal_browser":
    out({"event": "fatal", "code": "browser_launch_failed", "error": "no chrome"})
    sys.exit(3)

out({"event": "state", "state": "ready", "me": {"name": "Tester", "number": "10000000000"}})

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except ValueError:
        continue
    rid, cmd, args = req.get("id"), req.get("cmd"), req.get("args") or {}
    if cmd == "shutdown":
        out({"id": rid, "ok": True, "result": True})
        sys.exit(0)
    elif cmd == "echo":
        out({"id": rid, "ok": True, "result": args})
    elif cmd == "fail":
        out({"id": rid, "ok": False, "error": "boom"})
    elif cmd == "slow":
        time.sleep(float(args.get("seconds", 5)))
        out({"id": rid, "ok": True, "result": "late"})
    elif cmd == "big":
        out({"id": rid, "ok": True, "result": "x" * int(args.get("size", 2_000_000))})
    elif cmd == "emit":
        out({"event": "message", "message": args.get("message")})
        out({"id": rid, "ok": True, "result": True})
    elif cmd == "die":
        sys.exit(7)
    else:
        out({"id": rid, "ok": False, "error": f"unknown command: {cmd}"})
