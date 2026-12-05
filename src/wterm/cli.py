"""Command line entry point: wterm | login | logout | status | --version | --help."""

from __future__ import annotations

import argparse
import asyncio
import atexit
import ctypes
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

from wterm import __version__
from wterm.backend.bridge import Bridge, BridgeError, BridgeSetupError, build_command
from wterm.backend.events import Event
from wterm import installer
from wterm.config import (
    app_bridge_dir,
    app_dir,
    bridge_has_deps,
    config_path,
    ensure_dirs,
    find_bridge_dir,
    find_node,
    find_npm,
    find_system_browser,
    load_config,
    session_dir,
    setup_logging,
)

LOGIN_TIMEOUT = 300  # seconds to wait for the QR scan


def _load_kernel32():
    """kernel32 with explicit signatures (64-bit-safe HANDLEs). Windows only."""
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k.GetStdHandle.argtypes = [wintypes.DWORD]
    k.GetStdHandle.restype = wintypes.HANDLE
    k.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetConsoleMode.restype = wintypes.BOOL
    k.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.SetConsoleMode.restype = wintypes.BOOL
    k.GetConsoleOutputCP.argtypes = []
    k.GetConsoleOutputCP.restype = wintypes.UINT
    k.SetConsoleOutputCP.argtypes = [wintypes.UINT]
    k.SetConsoleOutputCP.restype = wintypes.BOOL
    return k


class ConsoleGuard:
    """UTF-8 output and ANSI escape processing for CMD/PowerShell, undone again at exit so that
    running wterm does not leave the user's console in a different code page / mode."""

    STD_OUTPUT_HANDLE = -11
    ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004

    def __init__(self, kernel32=None, platform: str | None = None) -> None:
        self._k = kernel32
        self._platform = platform or sys.platform
        self._enabled = False
        self.vt_ok = False
        self._orig_cp: int | None = None
        self._orig_mode: int | None = None
        self._handle = None

    def enable(self) -> bool:
        """Idempotent. Returns True if ANSI escape sequences can be used on stdout."""
        if self._enabled:
            return self.vt_ok
        self._enabled = True
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
            except (AttributeError, ValueError, OSError):
                pass
        if self._platform != "win32":
            self.vt_ok = bool(sys.stdout.isatty())
            return self.vt_ok
        try:
            k = self._k or _load_kernel32()
            self._k = k
            cp = k.GetConsoleOutputCP()
            if cp and cp != 65001 and k.SetConsoleOutputCP(65001):
                self._orig_cp = int(cp)
            handle = k.GetStdHandle(self.STD_OUTPUT_HANDLE & 0xFFFFFFFF)
            if handle and handle != -1:
                mode = ctypes.c_ulong()
                if k.GetConsoleMode(handle, ctypes.byref(mode)):  # fails when stdout is redirected: no VT then
                    if k.SetConsoleMode(handle, mode.value | self.ENABLE_VIRTUAL_TERMINAL_PROCESSING):
                        self._handle, self._orig_mode, self.vt_ok = handle, int(mode.value), True
        except Exception:  # never let console tweaking stop the app
            pass
        return self.vt_ok

    def restore(self) -> None:
        k = self._k
        if k is None:
            return
        try:
            if self._orig_mode is not None and self._handle is not None:
                k.SetConsoleMode(self._handle, self._orig_mode)
            if self._orig_cp is not None:
                k.SetConsoleOutputCP(self._orig_cp)
        except Exception:
            pass
        finally:
            self._orig_mode = self._orig_cp = None


_CONSOLE = ConsoleGuard()


def _enable_windows_console() -> bool:
    return _CONSOLE.enable()


class _Session:
    """Starts the real bridge and collects its state events (used by login/logout/status)."""

    def __init__(self, on_qr=None) -> None:
        self.state = "starting"
        self.me: dict | None = None
        self.detail = ""
        self.fatal: str | None = None
        self.failed: str | None = None
        self.on_qr = on_qr
        self._changed = asyncio.Event()
        self.bridge: Bridge | None = None

    def _on_event(self, ev: Event) -> None:
        d = ev.data
        if ev.name == "state":
            self.state = str(d.get("state"))
            self.detail = str(d.get("detail") or "")
            if isinstance(d.get("me"), dict):
                self.me = d["me"]
        elif ev.name == "qr" and self.on_qr:
            self.on_qr(str(d.get("text") or ""))
        elif ev.name == "fatal":
            self.fatal = str(d.get("error") or "unknown error")
        elif ev.name == "bridge" and d.get("state") == "failed":
            self.failed = str(d.get("error") or "bridge failed")
        self._changed.set()

    async def start(self) -> None:
        command, env, cwd = build_command(load_config())
        self.bridge = Bridge(command, env=env, cwd=cwd, on_event=self._on_event, auto_restart=False)
        await self.bridge.start()

    async def wait_for(self, states: set[str], timeout: float) -> str | None:
        """Wait until state in `states`; None on timeout/fatal."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.state in states:
                return self.state
            if self.fatal or self.failed:
                return None
            self._changed.clear()
            try:
                await asyncio.wait_for(self._changed.wait(), 1.0)
            except TimeoutError:
                pass
        return None

    async def stop(self) -> None:
        if self.bridge:
            await self.bridge.stop()


def _err(msg: str) -> None:
    print(f"wterm: {msg}", file=sys.stderr)


# ---------------------------------------------------------------- login


def cmd_login(args: argparse.Namespace) -> int:
    vt = _enable_windows_console()
    ensure_dirs()
    setup_logging()
    return asyncio.run(_login(vt))


async def _login(vt: bool) -> int:
    drawn = {"lines": 0}

    def show_qr(text: str) -> None:
        lines = text.rstrip("\n").splitlines()
        if vt and drawn["lines"]:
            sys.stdout.write(f"\x1b[{drawn['lines']}A\x1b[J")  # redraw in place instead of scrolling
        print("\n".join(lines))
        print("\nScan this code with your phone. It refreshes automatically; Ctrl+C cancels.")
        drawn["lines"] = len(lines) + 2
        sys.stdout.flush()

    sess = _Session(on_qr=show_qr)
    print("WTerm login (unofficial WhatsApp Web client; not affiliated with WhatsApp/Meta)")
    try:
        await sess.start()
    except BridgeSetupError as exc:
        _err(str(exc))
        return 1
    print("Starting WhatsApp Web (first start can take up to a minute)…\n")
    print("On your phone:  WhatsApp ▸ Settings ▸ Linked devices ▸ Link a device, then scan the QR code below.\n")
    try:
        result = await sess.wait_for({"ready"}, LOGIN_TIMEOUT)
        if result == "ready":
            who = sess.me or {}
            print(f"\n✔ Linked as {who.get('name') or 'your account'} (+{who.get('number', '?')}). "
                  "Session saved; run `wterm` to open the app.")
            return 0
        if sess.fatal or sess.failed:
            _err(sess.fatal or sess.failed or "bridge error")
            if sess.fatal and any(w in sess.fatal.lower() for w in ("chrome", "browser", "executable")):
                _err("Browser launch failed. Run `npx puppeteer browsers install chrome` inside the 'whatsapp' folder, "
                     "or set browser_path in config.ini (Edge/Chrome).")
            return 1
        _err(f"Timed out after {LOGIN_TIMEOUT}s without a successful scan.")
        return 1
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\nCancelled.")
        return 130
    finally:
        await sess.stop()


# ---------------------------------------------------------------- logout


def _make_rm_handler():
    def handler(func, path, _exc):
        """Chrome profiles can contain read-only files (a problem on Windows): clear the flag and retry once."""
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)

    return handler


def _rmtree(path: Path) -> None:
    handler = _make_rm_handler()
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=handler)
    else:
        shutil.rmtree(path, onerror=handler)


def _remove_session() -> bool:
    d = session_dir()
    if not d.exists():
        return True
    for attempt in range(5):  # Windows may hold file locks for a moment after Chrome exits
        try:
            _rmtree(d)
            d.mkdir(parents=True, exist_ok=True)
            return True
        except OSError:
            time.sleep(0.6 * (attempt + 1))
    return False


def cmd_logout(args: argparse.Namespace) -> int:
    _enable_windows_console()
    ensure_dirs()
    setup_logging()
    if not any(session_dir().iterdir()):
        print("No saved WhatsApp session found. Nothing to do.")
        return 0
    if not args.yes:
        ans = input("Log out and delete the local WhatsApp session? You will need to scan a QR code again. [y/N] ")
        if ans.strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            return 1
    unlinked = asyncio.run(_logout_via_bridge())
    removed = _remove_session()
    if unlinked:
        print("✔ Logged out: this device was unlinked from your WhatsApp account.")
    else:
        print("! Could not reach WhatsApp to unlink this device. Remove 'WTerm' under WhatsApp ▸ Linked devices "
              "on your phone to be sure.")
    if removed:
        print("✔ Local session data deleted.")
        return 0
    _err(f"could not delete {session_dir()}; close any Chrome/Edge processes and delete it manually.")
    return 1


async def _logout_via_bridge() -> bool:
    sess = _Session()
    try:
        await sess.start()
        print("Connecting to WhatsApp to unlink this device…")
        state = await sess.wait_for({"ready", "qr"}, 90)
        if state == "ready" and sess.bridge:
            await sess.bridge.request("logout", timeout=30)
            return True
        return False
    except (BridgeError, OSError) as exc:
        _err(str(exc))
        return False
    finally:
        await sess.stop()


# ---------------------------------------------------------------- status


def _node_version(node: str) -> str:
    try:
        return subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _browser_report(bridge_dir: Path | None) -> tuple[str, bool]:
    """(one-line description, usable?) for the browser the bridge would launch."""
    cfg = load_config()
    configured = os.environ.get("WTERM_BROWSER_PATH") or cfg.browser_path
    if configured:
        ok = Path(configured).is_file()
        return (f"configured: {configured}" + ("" if ok else "  <- FILE NOT FOUND, fix browser_path in config.ini"), ok)
    if bridge_dir is None or not bridge_has_deps(bridge_dir):
        return ("unknown until the bridge packages are installed (run `wterm setup`)", False)
    st = installer.check_browser(bridge_dir)
    if st is not None and st.exists:
        return (f"Puppeteer Chrome found: {st.executable_path}", True)
    system = find_system_browser() if cfg.system_browser_fallback else None
    if system:
        return (f"Puppeteer Chrome NOT installed; will fall back to system browser: {system}", True)
    where = st.executable_path if st is not None and st.executable_path else "its cache folder"
    return (f"NONE FOUND (Puppeteer expects Chrome at {where}). Run `wterm setup`, or in {bridge_dir}: "
            "npm run install-browser", False)


def cmd_status(args: argparse.Namespace) -> int:
    _enable_windows_console()
    ok = True
    print(f"WTerm {__version__}  (unofficial WhatsApp Web client)")
    print(f"Python        {sys.version.split()[0]}  ({sys.executable})")
    node = find_node()
    if node:
        print(f"Node.js       {_node_version(node)}  ({node})")
    else:
        ok = False
        print("Node.js       NOT FOUND - install Node.js 18+ from https://nodejs.org (then open a new terminal)")
    npm = find_npm()
    print(f"npm           {npm or 'NOT FOUND (comes with Node.js)'}")
    bridge_dir = find_bridge_dir()
    if bridge_dir:
        deps = bridge_has_deps(bridge_dir)
        print(f"Bridge        {bridge_dir}")
        print(f"Bridge deps   {'installed' if deps else 'MISSING - run: wterm setup'}")
        ok = ok and deps
    else:
        ok = False
        print("Bridge        NOT FOUND - run `wterm setup` (or set WTERM_BRIDGE_DIR)")
    text, usable = _browser_report(bridge_dir)
    print(f"Browser       {text}")
    ok = ok and usable
    print(f"Data folder   {app_dir()}")
    print(f"Config file   {config_path()}  ({'present' if config_path().exists() else 'defaults'})")
    sd = session_dir()
    has_session = sd.exists() and any(sd.iterdir())
    print(f"Session       {'saved locally (sensitive - protect this folder)' if has_session else 'none - run `wterm login`'}")
    if not args.live:
        print("\nUse `wterm status --live` to also check the connection to WhatsApp (starts the bridge).")
        return 0 if ok else 1
    if not (node and bridge_dir and bridge_has_deps(bridge_dir)):
        return 1
    return asyncio.run(_live_status(has_session))


async def _live_status(has_session: bool) -> int:
    ensure_dirs()
    setup_logging()
    sess = _Session()
    try:
        await sess.start()
    except BridgeSetupError as exc:
        _err(str(exc))
        return 1
    try:
        print("\nChecking connection (can take up to a minute)…")
        state = await sess.wait_for({"ready", "qr", "auth_failure"}, 90)
        if state == "ready":
            who = sess.me or {}
            print(f"Connection    ONLINE as {who.get('name') or '?'} (+{who.get('number', '?')})")
            return 0
        if state in ("qr", "auth_failure"):
            print("Connection    LOGIN REQUIRED - the saved session is missing or expired. Run `wterm login`.")
            return 2
        print(f"Connection    UNAVAILABLE ({sess.fatal or sess.failed or 'timed out'})")
        return 1
    finally:
        await sess.stop()


# ---------------------------------------------------------------- setup


def cmd_setup(args: argparse.Namespace) -> int:
    """Install the Node bridge's packages (into %APPDATA%\\wterm\\bridge) and a browser for it."""
    _enable_windows_console()
    ensure_dirs()
    node, npm = find_node(), find_npm()
    if not node or not npm:
        _err("Node.js/npm not found on PATH. Install Node.js 18+ from https://nodejs.org, then open a NEW terminal.")
        return 1
    major = installer.node_major(node)
    if major is not None and major < 18:
        _err(f"Node.js {major} is too old; version 18 or newer is required.")
        return 1
    src = installer.source_bridge_dir()
    if src is None:
        _err("Could not find the bridge sources (bridge.js). Reinstall WTerm, or set WTERM_BRIDGE_DIR.")
        return 1
    dest = app_bridge_dir()
    print(f"[1/3] Copying the WhatsApp bridge to {dest}")
    print("      copied: " + ", ".join(installer.copy_bridge(src, dest)))
    print("[2/3] Installing the bridge's npm packages (browser download is a separate step)")
    if installer.install_deps(dest, npm) != 0 or not bridge_has_deps(dest):
        _err("npm could not install the bridge packages. Check your network/proxy, then run `wterm setup` again. "
             f"To investigate by hand: cd \"{dest}\" && npm ci")
        return 1
    print("      Note: npm may print advisories about Puppeteer's download tooling. They are analysed in\n"
          "      docs/dependency-audit.md; do NOT run `npm audit fix --force` (it would downgrade whatsapp-web.js).")
    if args.skip_browser:
        print("[3/3] Skipped browser installation (--skip-browser).")
    else:
        text, usable = _browser_report(dest)
        if usable:
            print(f"[3/3] Browser already available - nothing to download.\n      {text}")
        else:
            print("[3/3] Installing Chrome for the bridge with Puppeteer (about 150 MB)...")
            rc = installer.install_browser(dest, npm)
            text, usable = _browser_report(dest)
            if rc != 0 or not usable:
                _err("The Chrome download failed or was blocked. Options:\n"
                     f"  - retry by hand:   cd \"{dest}\" && npm run install-browser\n"
                     "  - or use the Chrome/Edge you already have: set browser_path in "
                     f"{config_path()}\n  - behind a proxy: set HTTPS_PROXY first")
                return 1
            print(f"      {text}")
    print("\nSetup complete. Next: `wterm login` to link your WhatsApp account, then `wterm`.")
    return 0


# ---------------------------------------------------------------- main


def cmd_run(args: argparse.Namespace) -> int:
    _enable_windows_console()
    ensure_dirs()
    setup_logging()
    from wterm.app import WTermApp  # imported lazily: keeps `wterm --help` fast

    WTermApp().run()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="wterm",
        description="WTerm - a WhatsApp-style terminal client. UNOFFICIAL: it uses the WhatsApp Web protocol through "
                    "whatsapp-web.js and is not affiliated with or endorsed by WhatsApp/Meta. Run without arguments "
                    "to open the interactive interface.",
    )
    p.add_argument("--version", action="version", version=f"wterm {__version__}")
    sub = p.add_subparsers(dest="command", metavar="{setup,login,logout,status}")
    sub.add_parser("login", help="link your WhatsApp account by scanning a QR code").set_defaults(func=cmd_login)
    lo = sub.add_parser("logout", help="unlink this device and delete the local session")
    lo.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    lo.set_defaults(func=cmd_logout)
    su = sub.add_parser("setup", help="install the Node bridge packages and a browser for it")
    su.add_argument("--skip-browser", action="store_true", help="do not download Chrome")
    su.set_defaults(func=cmd_setup)
    st = sub.add_parser("status", help="show environment and session information")
    st.add_argument("--live", action="store_true", help="also connect to WhatsApp to verify the session")
    st.set_defaults(func=cmd_status)
    return p


def main(argv: list[str] | None = None) -> int:
    _enable_windows_console()          # before ANY output, including --help
    atexit.register(_CONSOLE.restore)  # give the user's console its code page / mode back
    parser = build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", cmd_run)
    try:
        return int(func(args) or 0)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
