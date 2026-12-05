"""Configuration and local application directories.

Layout (Windows: %APPDATA%\\wterm):
    config.ini      user settings (INI, same idea as whatscli's whatscli.config)
    session/        WhatsApp Web session data written by whatsapp-web.js  (SENSITIVE)
    logs/wterm.log  diagnostics; never contains message text or session data
"""

from __future__ import annotations

import configparser
import logging
import logging.handlers
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "wterm"


def app_dir() -> Path:
    override = os.environ.get("WTERM_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


def session_dir() -> Path:
    return app_dir() / "session"


def log_dir() -> Path:
    return app_dir() / "logs"


def config_path() -> Path:
    return app_dir() / "config.ini"


def ensure_dirs() -> None:
    """Create the application directories. On POSIX they are made owner-only; on Windows
    %APPDATA% is already private to the user account (no extra ACLs are applied)."""
    for d in (app_dir(), session_dir(), log_dir()):
        d.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            try:
                d.chmod(0o700)
            except OSError:
                pass


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, value))


@dataclass
class Config:
    # [general]
    notifications: bool = True          # in-TUI toast on incoming messages
    use_terminal_bell: bool = False     # also ring the terminal bell (whatscli-style)
    notification_timeout: int = 5       # seconds a toast stays visible
    backlog_messages: int = 50          # messages loaded when opening a chat / loading older
    chat_limit: int = 200               # max conversations fetched
    browser_path: str = ""              # optional Chrome/Edge executable for puppeteer
    ascii_icons: bool = False           # use plain ASCII for ticks/dots (old consoles)
    system_browser_fallback: bool = True  # use an installed Chrome/Edge if Puppeteer's Chrome is missing
    # [ui]
    sidebar_width: int = 34
    # [colors]
    accent: str = "#00a884"
    background: str = "#0b141a"
    panel: str = "#111b21"
    incoming: str = "#202c33"
    outgoing: str = "#005c4b"
    text: str = "#e9edef"
    muted: str = "#8696a0"

    def normalise(self) -> "Config":
        self.notification_timeout = _clamp(int(self.notification_timeout), 1, 60)
        self.backlog_messages = _clamp(int(self.backlog_messages), 10, 500)
        self.chat_limit = _clamp(int(self.chat_limit), 10, 2000)
        self.sidebar_width = _clamp(int(self.sidebar_width), 24, 60)
        hex_re = re.compile(r"^#[0-9a-fA-F]{6}$")
        defaults = Config()
        for name in ("accent", "background", "panel", "incoming", "outgoing", "text", "muted"):
            if not hex_re.match(str(getattr(self, name))):
                setattr(self, name, getattr(defaults, name))
        return self


_BOOLS = ("notifications", "use_terminal_bell", "ascii_icons", "system_browser_fallback")
_INTS = ("notification_timeout", "backlog_messages", "chat_limit", "sidebar_width")
_STRS_GENERAL = ("browser_path",)
_COLORS = ("accent", "background", "panel", "incoming", "outgoing", "text", "muted")


def load_config(path: Path | None = None) -> Config:
    """Load config.ini. Missing file or bad values fall back to defaults (never raises)."""
    path = path or config_path()
    cfg = Config()
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeError):
        return cfg.normalise()
    for name in _BOOLS:
        try:
            if parser.has_option("general", name):
                setattr(cfg, name, parser.getboolean("general", name))
        except ValueError:
            pass
    for name in _INTS:
        section = "ui" if name == "sidebar_width" else "general"
        try:
            if parser.has_option(section, name):
                setattr(cfg, name, parser.getint(section, name))
        except ValueError:
            pass
    for name in _STRS_GENERAL:
        if parser.has_option("general", name):
            setattr(cfg, name, parser.get("general", name).strip())
    for name in _COLORS:
        if parser.has_option("colors", name):
            setattr(cfg, name, parser.get("colors", name).strip())
    return cfg.normalise()


def save_config(cfg: Config, path: Path | None = None) -> Path:
    path = path or config_path()
    cfg.normalise()
    parser = configparser.ConfigParser(interpolation=None)
    parser["general"] = {
        "notifications": str(cfg.notifications).lower(),
        "use_terminal_bell": str(cfg.use_terminal_bell).lower(),
        "notification_timeout": str(cfg.notification_timeout),
        "backlog_messages": str(cfg.backlog_messages),
        "chat_limit": str(cfg.chat_limit),
        "browser_path": cfg.browser_path,
        "ascii_icons": str(cfg.ascii_icons).lower(),
        "system_browser_fallback": str(cfg.system_browser_fallback).lower(),
    }
    parser["ui"] = {"sidebar_width": str(cfg.sidebar_width)}
    parser["colors"] = {name: getattr(cfg, name) for name in _COLORS}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        parser.write(fh)
    return path


# ---------------------------------------------------------------- bridge discovery


def app_bridge_dir() -> Path:
    """Where `wterm setup` installs the Node bridge (writable, survives pip upgrades)."""
    return app_dir() / "bridge"


def bridge_dir_candidates() -> list[Path]:
    """Places that may contain bridge.js, in priority order."""
    here = Path(__file__).resolve().parent
    out: list[Path] = []
    env = os.environ.get("WTERM_BRIDGE_DIR")
    if env:
        out.append(Path(env).expanduser())
    checkout = here.parents[1]
    if (checkout / "pyproject.toml").is_file():  # only a real source checkout / editable install, not site-packages
        out.append(checkout / "whatsapp")
    out.append(app_bridge_dir())               # created by `wterm setup`
    out.append(here / "bridge_js")             # sources shipped inside a regular (wheel) install
    return out


def bridge_has_deps(bridge_dir: Path) -> bool:
    return (bridge_dir / "node_modules" / "whatsapp-web.js").is_dir()


def find_bridge_dir() -> Path | None:
    """An explicit WTERM_BRIDGE_DIR always wins. Otherwise the first candidate whose npm dependencies
    are installed; failing that the first that has bridge.js at all (so the caller can say exactly what
    is missing). None if there is no bridge.js anywhere."""
    env = os.environ.get("WTERM_BRIDGE_DIR")
    if env and (Path(env).expanduser() / "bridge.js").is_file():
        return Path(env).expanduser()
    present = [c for c in bridge_dir_candidates() if (c / "bridge.js").is_file()]
    for c in present:
        if bridge_has_deps(c):
            return c
    return present[0] if present else None


def find_node() -> str | None:
    return shutil.which("node")


def find_npm() -> str | None:
    """On Windows this resolves to npm.cmd."""
    return shutil.which("npm")


def system_browser_candidates() -> list[Path]:
    """Chrome/Edge installs worth trying when Puppeteer's bundled Chrome is not available."""
    if sys.platform == "win32":
        roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        rels = ["Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"]
        return [Path(root) / rel for rel in rels for root in roots if root]
    if sys.platform == "darwin":
        return [Path(p) for p in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        )]
    names = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")
    return [Path(found) for n in names if (found := shutil.which(n))]


def find_system_browser() -> Path | None:
    for c in system_browser_candidates():
        if c.is_file():
            return c
    return None


# ---------------------------------------------------------------- logging


def setup_logging() -> None:
    """File logging with rotation. Bodies of messages and session data are never logged."""
    logger = logging.getLogger("wterm")
    if logger.handlers:
        return
    logger.setLevel(logging.DEBUG if os.environ.get("WTERM_DEBUG") else logging.INFO)
    try:
        ensure_dirs()
        handler: logging.Handler = logging.handlers.RotatingFileHandler(
            log_dir() / "wterm.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
    except OSError:
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.propagate = False
