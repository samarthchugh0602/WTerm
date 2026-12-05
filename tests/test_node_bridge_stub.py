"""Runs the REAL bridge.js (protocol, serialisation, command handlers) against a scripted STUB of
whatsapp-web.js. This catches bugs in our JavaScript; it does not prove the real library or a real
WhatsApp account behave the same way. For live verification follow README 'Live verification'."""
import asyncio
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from wterm.backend.bridge import Bridge, BridgeRemoteError
from wterm.config import find_bridge_dir

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not shutil.which("node") or not find_bridge_dir() or
                                 not (find_bridge_dir() / "node_modules" / "qrcode-terminal").exists(),
                                 reason="node / bridge dependencies not installed")]
HOOK = str(Path(__file__).parent / "node_stub" / "hook.js")


def make(mode="normal", events=None, extra_env=None):
    d = find_bridge_dir()
    env = {"STUB_MODE": mode, "WTERM_SESSION_DIR": os.path.join(tempfile.gettempdir(), "wterm-stub-unused")}
    env.update(extra_env or {})
    return Bridge([shutil.which("node"), "-r", HOOK, str(d / "bridge.js")], env=env,
                  cwd=d, on_event=(events.append if events is not None else None), auto_restart=False)


async def until(cond, timeout=8.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if cond():
            return True
        await asyncio.sleep(0.03)
    return False


def states(events):
    return [e.data.get("state") for e in events if e.name == "state"]


async def test_login_flow_events_qr_then_ready():
    events = []
    b = make(events=events)
    await b.start()
    try:
        assert await until(lambda: "ready" in states(events))
        qr = [e for e in events if e.name == "qr"]
        assert qr and any(ch in qr[0].data["text"] for ch in "█▀▄")   # rendered by real qrcode-terminal
        assert "stub-pairing-payload" not in str(events)          # raw pairing payload is never forwarded
        s = states(events)
        assert s.index("qr") < s.index("authenticated") < s.index("ready")
        ready = [e for e in events if e.data.get("state") == "ready"][0]
        assert ready.data["me"] == {"name": "Tester", "number": "10000000000"}
    finally:
        await b.stop()


async def test_chats_contacts_messages_serialisation():
    events = []
    b = make(events=events)
    await b.start()
    try:
        assert await until(lambda: "ready" in states(events))
        chats = await b.request("get_chats", timeout=5)
        assert [c["id"] for c in chats] == ["a@c.us", "g@g.us", "old@c.us"]   # status@broadcast dropped, newest first
        a = chats[0]
        assert a["unread"] == 2 and a["pinned"] and a["last_message"]["body"] == "hey"
        assert chats[1]["is_group"] and chats[1]["last_message"] is None
        contacts = await b.request("get_contacts", timeout=5)
        assert [c["id"] for c in contacts] == ["a@c.us"]                    # no strangers, self or groups
        msgs = await b.request("get_messages", {"chat_id": "a@c.us", "limit": 50}, timeout=5)
        assert [m["id"] for m in msgs] == ["h1", "h3", "h4"]                # system notification filtered
        assert msgs[1]["from_me"] and msgs[1]["reply_to"]["id"] == "h1" and msgs[1]["chat_id"] == "a@c.us"
        assert msgs[2]["type"] == "image" and msgs[2]["has_media"]
        with pytest.raises(BridgeRemoteError, match="Chat not found"):
            await b.request("get_messages", {"chat_id": "missing@c.us"}, timeout=5)
    finally:
        await b.stop()


async def test_live_events_filtering_and_ack():
    events = []
    b = make(events=events)
    await b.start()
    try:
        assert await until(lambda: any(e.name == "message_ack" for e in events))
        got = {e.data["message"]["id"]: e.data["message"] for e in events if e.name == "message"}
        assert set(got) == {"in1", "grp1"}                         # status broadcast + system msgs filtered
        assert got["in1"]["chat_id"] == "a@c.us" and got["in1"]["sender_name"] == "Alice" and not got["in1"]["from_me"]
        assert got["grp1"]["chat_id"] == "g@g.us" and got["grp1"]["sender_id"] == "9198@c.us"
        ack = [e for e in events if e.name == "message_ack"][0].data
        assert ack["id"] == "in1" and ack["ack"] == 3
    finally:
        await b.stop()


async def test_send_reply_resolve_mark_read_logout_and_validation():
    events = []
    b = make(events=events)
    await b.start()
    try:
        assert await until(lambda: "ready" in states(events))
        sent = await b.request("send_message", {"chat_id": "a@c.us", "text": "héllo 👋"}, timeout=5)
        assert sent["from_me"] and sent["body"] == "héllo 👋" and sent["chat_id"] == "a@c.us" and sent["reply_to"] is None
        quoted = await b.request("send_message", {"chat_id": "a@c.us", "text": "re", "reply_to": "h1"}, timeout=5)
        assert quoted["reply_to"]["id"] == "h1"
        for bad in ({"chat_id": "a@c.us", "text": "   "}, {"text": "x"}, {"chat_id": "a@c.us"}):
            with pytest.raises(BridgeRemoteError):
                await b.request("send_message", bad, timeout=5)
        assert await b.request("mark_read", {"chat_id": "a@c.us"}, timeout=5) is True
        assert (await b.request("resolve_number", {"number": "+91 98765 43210"}, timeout=5))["id"] == "919876543210@c.us"
        assert await b.request("resolve_number", {"number": "5551234567"}, timeout=5) is None
        with pytest.raises(BridgeRemoteError, match="phone number"):
            await b.request("resolve_number", {"number": "12"}, timeout=5)
        with pytest.raises(BridgeRemoteError, match="unknown command"):
            await b.request("format_disk", timeout=5)
        assert await b.request("logout", timeout=5) is True
        assert await until(lambda: "logged_out" in states(events))
    finally:
        await b.stop()


async def test_commands_before_ready_are_rejected_cleanly():
    events = []
    b = make("qr_only", events=events)
    await b.start()
    try:
        assert await until(lambda: "qr" in states(events))
        with pytest.raises(BridgeRemoteError, match="not connected"):
            await b.request("get_chats", timeout=5)
        assert (await b.request("status", timeout=5))["state"] == "qr"
    finally:
        await b.stop()


async def test_missing_browser_is_reported_and_exits_without_restart():
    events = []
    b = make("nobrowser", events=events)
    await b.start()
    assert await until(lambda: any(e.name == "bridge" and e.data.get("state") == "failed" for e in events))
    fatal = [e for e in events if e.name == "fatal"][0]
    assert fatal.data["code"] == "browser_launch_failed"
    await b.stop()


async def test_graceful_shutdown_when_python_side_closes_stdin():
    events = []
    b = make(events=events)
    await b.start()
    assert await until(lambda: "ready" in states(events))
    proc = b._proc
    proc.stdin.close()                                            # simulate the UI process dying
    rc = await asyncio.wait_for(proc.wait(), 10)
    assert rc == 0                                                # bridge cleaned up and exited by itself
    await b.stop()


async def test_non_json_input_gets_protocol_error_not_a_crash():
    events = []
    b = make(events=events)
    await b.start()
    try:
        assert await until(lambda: "ready" in states(events))
        b._proc.stdin.write(b"this is not json\n")
        await b._proc.stdin.drain()
        assert await until(lambda: any(e.name == "protocol_error" for e in events))
        assert (await b.request("status", timeout=5))["state"] == "ready"
    finally:
        await b.stop()


# ---------------------------------------------------------------- which browser does the bridge launch?
# These pin PUPPETEER_EXECUTABLE_PATH so the result does not depend on whether *this machine* has Chrome.

def browser_events(events):
    return [e.data for e in events if e.name == "browser"]


async def run_until_browser(b, events):
    await b.start()
    assert await until(lambda: browser_events(events) and "ready" in states(events))


async def test_bundled_chrome_missing_uses_system_fallback_and_says_so(tmp_path):
    fallback = tmp_path / "chrome-fallback.exe"
    fallback.write_text("x")
    events = []
    b = make(events=events, extra_env={"PUPPETEER_EXECUTABLE_PATH": str(tmp_path / "no-such-chrome"),
                                       "WTERM_FALLBACK_BROWSER": str(fallback)})
    try:
        await run_until_browser(b, events)
        assert browser_events(events)[0] == {"source": "system", "path": str(fallback)}
        assert any("executable=chrome-fallback.exe" in line for line in b.stderr_tail)
    finally:
        await b.stop()


async def test_bundled_chrome_is_preferred_over_fallback(tmp_path):
    bundled, fallback = tmp_path / "bundled", tmp_path / "fallback"
    bundled.write_text("x")
    fallback.write_text("x")
    events = []
    b = make(events=events, extra_env={"PUPPETEER_EXECUTABLE_PATH": str(bundled), "WTERM_FALLBACK_BROWSER": str(fallback)})
    try:
        await run_until_browser(b, events)
        assert browser_events(events)[0]["source"] == "bundled"
        assert any("executable=" in line and "fallback" not in line for line in b.stderr_tail)
    finally:
        await b.stop()


async def test_explicit_browser_path_beats_everything(tmp_path):
    chosen = tmp_path / "mine"
    chosen.write_text("x")
    events = []
    b = make(events=events, extra_env={"WTERM_BROWSER_PATH": str(chosen), "WTERM_FALLBACK_BROWSER": str(chosen) + "-other"})
    try:
        await run_until_browser(b, events)
        assert browser_events(events)[0] == {"source": "configured", "path": str(chosen)}
    finally:
        await b.stop()


async def test_no_browser_anywhere_is_reported_as_none(tmp_path):
    events = []
    b = make(events=events, extra_env={"PUPPETEER_EXECUTABLE_PATH": str(tmp_path / "missing"),
                                       "WTERM_FALLBACK_BROWSER": str(tmp_path / "also-missing")})
    try:
        await run_until_browser(b, events)
        assert browser_events(events)[0] == {"source": "none", "path": None}
    finally:
        await b.stop()
