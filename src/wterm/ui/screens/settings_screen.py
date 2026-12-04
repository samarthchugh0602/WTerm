from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static, Switch

from wterm.config import Config, session_dir


class SettingsScreen(ModalScreen["Config | str | None"]):
    """F2. Result: a new Config (save), 'logout', or None (close)."""

    BINDINGS = [Binding("escape", "close", "Close")]

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._cfg = cfg

    def compose(self) -> ComposeResult:
        c = self._cfg
        with Vertical(id="dialog"):
            yield Label("Settings", id="dialog-title")
            with Horizontal(classes="setting-row"):
                yield Label("In-app notifications")
                yield Switch(c.notifications, id="s-notify")
            with Horizontal(classes="setting-row"):
                yield Label("Terminal bell on new message")
                yield Switch(c.use_terminal_bell, id="s-bell")
            with Horizontal(classes="setting-row"):
                yield Label("ASCII icons (old consoles)")
                yield Switch(c.ascii_icons, id="s-ascii")
            with Horizontal(classes="setting-row"):
                yield Label("Sidebar width (24-60)")
                yield Input(str(c.sidebar_width), id="s-width", type="integer", max_length=2)
            yield Static(
                Text(f"Session data lives in:\n{session_dir()}\nTreat it like a password: anyone with these files can "
                     f"use your WhatsApp session. WTerm does not encrypt them.", style="dim"),
                classes="warn",
            )
            with Horizontal(id="dialog-buttons"):
                yield Button("Log out…", id="logout", variant="error")
                yield Button("Close", id="close")
                yield Button("Save", id="save", variant="primary")

    @on(Button.Pressed, "#save")
    def _save(self) -> None:
        c = self._cfg
        c.notifications = self.query_one("#s-notify", Switch).value
        c.use_terminal_bell = self.query_one("#s-bell", Switch).value
        c.ascii_icons = self.query_one("#s-ascii", Switch).value
        try:
            c.sidebar_width = int(self.query_one("#s-width", Input).value)
        except ValueError:
            pass
        self.dismiss(c.normalise())

    @on(Button.Pressed, "#logout")
    def _logout(self) -> None:
        self.dismiss("logout")

    @on(Button.Pressed, "#close")
    def action_close(self) -> None:
        self.dismiss(None)
