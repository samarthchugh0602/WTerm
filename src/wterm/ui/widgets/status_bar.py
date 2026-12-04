from __future__ import annotations

from rich.cells import cell_len
from rich.text import Text
from textual.widgets import Static

from wterm.backend.models import ConnectionState

_LABELS = {
    ConnectionState.READY: ("●", "Connected", "green"),
    ConnectionState.STARTING: ("◌", "Connecting…", "yellow"),
    ConnectionState.LOADING: ("◌", "Loading WhatsApp…", "yellow"),
    ConnectionState.QR: ("◌", "Waiting for QR scan", "yellow"),
    ConnectionState.AUTHENTICATED: ("◌", "Syncing…", "yellow"),
    ConnectionState.RECONNECTING: ("◌", "Reconnecting…", "yellow"),
    ConnectionState.DISCONNECTED: ("○", "Disconnected", "red"),
    ConnectionState.OFFLINE: ("○", "Offline", "red"),
    ConnectionState.LOGGED_OUT: ("○", "Logged out", "red"),
    ConnectionState.AUTH_FAILURE: ("○", "Authentication failed", "red"),
}


def connection_label(state: ConnectionState, percent: int | None = None, ascii_mode: bool = False) -> tuple[str, str, str]:
    dot, text, colour = _LABELS.get(state, ("◌", state.value, "yellow"))
    if state is ConnectionState.LOADING and percent is not None:
        text = f"Loading WhatsApp… {percent}%"
    if ascii_mode:
        dot = "*" if dot == "●" else "o"
    return dot, text, colour


class StatusBar(Static):
    """Connection status, unread count and shortcut hints. Adapts to the terminal width."""

    HINTS_FULL = "↑↓ Chats  Enter Open  Esc Back  ^F Search  ^N New  ^R Refresh  F2 Settings  ^Q Quit"
    HINTS_MID = "^F Search  ^N New  ^R Refresh  ^Q Quit"
    HINTS_MIN = "^Q Quit"

    def __init__(self) -> None:
        super().__init__(id="status-bar")
        self._state = ConnectionState.STARTING
        self._percent: int | None = None
        self._unread = 0
        self._ascii = False
        self._extra = ""

    def set_status(self, state: ConnectionState, unread: int, percent: int | None = None,
                   ascii_mode: bool = False, extra: str = "") -> None:
        self._state, self._unread, self._percent, self._ascii, self._extra = state, unread, percent, ascii_mode, extra
        self.render_bar()

    def on_resize(self) -> None:
        self.render_bar()

    def render_bar(self) -> None:
        width = max(self.size.width - 2, 20)
        dot, label, colour = connection_label(self._state, self._percent, self._ascii)
        left = Text()
        left.append(f"{dot} ", style=colour)
        left.append(label, style=colour)
        unread = f"{self._unread} unread chat{'s' if self._unread != 1 else ''}" if self._unread else "No unread"
        left.append("  │  ", style="dim")
        left.append(unread, style="bold green" if self._unread else "")
        if self._extra:
            left.append("  │  ", style="dim")
            left.append(self._extra, style="yellow")
        for hints in (self.HINTS_FULL, self.HINTS_MID, self.HINTS_MIN):
            if cell_len(left.plain) + 3 + cell_len(hints) <= width:
                break
        else:
            hints = ""
        gap = max(1, width - cell_len(left.plain) - cell_len(hints))
        left.append(" " * gap)
        left.append(hints, style="dim")
        self.update(left)
