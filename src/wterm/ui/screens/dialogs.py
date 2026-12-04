from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from wterm.format import truncate


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("y", "yes", "Yes"), Binding("n,escape", "no", "No")]

    def __init__(self, title: str, body: str, yes: str = "Yes", no: str = "Cancel") -> None:
        super().__init__()
        self._title, self._body, self._yes, self._no = title, body, yes, no

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._title, id="dialog-title")
            yield Static(Text(self._body))
            with Horizontal(id="dialog-buttons"):
                yield Button(self._no, id="no")
                yield Button(self._yes, id="yes", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#yes", Button).focus()

    @on(Button.Pressed, "#yes")
    def action_yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#no")
    def action_no(self) -> None:
        self.dismiss(False)


class NewChatScreen(ModalScreen[str | None]):
    """Ctrl+N: pick a contact / existing chat, or type a phone number (with country code)."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self) -> None:
        super().__init__()
        self._targets: list[str] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Start a conversation", id="dialog-title")
            yield Input(placeholder="Name, or phone number with country code", id="new-input")
            yield OptionList(id="new-results")
            yield Static("Enter to open · Esc to cancel", id="new-hint")

    def on_mount(self) -> None:
        self.query_one("#new-input", Input).focus()
        self._refresh("")

    @on(Input.Changed, "#new-input")
    def _changed(self, event: Input.Changed) -> None:
        self._refresh(event.value)

    def _refresh(self, query: str) -> None:
        store = self.app.store
        results = self.query_one("#new-results", OptionList)
        results.clear_options()
        options: list[Option] = []
        self._targets = []
        q = query.strip()
        digits = "".join(ch for ch in q if ch.isdigit())
        if len(digits) >= 6 and len(digits) >= len(q.replace(" ", "").replace("+", "").replace("-", "")) - 0:
            options.append(Option(Text(f"Message +{digits}", style="bold green"), id=f"number:{digits}"))
            self._targets.append(f"number:{digits}")
        if q:
            for chat in store.sorted_chats(q)[:6]:
                options.append(Option(Text(truncate(store.chat_title(chat), 48)), id=f"chat:{chat.id}"))
                self._targets.append(f"chat:{chat.id}")
            for c in store.search_contacts(q)[:6]:
                options.append(Option(Text.assemble((truncate(c.name, 36), "bold"), (f"  +{c.number}", "dim")),
                                      id=f"contact:{c.id}"))
                self._targets.append(f"contact:{c.id}")
        results.display = bool(options)
        if options:
            results.add_options(options)
            results.highlighted = 0

    @on(Input.Submitted, "#new-input")
    def _submit(self) -> None:
        results = self.query_one("#new-results", OptionList)
        if results.display and results.highlighted is not None:
            self.dismiss(str(results.get_option_at_index(results.highlighted).id))

    @on(OptionList.OptionSelected, "#new-results")
    def _picked(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(str(event.option.id))

    def on_key(self, event) -> None:
        # let Up/Down move through the results while the input has focus
        results = self.query_one("#new-results", OptionList)
        if event.key == "down" and results.display:
            results.action_cursor_down()
            event.stop()
        elif event.key == "up" and results.display:
            results.action_cursor_up()
            event.stop()

    def action_cancel(self) -> None:
        self.dismiss(None)
