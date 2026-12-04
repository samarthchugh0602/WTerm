from wterm.backend.models import Ack, Chat, Contact, Message
from wterm.backend.store import ChatStore


def msg(i, chat="1@c.us", ts=100, from_me=False, body="hi", **kw):
    return Message(id=i, chat_id=chat, body=body, timestamp=ts, from_me=from_me, sender_id=chat, **kw)


def test_incoming_message_creates_chat_and_counts_unread():
    s = ChatStore()
    assert s.add_message(msg("a", body="hello", sender_name="Alice")) is True
    chat = s.chats["1@c.us"]
    assert chat.unread == 1 and chat.preview == "hello" and chat.timestamp == 100
    assert s.unread_chat_count() == 1


def test_duplicate_is_merged_not_duplicated():
    s = ChatStore()
    s.add_message(msg("a", from_me=True, ack=Ack.PENDING))
    assert s.add_message(msg("a", from_me=True, ack=Ack.READ, body="filled")) is False
    assert len(s.messages_for("1@c.us")) == 1
    assert s.messages_for("1@c.us")[0].ack is Ack.READ


def test_active_chat_never_accumulates_unread():
    s = ChatStore()
    s.set_active("1@c.us")
    s.add_message(msg("a"))
    assert s.chats["1@c.us"].unread == 0


def test_history_does_not_bump_unread_and_preview_tracks_newest():
    s = ChatStore()
    s.add_messages([msg("a", ts=10, body="old"), msg("b", ts=30, body="newest"), msg("c", ts=20, body="mid")])
    chat = s.chats["1@c.us"]
    assert chat.unread == 0 and chat.preview == "newest" and chat.timestamp == 30
    assert [m.id for m in s.messages_for("1@c.us")] == ["a", "c", "b"]


def test_ack_only_moves_forward_but_error_wins():
    s = ChatStore()
    s.add_message(msg("a", from_me=True, ack=Ack.DELIVERED))
    s.update_ack("1@c.us", "a", Ack.SENT)
    assert s.find("1@c.us", "a").ack is Ack.DELIVERED
    s.update_ack("1@c.us", "a", Ack.READ)
    assert s.find("1@c.us", "a").ack is Ack.READ
    s.update_ack("1@c.us", "a", Ack.ERROR)
    assert s.find("1@c.us", "a").ack is Ack.ERROR
    assert s.update_ack("1@c.us", "missing", Ack.READ) is None


def test_set_chats_replaces_but_keeps_locally_known_messages():
    s = ChatStore()
    s.add_message(msg("a", chat="9@c.us"))
    s.set_chats([Chat(id="1@c.us", name="One", timestamp=5)])
    assert set(s.chats) == {"1@c.us", "9@c.us"}  # live chat with messages survives a refresh


def test_sort_pinned_first_then_recent_and_archived_hidden():
    s = ChatStore()
    s.set_chats([
        Chat(id="a@c.us", name="Old", timestamp=1),
        Chat(id="b@c.us", name="New", timestamp=9),
        Chat(id="c@c.us", name="Pinned", timestamp=2, pinned=True),
        Chat(id="d@c.us", name="Hidden", timestamp=99, archived=True),
    ])
    assert [c.name for c in s.sorted_chats()] == ["Pinned", "New", "Old"]
    assert [c.name for c in s.sorted_chats("hid")] == ["Hidden"]  # archived reachable via search


def test_search_by_name_and_number_and_contacts_without_chat():
    s = ChatStore()
    s.set_chats([Chat(id="919811111111@c.us", name="Alice Smith", timestamp=1)])
    s.set_contacts([
        Contact("919811111111@c.us", "Alice Smith", "919811111111"),
        Contact("919822222222@c.us", "Alicia Keys", "919822222222"),
        Contact("919833333333@c.us", "Bob", "919833333333"),
    ])
    assert [c.name for c in s.sorted_chats("alice")] == ["Alice Smith"]
    assert [c.name for c in s.sorted_chats("9811")] == ["Alice Smith"]
    assert [c.name for c in s.search_contacts("ali")] == ["Alicia Keys"]  # Alice already has a chat
    assert s.search_contacts("") == []


def test_names_fall_back_to_number():
    s = ChatStore()
    assert s.display_name("919800000000@c.us") == "+919800000000"
    s.set_contacts([Contact("919800000000@c.us", "Carol", "919800000000")])
    assert s.display_name("919800000000@c.us", "pushname") == "Carol"
    m = msg("x", from_me=True)
    assert s.sender_label(m) == "You"
