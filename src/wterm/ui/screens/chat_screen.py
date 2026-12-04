from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Input, OptionList, Static

from wterm.backend.models import Chat, Message, number_from_id
from wterm.format import truncate
from wterm.ui.widgets.chat_list import ChatList, ChatRow
from wterm.ui.widgets.message_composer import MessageComposer
from wterm.ui.widgets.message_list import MessageList
from wterm.ui.widgets.status_bar import StatusBar, connection_label

NARROW_WIDTH = 80


class SearchInput(Input):
    BINDINGS = [Binding("down", "to_list", "Results", show=False)]

    def __init__(self) -> None:
        super().__init__(placeholder="Search chats and contacts (Ctrl+F)", id="search")

    def action_to_list(self) -> None:
        self.screen.query_one(ChatList).focus()


class ChatScreen(Screen):
    # Priority bindings are all Ctrl chords, so ordinary typing in the composer can never fire them.
    BINDINGS = [
        Binding("ctrl+f", "search", "Search", priority=True),
        Binding("ctrl+n", "new_chat", "New chat", priority=True),
        Binding("ctrl+r", "refresh", "Refresh", priority=True),
        Binding("f2", "settings", "Settings", priority=True),
        Binding("ctrl+b", "older", "Older messages", priority=True),
        Binding("escape", "back", "Back"),
        Binding("pageup", "page_up", "Scroll up", show=False),
        Binding("pagedown", "page_down", "Scroll down", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.reply_to: Message | None = None
        self.narrow = False
        self.add_class("no-chat")

    # ------------------------------------------------------------ composition

    def compose(self) -> ComposeResult:
        with Horizontal(id="main"):
            with Vertical(id="sidebar"):
                yield Static(self._logo(), id="logo")
                yield SearchInput()
                yield ChatList()
                yield Static("", id="chats-empty")
            with Vertical(id="conversation"):
                with Horizontal(id="chat-header"):
                    yield Static("WTerm", id="chat-title")
                    yield Static("", id="chat-sub")
                yield MessageList()
                yield Static("", id="reply-banner")
                with Vertical(id="composer-box"):
                    yield MessageComposer()
        yield StatusBar()

    @staticmethod
    def _logo() -> Text:
        t = Text()
        t.append("◉ ", style="bold green")
        t.append("W", style="bold green")
        t.append("Term", style="bold")
        t.append("  unofficial", style="dim italic")
        return t

    async def on_mount(self) -> None:
        self.chat_list.ascii_mode = self.app.wcfg.ascii_icons
        await self.messages.show_placeholder("Select a conversation\nto start messaging")
        self.apply_layout()
        self.refresh_all()
        self.chat_list.focus()

    # ------------------------------------------------------------ accessors

    @property
    def chat_list(self) -> ChatList:
        return self.query_one(ChatList)

    @property
    def messages(self) -> MessageList:
        return self.query_one(MessageList)

    @property
    def composer(self) -> MessageComposer:
        return self.query_one(MessageComposer)

    @property
    def search(self) -> SearchInput:
        return self.query_one(SearchInput)

    # ------------------------------------------------------------ layout

    def on_resize(self) -> None:
        self.apply_layout()

    def apply_layout(self) -> None:
        width = self.size.width
        self.narrow = width < NARROW_WIDTH
        self.set_class(self.narrow, "narrow")
        sidebar = self.query_one("#sidebar")
        if self.narrow:
            sidebar.styles.width = "100%"
        else:
            sidebar.styles.width = max(24, min(self.app.wcfg.sidebar_width, int(width * 0.45)))

    # ------------------------------------------------------------ refreshing

    def refresh_all(self) -> None:
        self.refresh_chat_list()
        self.refresh_status()

    def refresh_chat_list(self) -> None:
        if not self.is_mounted:
            return
        app: Any = self.app
        store = app.store
        query = self.search.value
        rows = [ChatRow(c.id, store.chat_title(c), chat=c) for c in store.sorted_chats(query)]
        contacts = store.search_contacts(query)[:30] if query.strip() else []
        rows += [ChatRow(c.id, c.name or f"+{c.number}", contact=c) for c in contacts]
        self.chat_list.ascii_mode = app.wcfg.ascii_icons
        self.chat_list.set_rows(rows, contacts_header=bool(contacts))
        empty = self.query_one("#chats-empty", Static)
        self.chat_list.display = bool(rows)
        empty.display = not rows
        self.chat_list.loading = app.loading_chats and not rows
        if not rows:
            if query.strip():
                empty.update(Text(f"No chats or contacts match\n“{truncate(query, 24)}”"))
            else:
                empty.update(Text(app.empty_reason()))

    def refresh_status(self) -> None:
        if not self.is_mounted:
            return
        app: Any = self.app
        self.query_one(StatusBar).set_status(
            app.conn, app.store.unread_chat_count(), app.load_percent, app.wcfg.ascii_icons, app.status_extra
        )
        self.refresh_header()

    def refresh_header(self) -> None:
        app: Any = self.app
        chat = app.store.chats.get(app.store.active_chat_id or "")
        _, label, _ = connection_label(app.conn, app.load_percent, app.wcfg.ascii_icons)
        title = self.query_one("#chat-title", Static)
        sub = self.query_one("#chat-sub", Static)
        if chat is None:
            title.update("WTerm")
            sub.update(label)
            return
        title.update(Text(app.store.chat_title(chat), style="bold"))
        who = "group" if chat.is_group else f"+{number_from_id(chat.id)}"
        sub.update(Text(f"{who}  ·  {label}"))

    def set_chat_open(self, is_open: bool) -> None:
        self.set_class(is_open, "chat-open")
        self.set_class(not is_open, "no-chat")

    def show_chat_opened(self, chat: Chat) -> None:
        self.set_chat_open(True)
        self.composer.placeholder = "Type a message · Enter to send · Esc for chats"
        self.clear_reply()
        self.refresh_status()
        self.composer.focus()

    # ------------------------------------------------------------ reply banner

    def set_reply(self, msg: Message) -> None:
        self.reply_to = msg
        store = self.app.store
        banner = self.query_one("#reply-banner", Static)
        banner.update(Text.assemble(("↩ Replying to ", "dim"), (store.sender_label(msg), "bold green"),
                                    (": " + truncate(msg.text, 60), "dim"), ("   Esc cancels", "dim italic")))
        banner.add_class("active")
        self.composer.focus()

    def clear_reply(self) -> None:
        self.reply_to = None
        self.query_one("#reply-banner", Static).remove_class("active")

    # ------------------------------------------------------------ events

    @on(Input.Changed, "#search")
    def _search_changed(self) -> None:
        self.refresh_chat_list()

    @on(Input.Submitted, "#search")
    def _search_submitted(self) -> None:
        target = self.chat_list.first_openable_id()
        if target:
            self.app.open_target(target)

    @on(OptionList.OptionSelected, "#chat-list")
    def _chat_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            self.app.open_target(str(event.option.id))

    @on(Input.Submitted, "#composer")
    def _send(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text:
            return
        reply = self.reply_to
        self.composer.value = ""
        self.clear_reply()
        self.app.run_worker(self.app.send_message(text, reply), group="send", exclusive=False)

    @on(MessageList.ReplyRequested)
    def _reply_requested(self, event: MessageList.ReplyRequested) -> None:
        self.set_reply(event.msg)

    # ------------------------------------------------------------ actions

    def action_search(self) -> None:
        if self.narrow:
            self.set_chat_open(False)
        self.search.focus()
        self.search.action_end()

    def action_new_chat(self) -> None:
        self.app.start_new_chat_dialog()

    def action_refresh(self) -> None:
        self.app.run_worker(self.app.refresh_everything(), group="refresh", exclusive=True)

    def action_settings(self) -> None:
        self.app.open_settings()

    def action_older(self) -> None:
        self.app.run_worker(self.app.load_older(), group="older", exclusive=True)

    def action_back(self) -> None:
        if self.search.has_focus:
            if self.search.value:
                self.search.value = ""
            self.chat_list.focus()
            return
        if self.reply_to is not None:
            self.clear_reply()
            return
        if self.narrow and self.has_class("chat-open"):
            self.set_chat_open(False)
            self.app.close_active_chat()
        self.chat_list.focus()

    def action_page_up(self) -> None:
        if self.messages.scroll_y <= 0 and self.messages.has_messages:
            self.action_older()
        else:
            self.messages.scroll_page_up(animate=False)

    def action_page_down(self) -> None:
        self.messages.scroll_page_down(animate=False)
