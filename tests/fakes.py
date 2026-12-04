"""Test fixture: a scripted stand-in for Bridge, used only by UI tests.

It feeds the UI predetermined data so layout/behaviour can be tested headlessly. It is NOT product
code, and passing UI tests against it says nothing about live WhatsApp behaviour.
"""
from __future__ import annotations

import time

from wterm.backend.bridge import BridgeRemoteError
from wterm.backend.events import Event

NOW = time.time()


def chat(cid, name, unread=0, ts=None, body="", mine=False, group=False, pinned=False, ack=2):
    return {"id": cid, "name": name, "is_group": group, "unread": unread, "timestamp": ts or NOW - 60,
            "pinned": pinned, "archived": False,
            "last_message": {"body": body, "type": "chat", "from_me": mine, "timestamp": ts or NOW - 60, "ack": ack}}


def msg(mid, cid, body, mine=False, ts=None, ack=3, sender=None, name=None, **kw):
    d = {"id": mid, "chat_id": cid, "body": body, "timestamp": ts or NOW - 30, "from_me": mine,
         "sender_id": "me" if mine else (sender or cid), "sender_name": name, "ack": ack, "type": "chat",
         "has_media": False, "forwarded": False, "reply_to": None}
    d.update(kw)
    return d


class FakeBackend:
    def __init__(self, chats=None, messages=None, contacts=None):
        self.chats = chats if chats is not None else []
        self.messages = messages or {}
        self.contacts = contacts or []
        self.calls: list[tuple[str, dict]] = []
        self.running = True
        self.started = False
        self.stopped = False
        self.on_event = None
        self.fail_commands: set[str] = set()
        self._n = 0

    def __call__(self, on_event):  # used as bridge_factory
        self.on_event = on_event
        return self

    async def start(self):
        self.started = True
        self.running = True

    async def stop(self, timeout=8.0):
        self.stopped = True
        self.running = False

    def push(self, name, **data):
        self.on_event(Event(name, data))

    def ready(self):
        self.push("state", state="ready", me={"name": "Me", "number": "10000000000"})

    async def request(self, cmd, args=None, timeout=30.0):
        args = args or {}
        self.calls.append((cmd, args))
        if cmd in self.fail_commands:
            raise BridgeRemoteError(f"{cmd} failed")
        if cmd == "get_chats":
            return self.chats
        if cmd == "get_contacts":
            return self.contacts
        if cmd == "get_messages":
            return self.messages.get(args["chat_id"], [])
        if cmd == "send_message":
            self._n += 1
            return msg(f"true_real_{self._n}", args["chat_id"], args["text"], mine=True, ts=time.time(), ack=1,
                       **({"reply_to": {"id": args["reply_to"], "body": "q"}} if args.get("reply_to") else {}))
        if cmd == "resolve_number":
            return {"id": f"{args['number']}@c.us", "number": args["number"]} if args["number"].startswith("91") else None
        if cmd in ("mark_read", "logout"):
            return True
        raise BridgeRemoteError(f"unknown command {cmd}")

    def sent(self):
        return [a for c, a in self.calls if c == "send_message"]
