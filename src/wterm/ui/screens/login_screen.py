from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Label, Static


class LoginScreen(Screen):
    """Shown whenever WhatsApp asks for a QR scan (first run, or an expired/revoked session)."""

    def __init__(self, qr_text: str | None = None, reason: str = "") -> None:
        super().__init__()
        self._qr = qr_text or ""
        self._reason = reason

    def compose(self) -> ComposeResult:
        with Vertical(id="login-box"):
            yield Label("Link WTerm to your WhatsApp account", id="login-title")
            yield Static(self._steps(), id="login-steps")
            yield Static(self._qr_renderable(), id="login-qr")
            yield Static(
                "Unofficial client: not affiliated with or endorsed by WhatsApp/Meta.\n"
                "The QR code refreshes automatically. Ctrl+Q quits.",
                id="login-note",
            )

    def _steps(self) -> Text:
        t = Text()
        if self._reason:
            t.append(self._reason + "\n\n", style="yellow")
        t.append("1. Open WhatsApp on your phone\n")
        t.append("2. Settings (or ⋮ menu) ▸ Linked devices ▸ Link a device\n")
        t.append("3. Point the phone at the code below")
        return t

    def _qr_renderable(self) -> Text:
        if not self._qr:
            return Text("Waiting for WhatsApp Web to produce a QR code…\n(the first start can take up to a minute)")
        lines = self._qr.rstrip("\n").splitlines()
        need_w = max((len(line) for line in lines), default=0) + 12
        need_h = len(lines) + 12
        # qrcode-terminal draws LIGHT modules as foreground blocks on a DARK background: keep it white-on-black
        out = Text("\n".join(lines), no_wrap=True, style="white on black")
        size = self.app.size
        if size.width < need_w or size.height < need_h:
            out.append(f"\n\nTerminal too small for a reliable scan: enlarge the window to about {need_w}x{need_h} "
                       f"or reduce the font size.", style="bold red")
        return out

    def set_qr(self, text: str) -> None:
        self._qr = text
        self.query_one("#login-qr", Static).update(self._qr_renderable())

    def set_reason(self, reason: str) -> None:
        self._reason = reason
        self.query_one("#login-steps", Static).update(self._steps())
