"""Pure rendering functions (no Textual app needed)."""
from wterm.backend.models import Ack, Chat, Contact, Message, Quoted
from wterm.backend.store import ChatStore
from wterm.ui.widgets.chat_list import ChatRow, build_prompt
from wterm.ui.widgets.message_list import build_bubble


def M(**kw):
    base = dict(id="1", chat_id="g@g.us", body="hello", timestamp=1_700_000_000, from_me=False, sender_id="919800000001@c.us")
    base.update(kw)
    return Message(**base)


def test_group_message_shows_sender_name():
    s = ChatStore()
    s.set_contacts([Contact("919800000001@c.us", "Dana", "919800000001")])
    t = build_bubble(M(), s, is_group=True)
    assert t.plain.startswith("Dana\nhello")


def test_one_to_one_has_no_sender_line_and_unknown_sender_uses_number():
    s = ChatStore()
    assert build_bubble(M(), s, is_group=False).plain.startswith("hello")
    assert build_bubble(M(), s, is_group=True).plain.startswith("+919800000001\n")


def test_outgoing_shows_ticks_incoming_does_not():
    s = ChatStore()
    out = build_bubble(M(from_me=True, ack=Ack.READ), s, is_group=False).plain
    assert out.rstrip().endswith("✓✓")
    assert "✓" not in build_bubble(M(), s, is_group=False).plain
    assert build_bubble(M(from_me=True, ack=Ack.ERROR), s, is_group=False).plain.rstrip().endswith("!")
    assert build_bubble(M(from_me=True, ack=Ack.SENT), s, is_group=False, ascii_mode=True).plain.rstrip().endswith("v")


def test_reply_forward_and_media_label():
    s = ChatStore()
    s.my_number = "1"
    m = M(forwarded=True, reply_to=Quoted("q", "original text", "chat", "1@c.us"), type="image", body="", has_media=True)
    plain = build_bubble(m, s, is_group=False).plain
    assert "Forwarded" in plain and "You: original text" in plain and "[Photo]" in plain


def test_long_message_is_kept_whole_for_wrapping():
    long = "word " * 400
    assert long.strip() in build_bubble(M(body=long), ChatStore(), is_group=False).plain


def test_chat_list_prompt_has_name_time_preview_unread_within_width():
    c = Chat(id="a@c.us", name="A", unread=120, timestamp=1_700_000_000, preview="p" * 100, preview_from_me=False)
    t = build_prompt(ChatRow("a@c.us", "An extremely long conversation title that must be truncated", chat=c), 30)
    lines = t.plain.split("\n")
    assert len(lines) == 2 and all(len(line) <= 30 for line in lines)
    assert lines[1].rstrip().endswith("99+")


def test_chat_list_prompt_shows_ack_for_own_last_message():
    c = Chat(id="a@c.us", name="A", timestamp=1_700_000_000, preview="sent", preview_from_me=True, preview_ack=Ack.READ)
    assert build_prompt(ChatRow("a@c.us", "A", chat=c), 30).plain.split("\n")[1].startswith("✓✓ sent")
