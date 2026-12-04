from __future__ import annotations

from textual.widgets import Input


class MessageComposer(Input):
    """Single-line composer. Printable keys are consumed by the Input, so they can never
    trigger shortcuts; app shortcuts are all Ctrl/Fn/Esc chords."""

    def __init__(self) -> None:
        super().__init__(placeholder="Select a conversation to start typing", id="composer", select_on_focus=False)
