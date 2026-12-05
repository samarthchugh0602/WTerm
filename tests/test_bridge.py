"""Unit tests for the bridge supervisor using an in-process fake - no real subprocess."""
import asyncio
from pathlib import Path

import pytest

from wterm.backend import bridge as bridge_mod
from wterm.backend.bridge import Bridge, BridgeNotRunning, BridgeSetupError, build_command, redact
from wterm.backend.events import Event
from wterm.config import Config


def test_redact_hides_token_like_strings():
    token = "A" * 20 + "b" * 30 + "==,xyz@abc"
    assert "<redacted>" in redact(f"qr payload {token} end")
    assert redact("short normal log line") == "short normal log line"


async def test_request_when_not_running_raises():
    b = Bridge(["does-not-matter"])
    with pytest.raises(BridgeNotRunning):
        await b.request("status")


async def test_missing_executable_reports_failed_event():
    events = []
    b = Bridge(["/definitely/not/a/real/binary"], on_event=events.append)
    await b.start()
    await asyncio.wait_for(b._supervisor, 5)
    assert any(e.name == "bridge" and e.data.get("state") == "failed" for e in events)


async def test_handler_exception_does_not_kill_dispatch():
    calls = []

    def bad(ev: Event):
        calls.append(ev.name)
        raise RuntimeError("ui bug")

    b = Bridge(["x"], on_event=bad)
    await b._dispatch(Event("a"))
    await b._dispatch(Event("b"))
    assert calls == ["a", "b"]


async def test_handle_line_variants():
    events = []
    b = Bridge(["x"], on_event=events.append)
    await b._handle_line(b"junk\n")
    await b._handle_line(b"\n")                         # blank: ignored silently
    await b._handle_line(b'{"event":"state","state":"qr"}\n')
    assert b.malformed_lines == 1
    names = [e.name for e in events]
    assert names == ["bridge", "state"]


async def test_response_without_pending_request_is_ignored():
    b = Bridge(["x"])
    await b._handle_line(b'{"id": 999, "ok": true, "result": 1}\n')  # must not raise


def test_build_command_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(bridge_mod, "find_node", lambda: None)
    with pytest.raises(BridgeSetupError, match="Node.js"):
        build_command(Config())
    monkeypatch.setattr(bridge_mod, "find_node", lambda: "/usr/bin/node")
    monkeypatch.setattr(bridge_mod, "find_bridge_dir", lambda: tmp_path)
    (tmp_path / "bridge.js").write_text("//")
    with pytest.raises(BridgeSetupError, match="wterm setup"):
        build_command(Config())


def test_build_command_passes_session_dir_and_browser(monkeypatch, tmp_path, isolated_home):
    (tmp_path / "node_modules" / "whatsapp-web.js").mkdir(parents=True)
    (tmp_path / "bridge.js").write_text("//")
    monkeypatch.setattr(bridge_mod, "find_node", lambda: "/usr/bin/node")
    monkeypatch.setattr(bridge_mod, "find_bridge_dir", lambda: tmp_path)
    argv, env, cwd = build_command(Config(browser_path="/opt/chrome"))
    assert argv[0] == "/usr/bin/node" and argv[1].endswith("bridge.js")
    assert env["WTERM_SESSION_DIR"] == str(isolated_home / "session")
    assert env["WTERM_BROWSER_PATH"] == "/opt/chrome"


def _ready_bridge(monkeypatch, tmp_path):
    (tmp_path / "node_modules" / "whatsapp-web.js").mkdir(parents=True)
    (tmp_path / "bridge.js").write_text("//")
    monkeypatch.setattr(bridge_mod, "find_node", lambda: "/usr/bin/node")
    monkeypatch.setattr(bridge_mod, "find_bridge_dir", lambda: tmp_path)


def test_build_command_offers_system_browser_as_fallback_only(monkeypatch, tmp_path):
    _ready_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(bridge_mod, "find_system_browser", lambda: Path("/opt/edge"))
    _, env, _ = build_command(Config())
    assert env["WTERM_FALLBACK_BROWSER"] == str(Path("/opt/edge")) and "WTERM_BROWSER_PATH" not in env


def test_build_command_fallback_can_be_disabled_and_explicit_path_wins(monkeypatch, tmp_path):
    _ready_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(bridge_mod, "find_system_browser", lambda: Path("/opt/edge"))
    _, env, _ = build_command(Config(system_browser_fallback=False))
    assert "WTERM_FALLBACK_BROWSER" not in env
    _, env, _ = build_command(Config(browser_path="/opt/mine"))
    assert env["WTERM_BROWSER_PATH"] == "/opt/mine" and "WTERM_FALLBACK_BROWSER" not in env
