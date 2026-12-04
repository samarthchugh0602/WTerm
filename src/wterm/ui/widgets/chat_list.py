from __future__ import annotations

from dataclasses import dataclass

from rich.cells import cell_len
from rich.text import Text
from textual.widgets import OptionList
from textual.widgets.option_list import Option, OptionDoesNotExist

from wterm.backend.models import Chat, Contact
from wterm.format import ack_icon, short_time, truncate


@dataclass(slots=True)
class ChatRow:
    """One entry in the list: an existing conversation or a contact without one yet."""

    id: str
    title: str
    chat: Chat | None = None
    contact: Contact | None = None


def build_prompt(row: ChatRow, width: int, ascii_mode: bool = False) -> Text:
    """Two lines: 'name .... time' / 'preview .... unread-badge'."""
    width = max(width, 12)
    out = Text(no_wrap=True, overflow="ellipsis")
    chat = row.chat
    if chat is None:
        number = row.contact.number if row.contact else ""
        out.append(truncate(row.title, width), style="bold")
        out.append("\n")
        out.append(truncate(f"+{number}  ·  start new chat" if number else "start new chat", width), style="dim")
        return out

    when = short_time(chat.timestamp)
    unread = chat.unread
    name = truncate(row.title, max(4, width - cell_len(when) - 1))
    out.append(name, style="bold")
    out.append(" " * max(1, width - cell_len(name) - cell_len(when)))
    out.append(when, style="bold green" if unread else "dim")
    out.append("\n")

    prefix = ""
    if chat.preview_from_me and chat.preview:
        prefix = ack_icon(chat.preview_ack, ascii_mode) + " "
    badge = f" {unread if unread < 100 else '99+'} " if unread else ""
    room = max(1, width - cell_len(prefix) - cell_len(badge) - (1 if badge else 0))
    preview = truncate(chat.preview or "No messages yet", room)
    if prefix:
        out.append(prefix, style="dim cyan" if chat.preview_ack >= 3 else "dim")
    out.append(preview, style="" if unread else "dim")
    if badge:
        out.append(" " * max(1, width - cell_len(prefix) - cell_len(preview) - cell_len(badge)))
        out.append(badge, style="bold black on green")
    return out


class ChatList(OptionList):
    """Selectable conversation list. Up/Down/Enter are native OptionList behaviour."""

    def __init__(self) -> None:
        super().__init__(id="chat-list")
        self._rows: list[ChatRow] = []
        self._header_before_contacts = False
        self.ascii_mode = False

    @property
    def rows(self) -> list[ChatRow]:
        return self._rows

    def _content_width(self) -> int:
        return max(self.size.width - 4, 12)

    def set_rows(self, rows: list[ChatRow], contacts_header: bool = False) -> None:
        previous = self.highlighted_option.id if self.highlighted_option is not None else None
        self._rows = rows
        self._header_before_contacts = contacts_header
        self._rebuild(previous)

    def on_resize(self) -> None:
        if self._rows:
            previous = self.highlighted_option.id if self.highlighted_option is not None else None
            self._rebuild(previous)

    def _rebuild(self, keep_id: str | None) -> None:
        width = self._content_width()
        options: list[Option] = []
        header_done = False
        for row in self._rows:
            if row.chat is None and self._header_before_contacts and not header_done:
                options.append(Option(Text("Contacts", style="bold green"), id="header:contacts", disabled=True))
                header_done = True
            oid = row.id if row.chat is not None else f"contact:{row.id}"
            options.append(Option(build_prompt(row, width, self.ascii_mode), id=oid))
        self.clear_options()
        if options:
            self.add_options(options)
            target = 0
            if keep_id is not None:
                try:
                    target = self.get_option_index(keep_id)
                except OptionDoesNotExist:
                    target = next((i for i, o in enumerate(options) if not o.disabled), 0)
            else:
                target = next((i for i, o in enumerate(options) if not o.disabled), 0)
            self.highlighted = target

    def first_openable_id(self) -> str | None:
        for i in range(self.option_count):
            opt = self.get_option_at_index(i)
            if not opt.disabled and opt.id:
                return str(opt.id)
        return None
