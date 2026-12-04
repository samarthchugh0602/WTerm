"""Small presentation helpers (kept free of Textual so they are easy to test)."""

from __future__ import annotations

from datetime import datetime

from rich.cells import cell_len

from wterm.backend.models import Ack

_ICONS = {
    "unicode": {Ack.ERROR: "!", Ack.PENDING: "o", Ack.SENT: "✓", Ack.DELIVERED: "✓✓", Ack.READ: "✓✓", Ack.PLAYED: "✓✓"},
    "ascii": {Ack.ERROR: "!", Ack.PENDING: "o", Ack.SENT: "v", Ack.DELIVERED: "vv", Ack.READ: "vv", Ack.PLAYED: "vv"},
}


def ack_icon(ack: Ack, ascii_mode: bool = False) -> str:
    return _ICONS["ascii" if ascii_mode else "unicode"][ack]


def clock(ts: float) -> str:
    """HH:MM in local time; empty for unknown timestamps."""
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def short_time(ts: float, now: datetime | None = None) -> str:
    """Chat-list timestamp: time today, 'Yesterday', weekday this week, else date."""
    if not ts:
        return ""
    now = now or datetime.now()
    then = datetime.fromtimestamp(ts)
    days = (now.date() - then.date()).days
    if days <= 0:
        return then.strftime("%H:%M")
    if days == 1:
        return "Yesterday"
    if days < 7:
        return then.strftime("%a")
    return then.strftime("%d/%m/%y")


def day_label(ts: float, now: datetime | None = None) -> str:
    now = now or datetime.now()
    then = datetime.fromtimestamp(ts)
    days = (now.date() - then.date()).days
    if days == 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    return then.strftime("%A, %d %B %Y")


def one_line(text: str) -> str:
    return " ".join(text.split())


def truncate(text: str, width: int) -> str:
    """Truncate to a terminal cell width, adding an ellipsis."""
    text = one_line(text)
    if width <= 0:
        return ""
    if cell_len(text) <= width:
        return text
    out = ""
    for ch in text:
        if cell_len(out + ch) > width - 1:
            break
        out += ch
    return out + "…"


def pad_between(left: str, right: str, width: int) -> str:
    """left ........ right, padded to width (right wins if space is tight)."""
    gap = width - cell_len(left) - cell_len(right)
    if gap < 1:
        left = truncate(left, max(1, width - cell_len(right) - 1))
        gap = max(1, width - cell_len(left) - cell_len(right))
    return left + " " * gap + right
