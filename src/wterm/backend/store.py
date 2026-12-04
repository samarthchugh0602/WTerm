"""In-memory chat/message store.

Modelled on whatscli's MessageDatabase: messages are de-duplicated by id (richer data
from a later copy is merged in), and every stored message updates its chat's preview,
timestamp and unread counter. The UI never talks to the bridge for state it can read here.
"""

from __future__ import annotations

from wterm.backend.models import Ack, Chat, Contact, Message, number_from_id


class ChatStore:
    def __init__(self) -> None:
        self.chats: dict[str, Chat] = {}
        self.contacts: dict[str, Contact] = {}
        self._messages: dict[str, dict[str, Message]] = {}
        self.active_chat_id: str | None = None
        self.my_number: str = ""

    # ------------------------------------------------------------ names

    def contact_name(self, jid: str) -> str | None:
        c = self.contacts.get(jid)
        return c.name if c and c.name else None

    def display_name(self, jid: str, fallback: str | None = None) -> str:
        if jid == "me" or (self.my_number and number_from_id(jid) == self.my_number):
            return "You"
        return self.contact_name(jid) or (fallback or "").strip() or f"+{number_from_id(jid)}"

    def sender_label(self, msg: Message) -> str:
        if msg.from_me:
            return "You"
        return self.display_name(msg.sender_id or msg.chat_id, msg.sender_name)

    def chat_title(self, chat: Chat) -> str:
        if chat.is_group:
            return chat.name or "Group"
        return self.contact_name(chat.id) or chat.name or f"+{number_from_id(chat.id)}"

    # ------------------------------------------------------------ chats

    def set_chats(self, chats: list[Chat]) -> None:
        """Replace chat metadata from a full refresh, keeping locally loaded messages."""
        fresh: dict[str, Chat] = {}
        for c in chats:
            if c.id == self.active_chat_id:
                c.unread = 0
            fresh[c.id] = c
        # keep chats created locally from live messages that the refresh did not return
        for cid, c in self.chats.items():
            if cid not in fresh and cid in self._messages:
                fresh[cid] = c
        self.chats = fresh

    def upsert_chat(self, chat: Chat) -> None:
        self.chats[chat.id] = chat

    def set_contacts(self, contacts: list[Contact]) -> None:
        self.contacts = {c.id: c for c in contacts}

    def get_or_create_chat(self, chat_id: str, name: str = "") -> Chat:
        chat = self.chats.get(chat_id)
        if chat is None:
            chat = Chat(id=chat_id, name=name, is_group=chat_id.endswith("@g.us"))
            self.chats[chat_id] = chat
        return chat

    def sorted_chats(self, query: str = "") -> list[Chat]:
        q = query.strip().casefold()
        digits = "".join(ch for ch in q if ch.isdigit())
        out = []
        for c in self.chats.values():
            if q:
                if q in self.chat_title(c).casefold() or (digits and digits in number_from_id(c.id)):
                    out.append(c)
            elif not c.archived:
                out.append(c)
        out.sort(key=lambda c: (not c.pinned, -c.timestamp))
        return out

    def search_contacts(self, query: str) -> list[Contact]:
        """Contacts matching the query that do not already have a conversation."""
        q = query.strip().casefold()
        if not q:
            return []
        digits = "".join(ch for ch in q if ch.isdigit())
        out = [
            c
            for c in self.contacts.values()
            if c.id not in self.chats
            and (q in c.name.casefold() or (digits and digits in c.number))
        ]
        out.sort(key=lambda c: c.name.casefold())
        return out

    def unread_chat_count(self) -> int:
        return sum(1 for c in self.chats.values() if c.unread > 0 and not c.archived)

    def mark_read(self, chat_id: str) -> bool:
        chat = self.chats.get(chat_id)
        if chat and chat.unread:
            chat.unread = 0
            return True
        return False

    def set_active(self, chat_id: str | None) -> None:
        self.active_chat_id = chat_id
        if chat_id:
            self.mark_read(chat_id)

    # ------------------------------------------------------------ messages

    def messages_for(self, chat_id: str) -> list[Message]:
        msgs = list(self._messages.get(chat_id, {}).values())
        msgs.sort(key=lambda m: m.timestamp)  # stable: insertion order breaks ties
        return msgs

    def find(self, chat_id: str, msg_id: str) -> Message | None:
        return self._messages.get(chat_id, {}).get(msg_id)

    def add_message(self, msg: Message, *, history: bool = False) -> bool:
        """Store a message. Returns True if it was new, False if merged into an existing one."""
        bucket = self._messages.setdefault(msg.chat_id, {})
        existing = bucket.get(msg.id)
        if existing is not None:
            if msg.ack > existing.ack or msg.ack == Ack.ERROR:
                existing.ack = msg.ack
            if not existing.body and msg.body:
                existing.body = msg.body
            if existing.type == "chat" and msg.type != "chat":
                existing.type = msg.type
            if existing.reply_to is None and msg.reply_to is not None:
                existing.reply_to = msg.reply_to
            if not existing.sender_name and msg.sender_name:
                existing.sender_name = msg.sender_name
            self._refresh_preview(msg.chat_id)
            return False

        bucket[msg.id] = msg
        chat = self.get_or_create_chat(msg.chat_id, "" if msg.from_me else (msg.sender_name or ""))
        if msg.timestamp >= chat.timestamp:
            chat.timestamp = msg.timestamp
            chat.preview = msg.text
            chat.preview_from_me = msg.from_me
            chat.preview_ack = msg.ack
        if not history and not msg.from_me:
            if msg.chat_id == self.active_chat_id:
                chat.unread = 0
            else:
                chat.unread += 1
        return True

    def add_messages(self, msgs: list[Message], *, history: bool = True) -> int:
        return sum(1 for m in msgs if self.add_message(m, history=history))

    def remove_message(self, chat_id: str, msg_id: str) -> bool:
        return self._messages.get(chat_id, {}).pop(msg_id, None) is not None

    def update_ack(self, chat_id: str, msg_id: str, ack: Ack) -> Message | None:
        msg = self.find(chat_id, msg_id)
        if msg is None:
            return None
        if ack > msg.ack or ack == Ack.ERROR:
            msg.ack = ack
            self._refresh_preview(chat_id)
        return msg

    def _refresh_preview(self, chat_id: str) -> None:
        chat = self.chats.get(chat_id)
        msgs = self.messages_for(chat_id)
        if chat and msgs:
            last = msgs[-1]
            if last.timestamp >= chat.timestamp:
                chat.preview_ack = last.ack
