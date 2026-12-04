from __future__ import annotations

from datetime import datetime
from zlib import crc32

from rich.text import Text
from textual.binding import Binding
from textual.containers import Container, VerticalScroll
from textual.message import Message as TextualMessage
from textual.widgets import Static

from wterm.backend.models import Ack, Message
from wterm.backend.store import ChatStore
from wterm.format import ack_icon, clock, day_label, truncate

_SENDER_COLOURS = ["#53bdeb", "#e9a23b", "#ff7eb6", "#a78bfa", "#34d399", "#f87171", "#60a5fa", "#fbbf24"]


def sender_colour(sender_id: str) -> str:
    return _SENDER_COLOURS[crc32(sender_id.encode()) % len(_SENDER_COLOURS)]


def build_bubble(msg: Message, store: ChatStore, *, is_group: bool, ascii_mode: bool = False) -> Text:
    """Pure function: Message -> one styled Rich Text (kept separate so it can be unit-tested)."""
    out = Text(no_wrap=False)
    if is_group and not msg.from_me:
        out.append(store.sender_label(msg), style=f"bold {sender_colour(msg.sender_id or msg.chat_id)}")
        out.append("\n")
    if msg.forwarded:
        out.append("↪ Forwarded" if not ascii_mode else "> Forwarded", style="italic dim")
        out.append("\n")
    if msg.reply_to is not None:
        who = store.display_name(msg.reply_to.sender_id, None) if msg.reply_to.sender_id else "message"
        out.append("┃ " if not ascii_mode else "| ", style="green")
        out.append(f"{who}: ", style="bold dim")
        out.append(truncate(msg.reply_to.body or "[media]", 44), style="dim")
        out.append("\n")
    out.append(msg.text or " ")
    out.append("\u00a0\u00a0")
    out.append(clock(msg.timestamp), style="dim")
    if msg.from_me:
        colour = "red" if msg.ack == Ack.ERROR else ("#53bdeb" if msg.ack >= Ack.READ else "dim")
        out.append("\u00a0" + ack_icon(msg.ack, ascii_mode), style=colour)
    return out


class DayDivider(Static):
    pass


class Bubble(Static):
    pass


class MessageRow(Container):
    def __init__(self, msg: Message) -> None:
        super().__init__(classes="out" if msg.from_me else "in")
        self.msg = msg

    def compose(self):
        yield Bubble(self._build())

    def _build(self) -> Text:
        app = self.app
        chat = app.store.chats.get(self.msg.chat_id)
        return build_bubble(self.msg, app.store, is_group=bool(chat and chat.is_group), ascii_mode=app.wcfg.ascii_icons)

    def refresh_content(self, msg: Message) -> None:
        self.msg = msg
        self.query_one(Bubble).update(self._build())


class MessageList(VerticalScroll, can_focus=True):
    """Scrollable history. When focused, Up/Down select a message and 'r' replies to it."""

    BINDINGS = [
        Binding("up", "select_prev", "Prev", show=False),
        Binding("down", "select_next", "Next", show=False),
        Binding("r", "reply", "Reply", show=False),
        Binding("home", "scroll_home", show=False),
        Binding("end", "scroll_end_msgs", show=False),
    ]

    class ReplyRequested(TextualMessage):
        def __init__(self, msg: Message) -> None:
            super().__init__()
            self.msg = msg

    def __init__(self) -> None:
        super().__init__(id="messages")
        self._rows: dict[str, MessageRow] = {}
        self._order: list[str] = []
        self._selected: str | None = None
        self._last_day: str | None = None
        self.has_messages = False

    # ------------------------------------------------------------ rendering

    async def show_placeholder(self, text: str) -> None:
        await self.remove_children()
        self._rows.clear()
        self._order.clear()
        self._selected = None
        self._last_day = None
        self.has_messages = False
        await self.mount(Static(text, classes="placeholder"))

    async def render_messages(self, msgs: list[Message]) -> None:
        await self.remove_children()
        self._rows.clear()
        self._order.clear()
        self._selected = None
        self._last_day = None
        self.has_messages = bool(msgs)
        if not msgs:
            await self.mount(Static("No messages yet.\nType below to say hello.", classes="placeholder"))
            return
        widgets = []
        for m in msgs:
            widgets.extend(self._widgets_for(m))
        await self.mount_all(widgets)
        self.call_after_refresh(self.scroll_end, animate=False)

    def _widgets_for(self, msg: Message) -> list:
        out: list = []
        day = datetime.fromtimestamp(msg.timestamp).strftime("%Y-%m-%d") if msg.timestamp else ""
        if day and day != self._last_day:
            out.append(DayDivider(day_label(msg.timestamp)))
            self._last_day = day
        row = MessageRow(msg)
        self._rows[msg.id] = row
        self._order.append(msg.id)
        out.append(row)
        return out

    async def append_message(self, msg: Message) -> None:
        if msg.id in self._rows:
            self.refresh_message(msg)
            return
        if not self.has_messages:
            await self.remove_children()
            self.has_messages = True
        at_bottom = self.max_scroll_y - self.scroll_y <= 2
        await self.mount_all(self._widgets_for(msg))
        if at_bottom or msg.from_me:
            self.call_after_refresh(self.scroll_end, animate=False)

    def refresh_message(self, msg: Message) -> None:
        row = self._rows.get(msg.id)
        if row is not None:
            row.refresh_content(msg)

    async def remove_message(self, msg_id: str) -> None:
        row = self._rows.pop(msg_id, None)
        if row is not None:
            if msg_id in self._order:
                self._order.remove(msg_id)
            if self._selected == msg_id:
                self._selected = None
            await row.remove()

    def reveal(self, msg_id: str) -> None:
        row = self._rows.get(msg_id)
        if row is not None:
            self.call_after_refresh(self.scroll_to_widget, row, animate=False, top=True)

    # ------------------------------------------------------------ selection / reply

    def _select(self, msg_id: str | None) -> None:
        if self._selected and self._selected in self._rows:
            self._rows[self._selected].remove_class("selected")
        self._selected = msg_id
        if msg_id and msg_id in self._rows:
            row = self._rows[msg_id]
            row.add_class("selected")
            self.scroll_to_widget(row, animate=False)

    def on_focus(self) -> None:
        if self._order and self._selected is None:
            self._select(self._order[-1])

    def on_blur(self) -> None:
        if self._selected and self._selected in self._rows:
            self._rows[self._selected].remove_class("selected")
        self._selected = None

    def action_select_prev(self) -> None:
        if not self._order:
            return
        i = self._order.index(self._selected) if self._selected in self._order else len(self._order)
        self._select(self._order[max(0, i - 1)])

    def action_select_next(self) -> None:
        if not self._order:
            return
        i = self._order.index(self._selected) if self._selected in self._order else -1
        self._select(self._order[min(len(self._order) - 1, i + 1)])

    def action_scroll_end_msgs(self) -> None:
        if self._order:
            self._select(self._order[-1])

    def action_scroll_home(self) -> None:
        if self._order:
            self._select(self._order[0])

    def action_reply(self) -> None:
        if self._selected and self._selected in self._rows:
            msg = self._rows[self._selected].msg
            if not msg.id.startswith("local:"):
                self.post_message(self.ReplyRequested(msg))
