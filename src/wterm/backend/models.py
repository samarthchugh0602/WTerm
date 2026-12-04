"""Plain data models shared by the bridge, the store and the UI."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Any


class Ack(IntEnum):
    """Delivery status as exposed by whatsapp-web.js."""

    ERROR = -1
    PENDING = 0
    SENT = 1
    DELIVERED = 2
    READ = 3
    PLAYED = 4

    @classmethod
    def coerce(cls, value: Any) -> "Ack":
        try:
            n = int(value)
        except (TypeError, ValueError):
            return cls.PENDING
        if n < -1:
            return cls.ERROR
        return cls(min(n, 4))


class ConnectionState(StrEnum):
    OFFLINE = "offline"              # bridge process not running
    STARTING = "starting"
    LOADING = "loading"
    QR = "qr"                        # waiting for the user to scan
    AUTHENTICATED = "authenticated"
    READY = "ready"
    DISCONNECTED = "disconnected"
    LOGGED_OUT = "logged_out"
    AUTH_FAILURE = "auth_failure"
    RECONNECTING = "reconnecting"    # bridge crashed, restarting

    @classmethod
    def parse(cls, value: Any) -> "ConnectionState":
        try:
            return cls(str(value))
        except ValueError:
            return cls.STARTING


MEDIA_LABELS = {
    "image": "[Photo]",
    "video": "[Video]",
    "gif": "[GIF]",
    "audio": "[Audio]",
    "ptt": "[Voice message]",
    "document": "[Document]",
    "sticker": "[Sticker]",
    "location": "[Location]",
    "vcard": "[Contact card]",
    "multi_vcard": "[Contact cards]",
    "poll_creation": "[Poll]",
    "revoked": "[This message was deleted]",
    "call_log": "[Call]",
}


def display_body(msg_type: str, body: str, has_media: bool = False) -> str:
    """Text shown for a message. Media is never auto-downloaded, only labelled."""
    label = MEDIA_LABELS.get(msg_type)
    if msg_type == "chat" or (label is None and body):
        return body
    if msg_type == "revoked":
        return label or ""
    if label is None:
        return "[Unsupported message]"
    return f"{label} {body}".strip() if body else label


@dataclass(slots=True)
class Quoted:
    id: str | None
    body: str
    type: str = "chat"
    sender_id: str | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "Quoted | None":
        if not isinstance(d, dict):
            return None
        return cls(
            id=d.get("id"),
            body=str(d.get("body") or ""),
            type=str(d.get("type") or "chat"),
            sender_id=d.get("sender_id"),
        )


@dataclass(slots=True)
class Message:
    id: str
    chat_id: str
    body: str
    timestamp: float
    from_me: bool
    sender_id: str = ""
    sender_name: str | None = None
    ack: Ack = Ack.PENDING
    type: str = "chat"
    has_media: bool = False
    forwarded: bool = False
    reply_to: Quoted | None = None

    @classmethod
    def from_dict(cls, d: Any) -> "Message":
        if not isinstance(d, dict):
            raise ValueError("message must be an object")
        mid, chat_id = d.get("id"), d.get("chat_id")
        if not mid or not chat_id:
            raise ValueError("message needs id and chat_id")
        try:
            ts = float(d.get("timestamp") or 0)
        except (TypeError, ValueError):
            ts = 0.0
        return cls(
            id=str(mid),
            chat_id=str(chat_id),
            body=str(d.get("body") or ""),
            timestamp=ts,
            from_me=bool(d.get("from_me")),
            sender_id=str(d.get("sender_id") or ""),
            sender_name=d.get("sender_name") or None,
            ack=Ack.coerce(d.get("ack")),
            type=str(d.get("type") or "chat"),
            has_media=bool(d.get("has_media")),
            forwarded=bool(d.get("forwarded")),
            reply_to=Quoted.from_dict(d.get("reply_to")),
        )

    @property
    def text(self) -> str:
        return display_body(self.type, self.body, self.has_media)


@dataclass(slots=True)
class Chat:
    id: str
    name: str
    is_group: bool = False
    unread: int = 0
    timestamp: float = 0.0
    preview: str = ""
    preview_from_me: bool = False
    preview_ack: Ack = Ack.PENDING
    pinned: bool = False
    archived: bool = False

    @classmethod
    def from_dict(cls, d: Any) -> "Chat":
        if not isinstance(d, dict) or not d.get("id"):
            raise ValueError("chat needs an id")
        lm = d.get("last_message") if isinstance(d.get("last_message"), dict) else None
        preview = ""
        if lm:
            preview = display_body(str(lm.get("type") or "chat"), str(lm.get("body") or ""))
        try:
            unread = max(0, int(d.get("unread") or 0))
        except (TypeError, ValueError):
            unread = 0
        try:
            ts = float(d.get("timestamp") or 0)
        except (TypeError, ValueError):
            ts = 0.0
        return cls(
            id=str(d["id"]),
            name=str(d.get("name") or ""),
            is_group=bool(d.get("is_group")),
            unread=unread,
            timestamp=ts,
            preview=preview,
            preview_from_me=bool(lm and lm.get("from_me")),
            preview_ack=Ack.coerce(lm.get("ack")) if lm else Ack.PENDING,
            pinned=bool(d.get("pinned")),
            archived=bool(d.get("archived")),
        )


@dataclass(slots=True)
class Contact:
    id: str
    name: str
    number: str = ""

    @classmethod
    def from_dict(cls, d: Any) -> "Contact":
        if not isinstance(d, dict) or not d.get("id"):
            raise ValueError("contact needs an id")
        return cls(id=str(d["id"]), name=str(d.get("name") or ""), number=str(d.get("number") or ""))


def number_from_id(jid: str) -> str:
    """'919876543210@c.us' -> '919876543210'."""
    return jid.split("@", 1)[0].split(":", 1)[0]
