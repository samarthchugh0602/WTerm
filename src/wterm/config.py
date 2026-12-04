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


_BOOLS = ("notifications", "use_terminal_bell", "ascii_icons")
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
    }
    parser["ui"] = {"sidebar_width": str(cfg.sidebar_width)}
    parser["colors"] = {name: getattr(cfg, name) for name in _COLORS}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        parser.write(fh)
    return path


# ---------------------------------------------------------------- bridge discovery


def find_bridge_dir() -> Path | None:
    """Locate the folder containing bridge.js (WTERM_BRIDGE_DIR, else repo-relative)."""
    env = os.environ.get("WTERM_BRIDGE_DIR")
    candidates = [Path(env).expanduser()] if env else []
    candidates.append(Path(__file__).resolve().parents[2] / "whatsapp")
    for c in candidates:
        if (c / "bridge.js").is_file():
            return c
    return None


def find_node() -> str | None:
    return shutil.which("node")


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
