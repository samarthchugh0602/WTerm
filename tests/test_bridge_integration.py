"""Integration tests: real asyncio subprocess + real JSON-lines framing, but a FAKE bridge.

These prove the Python plumbing (framing, timeouts, crash recovery, garbage handling).
They do NOT prove anything about live WhatsApp. Run with:  pytest -m integration
"""
import asyncio
import sys
from pathlib import Path

import pytest

from wterm.backend.bridge import Bridge, BridgeNotRunning, BridgeRemoteError, BridgeTimeout

pytestmark = pytest.mark.integration
FAKE = str(Path(__file__).parent / "fake_bridge.py")


def make(mode="normal", events=None, **kw):
    env = {"FAKE_MODE": mode}
    env.update(kw.pop("env", {}))
    return Bridge([sys.executable, FAKE], env=env, on_event=(events.append if events is not None else None),
                  backoff_base=0.05, **kw)


async def wait_for(cond, timeout=8.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


async def test_handshake_ready_and_roundtrip():
    events = []
    b = make(events=events)
    await b.start()
    try:
        assert await b.wait_hello(5)
        assert await wait_for(lambda: any(e.name == "state" and e.data.get("state") == "ready" for e in events))
        assert await b.request("echo", {"text": "héllo 👋\nline2"}, timeout=5) == {"text": "héllo 👋\nline2"}
    finally:
        await b.stop()
    assert not b.running


async def test_remote_error_and_unknown_command():
    b = make()
    await b.start()
    try:
        await b.wait_hello(5)
        with pytest.raises(BridgeRemoteError, match="boom"):
            await b.request("fail", timeout=5)
        with pytest.raises(BridgeRemoteError, match="unknown command"):
            await b.request("nope", timeout=5)
    finally:
        await b.stop()


async def test_concurrent_requests_are_correlated():
    b = make()
    await b.start()
    try:
        await b.wait_hello(5)
        results = await asyncio.gather(*(b.request("echo", {"n": i}, timeout=5) for i in range(25)))
        assert [r["n"] for r in results] == list(range(25))
    finally:
        await b.stop()


async def test_timeout_does_not_wedge_the_bridge():
    b = make()
    await b.start()
    try:
        await b.wait_hello(5)
        with pytest.raises(BridgeTimeout):
            await b.request("slow", {"seconds": 3}, timeout=0.3)
    finally:
        await b.stop(timeout=1)


async def test_very_large_response_line():
    b = make()
    await b.start()
    try:
        await b.wait_hello(5)
        res = await b.request("big", {"size": 3_000_000}, timeout=15)
        assert len(res) == 3_000_000
    finally:
        await b.stop()


async def test_garbage_output_is_survived():
    events = []
    b = make("garbage", events=events)
    await b.start()
    try:
        assert await b.wait_hello(5)
        assert await b.request("echo", {"ok": 1}, timeout=5) == {"ok": 1}
        assert b.malformed_lines >= 2
        assert any(e.name == "bridge" and e.data.get("state") == "malformed" for e in events)
    finally:
        await b.stop()


async def test_push_events_are_delivered():
    events = []
    b = make(events=events)
    await b.start()
    try:
        await b.wait_hello(5)
        await b.request("emit", {"message": {"id": "m1", "chat_id": "c@c.us"}}, timeout=5)
        assert await wait_for(lambda: any(e.name == "message" for e in events))
    finally:
        await b.stop()


async def test_crash_is_detected_and_bridge_restarts(tmp_path):
    events = []
    b = make("crash_once", events=events, env={"FAKE_FLAG": str(tmp_path / "flag")})
    await b.start()
    try:
        assert await wait_for(lambda: any(e.data.get("state") == "restarting" for e in events if e.name == "bridge"))
        assert await wait_for(lambda: sum(1 for e in events if e.name == "state" and e.data.get("state") == "ready") >= 1)
        assert await b.request("echo", {"a": 1}, timeout=5) == {"a": 1}
        assert b.restarts == 1
    finally:
        await b.stop()


async def test_pending_request_fails_when_process_dies():
    b = make()
    await b.start()
    try:
        await b.wait_hello(5)
        with pytest.raises(BridgeNotRunning):
            await b.request("die", timeout=5)
    finally:
        await b.stop()


async def test_gives_up_after_max_restarts():
    events = []
    b = make("always_crash", events=events, max_restarts=2)
    await b.start()
    assert await wait_for(lambda: any(e.name == "bridge" and e.data.get("state") == "failed" for e in events))
    await b.stop()
    assert b.restarts == 2


async def test_browser_failure_is_not_retried():
    events = []
    b = make("fatal_browser", events=events)
    await b.start()
    assert await wait_for(lambda: any(e.name == "bridge" and e.data.get("state") == "failed" for e in events))
    await b.stop()
    assert b.restarts == 0
    assert any(e.name == "fatal" and e.data.get("code") == "browser_launch_failed" for e in events)


async def test_protocol_version_mismatch_stops_bridge():
    events = []
    b = make("bad_protocol", events=events)
    await b.start()
    assert await wait_for(lambda: any(e.data.get("error", "").startswith("bridge protocol") for e in events if e.name == "bridge"))
    await b.stop()
    assert b.restarts == 0
