from datetime import datetime

import pytest

from wterm.backend.events import Event, ProtocolError, Response, decode_line, encode_request
from wterm.backend.models import Ack, Chat, ConnectionState, Contact, Message, display_body, number_from_id
from wterm.format import ack_icon, day_label, pad_between, short_time, truncate


# ---------------------------------------------------------------- models

def test_message_from_dict_full():
    m = Message.from_dict({
        "id": "true_1@c.us_AB", "chat_id": "1@c.us", "body": "hi", "timestamp": 1700000000,
        "from_me": True, "sender_id": "me", "ack": 2, "type": "chat", "forwarded": True,
        "reply_to": {"id": "x", "body": "orig", "sender_id": "2@c.us"},
    })
    assert m.ack is Ack.DELIVERED and m.from_me and m.forwarded
    assert m.reply_to and m.reply_to.body == "orig"


@pytest.mark.parametrize("bad", [None, [], {}, {"id": "a"}, {"chat_id": "b"}])
def test_message_from_dict_rejects(bad):
    with pytest.raises(ValueError):
        Message.from_dict(bad)


def test_message_tolerates_bad_fields():
    m = Message.from_dict({"id": "a", "chat_id": "b", "timestamp": "nope", "ack": "zzz", "body": None})
    assert m.timestamp == 0.0 and m.ack is Ack.PENDING and m.body == ""


@pytest.mark.parametrize("raw,expected", [(-1, Ack.ERROR), (-9, Ack.ERROR), (0, Ack.PENDING), (3, Ack.READ), (99, Ack.PLAYED), (None, Ack.PENDING)])
def test_ack_coerce(raw, expected):
    assert Ack.coerce(raw) is expected


def test_display_body_labels_media_without_downloading():
    assert display_body("chat", "hello") == "hello"
    assert display_body("image", "") == "[Photo]"
    assert display_body("image", "sunset", True) == "[Photo] sunset"
    assert display_body("revoked", "old text") == "[This message was deleted]"
    assert display_body("weird_new_type", "") == "[Unsupported message]"


def test_chat_from_dict_builds_preview():
    c = Chat.from_dict({"id": "g@g.us", "name": "Team", "is_group": True, "unread": "3", "timestamp": 5,
                        "last_message": {"body": "", "type": "ptt", "from_me": True, "ack": 3, "timestamp": 5}})
    assert c.preview == "[Voice message]" and c.unread == 3 and c.preview_from_me and c.preview_ack is Ack.READ


def test_contact_and_number():
    assert Contact.from_dict({"id": "1@c.us", "name": "A", "number": "1"}).name == "A"
    assert number_from_id("919876543210@c.us") == "919876543210"
    assert number_from_id("12345:7@lid") == "12345"


def test_connection_state_parse_unknown():
    assert ConnectionState.parse("ready") is ConnectionState.READY
    assert ConnectionState.parse("???") is ConnectionState.STARTING


# ---------------------------------------------------------------- JSON-lines protocol

def test_encode_request_is_one_utf8_line():
    raw = encode_request(7, "send_message", {"chat_id": "1@c.us", "text": "héllo 👋\nsecond line"})
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1  # embedded newline is escaped
    assert "héllo 👋".encode() in raw


def test_decode_response_and_event():
    r = decode_line(b'{"id": 4, "ok": true, "result": {"a": 1}}\n')
    assert r == Response(4, True, {"a": 1}, None)
    r = decode_line('{"id": 5, "ok": false, "error": "nope"}')
    assert isinstance(r, Response) and not r.ok and r.error == "nope"
    e = decode_line('{"event": "message", "message": {"id": "x"}}')
    assert e == Event("message", {"message": {"id": "x"}})


@pytest.mark.parametrize("bad", ["", "   ", "not json", "[1]", '"str"', '{"foo": 1}', '{"id": "a", "ok": true}', b"\xff\xfe"])
def test_decode_rejects_malformed(bad):
    with pytest.raises(ProtocolError):
        decode_line(bad)


# ---------------------------------------------------------------- formatting

def test_short_time_buckets():
    now = datetime(2026, 12, 2, 15, 0)
    ts = lambda d: datetime(*d).timestamp()
    assert short_time(ts((2026, 12, 2, 9, 5)), now) == "09:05"
    assert short_time(ts((2026, 12, 1, 23, 0)), now) == "Yesterday"
    assert short_time(ts((2026, 11, 29, 8, 0)), now) == "Sun"
    assert short_time(ts((2026, 10, 1, 8, 0)), now) == "01/10/26"
    assert short_time(0, now) == ""
    assert day_label(ts((2026, 12, 2, 1, 0)), now) == "Today"


def test_truncate_and_pad_respect_width():
    assert truncate("hello world", 20) == "hello world"
    t = truncate("hello world", 6)
    assert t == "hello…" and len(t) == 6
    assert truncate("a\nb  c", 10) == "a b c"
    assert len(pad_between("Name", "12:30", 20)) == 20
    assert pad_between("A very long conversation name", "12:30", 12).endswith("12:30")


def test_ack_icons():
    assert ack_icon(Ack.SENT) == "✓" and ack_icon(Ack.READ) == "✓✓"
    assert ack_icon(Ack.READ, ascii_mode=True) == "vv"
