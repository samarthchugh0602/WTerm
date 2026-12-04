from pathlib import Path

from wterm import config as cfgmod
from wterm.config import Config, load_config, save_config


def test_defaults_when_file_missing(tmp_path):
    cfg = load_config(tmp_path / "nope.ini")
    assert cfg == Config()


def test_roundtrip(tmp_path):
    p = tmp_path / "c.ini"
    cfg = Config(notifications=False, use_terminal_bell=True, sidebar_width=40, backlog_messages=120,
                 accent="#112233", browser_path=r"C:\Program Files\Edge\msedge.exe")
    save_config(cfg, p)
    loaded = load_config(p)
    assert loaded == cfg


def test_bad_values_fall_back(tmp_path):
    p = tmp_path / "c.ini"
    p.write_text("[general]\nnotifications = maybe\nbacklog_messages = lots\n[ui]\nsidebar_width = 9999\n"
                 "[colors]\naccent = green\n", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.notifications is True            # unparseable bool -> default
    assert cfg.backlog_messages == 50           # unparseable int -> default
    assert cfg.sidebar_width == 60              # clamped
    assert cfg.accent == Config().accent        # invalid colour -> default


def test_garbage_file_does_not_raise(tmp_path):
    p = tmp_path / "c.ini"
    p.write_bytes(b"\xff\xfe\x00not an ini file")
    assert load_config(p) == Config()


def test_wterm_home_override(isolated_home):
    assert cfgmod.app_dir() == isolated_home
    assert cfgmod.session_dir() == isolated_home / "session"
    cfgmod.ensure_dirs()
    assert cfgmod.session_dir().is_dir() and cfgmod.log_dir().is_dir()


def test_find_bridge_dir_repo_relative():
    d = cfgmod.find_bridge_dir()
    assert d is not None and (d / "bridge.js").is_file()


def test_find_bridge_dir_env(tmp_path, monkeypatch):
    (tmp_path / "bridge.js").write_text("//", encoding="utf-8")
    monkeypatch.setenv("WTERM_BRIDGE_DIR", str(tmp_path))
    assert cfgmod.find_bridge_dir() == Path(tmp_path)
