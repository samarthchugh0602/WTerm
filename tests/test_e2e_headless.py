"""Cross-platform full-stack test (runs on Windows too): the real Textual app, driven headlessly, talking to
the REAL bridge.js subprocess over the real pipe - with whatsapp-web.js replaced by the test stub.

This is the Windows-capable counterpart of test_e2e_pty.py (no pty needed). It exercises the actual
subprocess handling (CreateProcess flags, pipes, shutdown) on whatever OS runs it. It does NOT prove live
WhatsApp works.
"""
import asyncio
import shutil
from pathlib import Path

import pytest

from wterm.app import WTermApp
from wterm.backend.bridge import Bridge
from wterm.backend.models import ConnectionState
from wterm.config import bridge_has_deps, find_bridge_dir
from wterm.ui.widgets.message_list import MessageRow

BRIDGE = find_bridge_dir()
HOOK = Path(__file__).parent / "node_stub" / "hook.js"
pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not shutil.which("node") or BRIDGE is None or not bridge_has_deps(BRIDGE),
                                 reason="needs node and the bridge's npm packages (run `wterm setup`)")]


async def wait_until(pilot, cond, timeout=20.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if cond():
            return True
        await pilot.pause(0.1)
    return False


async def test_real_bridge_process_drives_the_ui_and_exits_cleanly(tmp_path):
    def factory(on_event):
        return Bridge([shutil.which("node"), "-r", str(HOOK), str(BRIDGE / "bridge.js")],
                      env={"WTERM_SESSION_DIR": str(tmp_path / "session")}, cwd=BRIDGE,
                      on_event=on_event, auto_restart=False)

    app = WTermApp(bridge_factory=factory)
    async with app.run_test(size=(120, 35)) as pilot:
        assert await wait_until(pilot, lambda: app.conn is ConnectionState.READY and app.store.chats)
        assert {c.id for c in app.store.chats.values()} >= {"a@c.us", "g@g.us"}
        assert app.store.chats["a@c.us"].unread == 2 or app.store.chats["a@c.us"].preview  # incoming + chat list
        app.open_target("a@c.us")
        assert await wait_until(pilot, lambda: len(app.chat_screen.messages.query(MessageRow)) >= 3)
        await pilot.press(*"hello")
        await pilot.press("enter")
        assert await wait_until(pilot, lambda: any(
            r.msg.body == "hello" and r.msg.from_me and not r.msg.id.startswith("local:")
            for r in app.chat_screen.messages.query(MessageRow)))
        proc = app.bridge._proc
        assert proc is not None and proc.returncode is None
    # leaving the app context ran on_unmount -> Bridge.stop(): the Node process must be gone
    assert proc.returncode is not None
