"""Async supervisor for the Node.js WhatsApp bridge subprocess.

* never blocks the event loop (asyncio subprocess + streams)
* request/response correlation by id with timeouts
* malformed lines are counted and skipped, never fatal
* unexpected exits are detected; the bridge is restarted with exponential back-off
* nothing sensitive is logged (stderr is redacted, bodies/QR data never reach the log)
"""

from __future__ import annotations

import asyncio
import collections
import inspect
import logging
import os
import re
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from wterm.backend.events import (
    EV_BRIDGE,
    EV_FATAL,
    EV_HELLO,
    PROTOCOL_VERSION,
    Event,
    ProtocolError,
    Response,
    decode_line,
    encode_request,
)
from wterm.config import Config, bridge_has_deps, find_bridge_dir, find_node, find_system_browser, session_dir

log = logging.getLogger("wterm.bridge")

STREAM_LIMIT = 32 * 1024 * 1024  # one JSON line (e.g. a big chat list) may be large
NO_RESTART_FATAL = {"browser_launch_failed", "init_failed"}

_SECRETISH = re.compile(r"[A-Za-z0-9+/=_,@:.\-]{40,}")


def redact(text: str) -> str:
    """Strip long token-like strings (pairing payloads, keys) before logging."""
    return _SECRETISH.sub("<redacted>", text)


class BridgeError(Exception):
    pass


class BridgeSetupError(BridgeError):
    """Node/bridge prerequisites are missing."""


class BridgeNotRunning(BridgeError):
    pass


class BridgeTimeout(BridgeError):
    pass


class BridgeRemoteError(BridgeError):
    """The bridge answered with ok:false."""


EventCallback = Callable[[Event], "Awaitable[None] | None"]


def build_command(config: Config) -> tuple[list[str], dict[str, str], Path]:
    """Return (argv, env overrides, cwd) for the real WhatsApp bridge."""
    node = find_node()
    if not node:
        raise BridgeSetupError("Node.js was not found on PATH. Install Node.js 18+ from https://nodejs.org, "
                               "then open a NEW terminal window.")
    bridge_dir = find_bridge_dir()
    if not bridge_dir:
        raise BridgeSetupError("bridge.js was not found. Run `wterm setup`, or set WTERM_BRIDGE_DIR to the "
                               "folder that contains bridge.js.")
    if not bridge_has_deps(bridge_dir):
        raise BridgeSetupError(f"The bridge's npm packages are not installed in {bridge_dir}. "
                               "Run `wterm setup` (or `npm ci` in that folder).")
    env = {
        "WTERM_SESSION_DIR": str(session_dir()),
        "WTERM_CHAT_LIMIT": str(config.chat_limit),
    }
    browser = os.environ.get("WTERM_BROWSER_PATH") or config.browser_path
    if browser:
        env["WTERM_BROWSER_PATH"] = browser
    elif config.system_browser_fallback:
        fallback = find_system_browser()
        if fallback:
            env["WTERM_FALLBACK_BROWSER"] = str(fallback)
    return [node, str(bridge_dir / "bridge.js")], env, bridge_dir


class Bridge:
    def __init__(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: str | Path | None = None,
        on_event: EventCallback | None = None,
        auto_restart: bool = True,
        max_restarts: int = 5,
        backoff_base: float = 1.0,
    ) -> None:
        self.command = command
        self.env = env or {}
        self.cwd = str(cwd) if cwd else None
        self.on_event = on_event
        self.auto_restart = auto_restart
        self.max_restarts = max_restarts
        self.backoff_base = backoff_base

        self.malformed_lines = 0
        self.restarts = 0
        self.stderr_tail: collections.deque[str] = collections.deque(maxlen=20)

        self._proc: asyncio.subprocess.Process | None = None
        self._supervisor: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._next_id = 0
        self._hello = asyncio.Event()
        self._closing = False
        self._no_restart = False
        self._gave_up = False

    # ------------------------------------------------------------ lifecycle

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self) -> None:
        if self._supervisor and not self._supervisor.done():
            return
        self._closing = False
        self._gave_up = False
        self._no_restart = False
        self.restarts = 0
        self._supervisor = asyncio.create_task(self._supervise(), name="wterm-bridge-supervisor")

    async def wait_hello(self, timeout: float = 20.0) -> bool:
        try:
            await asyncio.wait_for(self._hello.wait(), timeout)
            return True
        except TimeoutError:
            return False

    async def stop(self, timeout: float = 8.0) -> None:
        """Graceful shutdown: ask Node to destroy the browser, then escalate to a hard kill."""
        self._closing = True
        proc = self._proc
        if proc is not None and proc.returncode is None:
            try:
                await self.request("shutdown", timeout=3.0)
            except BridgeError:
                pass
            try:
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
            except OSError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout)
            except TimeoutError:
                await self._kill_tree(proc)
        sup = self._supervisor
        if sup is not None:
            try:
                await asyncio.wait_for(sup, 5.0)
            except (TimeoutError, asyncio.CancelledError):
                sup.cancel()
                try:
                    await sup
                except (asyncio.CancelledError, Exception):
                    pass
        self._fail_pending(BridgeNotRunning("bridge stopped"))

    async def _kill_tree(self, proc: asyncio.subprocess.Process) -> None:
        log.warning("bridge did not exit in time; killing process tree")
        try:
            if sys.platform == "win32":
                killer = await asyncio.create_subprocess_exec(
                    "taskkill", "/PID", str(proc.pid), "/T", "/F",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )
                await killer.wait()
            else:
                proc.kill()
            await asyncio.wait_for(proc.wait(), 5.0)
        except (ProcessLookupError, TimeoutError, OSError):
            pass

    # ------------------------------------------------------------ requests

    async def request(self, cmd: str, args: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
        proc = self._proc
        if proc is None or proc.returncode is not None or proc.stdin is None or proc.stdin.is_closing():
            raise BridgeNotRunning("the WhatsApp bridge is not running")
        self._next_id += 1
        rid = self._next_id
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            proc.stdin.write(encode_request(rid, cmd, args))
            await proc.stdin.drain()
            return await asyncio.wait_for(fut, timeout)
        except TimeoutError:
            raise BridgeTimeout(f"'{cmd}' timed out after {timeout:.0f}s") from None
        except (BrokenPipeError, ConnectionResetError):
            raise BridgeNotRunning("the WhatsApp bridge closed the connection") from None
        finally:
            self._pending.pop(rid, None)

    def _fail_pending(self, exc: Exception) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(exc)
        self._pending.clear()

    # ------------------------------------------------------------ supervision

    async def _supervise(self) -> None:
        attempt = 0
        loop = asyncio.get_running_loop()
        while not self._closing:
            try:
                await self._spawn()
            except (OSError, ValueError) as exc:
                await self._notify(EV_BRIDGE, state="failed", error=f"could not start bridge: {exc}")
                return
            started = loop.time()
            await self._pump()
            rc = await self._proc.wait() if self._proc else -1
            self._fail_pending(BridgeNotRunning("the WhatsApp bridge exited"))
            if self._closing:
                break
            await self._notify(EV_BRIDGE, state="exited", exit_code=rc, stderr_tail=list(self.stderr_tail)[-5:])
            if loop.time() - started > 60:
                attempt = 0
            attempt += 1
            if self._no_restart or rc in (0, 3) or not self.auto_restart or attempt > self.max_restarts:
                self._gave_up = True
                await self._notify(EV_BRIDGE, state="failed", exit_code=rc,
                                   error="the WhatsApp bridge stopped and will not be restarted")
                return
            delay = min(self.backoff_base * 2 ** (attempt - 1), 30.0)
            self.restarts += 1
            await self._notify(EV_BRIDGE, state="restarting", attempt=attempt, delay=delay)
            await asyncio.sleep(delay)

    async def _spawn(self) -> None:
        self._hello.clear()
        env = dict(os.environ)
        env.update(self.env)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
        self._proc = await asyncio.create_subprocess_exec(
            *self.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            cwd=self.cwd,
            limit=STREAM_LIMIT,
            **kwargs,
        )
        log.info("bridge started (pid %s)", self._proc.pid)

    async def _pump(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None and proc.stderr is not None
        err_task = asyncio.create_task(self._drain_stderr(proc.stderr))
        try:
            while True:
                try:
                    raw = await proc.stdout.readline()
                except ValueError:  # a single line exceeded STREAM_LIMIT
                    await self._malformed("line too long")
                    continue
                if not raw:
                    break
                await self._handle_line(raw)
        finally:
            err_task.cancel()
            try:
                await err_task
            except asyncio.CancelledError:
                pass

    async def _drain_stderr(self, stream: asyncio.StreamReader) -> None:
        while True:
            try:
                raw = await stream.readline()
            except ValueError:
                continue
            if not raw:
                return
            line = redact(raw.decode("utf-8", errors="replace").rstrip())
            if line:
                self.stderr_tail.append(line)
                log.debug("bridge stderr: %s", line)

    async def _handle_line(self, raw: bytes) -> None:
        try:
            item = decode_line(raw)
        except ProtocolError as exc:
            if raw.strip():
                await self._malformed(str(exc), redact(raw.decode("utf-8", errors="replace")[:80]))
            return
        if isinstance(item, Response):
            fut = self._pending.get(item.id) if item.id is not None else None
            if fut is None or fut.done():
                return
            if item.ok:
                fut.set_result(item.result)
            else:
                fut.set_exception(BridgeRemoteError(item.error or "unknown bridge error"))
            return
        if item.name == EV_HELLO:
            if item.data.get("protocol") != PROTOCOL_VERSION:
                self._no_restart = True
                await self._notify(EV_BRIDGE, state="failed", error="bridge protocol version mismatch")
                if self._proc and self._proc.returncode is None:
                    self._proc.terminate()
                return
            self._hello.set()
        elif item.name == EV_FATAL and item.data.get("code") in NO_RESTART_FATAL:
            self._no_restart = True
        await self._dispatch(item)

    async def _malformed(self, reason: str, sample: str = "") -> None:
        self.malformed_lines += 1
        log.warning("malformed bridge output (%s)", reason)
        if self.malformed_lines <= 3 or self.malformed_lines % 25 == 0:
            await self._notify(EV_BRIDGE, state="malformed", count=self.malformed_lines, reason=reason, sample=sample)

    async def _notify(self, name: str, **data: Any) -> None:
        await self._dispatch(Event(name, data))

    async def _dispatch(self, event: Event) -> None:
        cb = self.on_event
        if cb is None:
            return
        try:
            result = cb(event)
            if inspect.isawaitable(result):
                await result
        except Exception:  # a UI bug must never kill the reader loop
            log.exception("event handler failed for %s", event.name)
