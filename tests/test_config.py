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


# ---------------------------------------------------------------- bridge discovery (checkout / wterm setup / wheel)

def _bridge(dirpath, deps=False):
    dirpath.mkdir(parents=True, exist_ok=True)
    (dirpath / "bridge.js").write_text("//", encoding="utf-8")
    if deps:
        (dirpath / "node_modules" / "whatsapp-web.js").mkdir(parents=True)
    return dirpath


def test_candidates_order_is_env_checkout_setup_dir_shipped(monkeypatch, tmp_path):
    monkeypatch.setenv("WTERM_BRIDGE_DIR", str(tmp_path / "custom"))
    c = cfgmod.bridge_dir_candidates()
    assert c[0] == tmp_path / "custom" and c[1].name == "whatsapp" and c[2] == cfgmod.app_bridge_dir()
    assert c[3].name == "bridge_js"


def test_checkout_candidate_only_exists_for_a_real_source_tree(monkeypatch, tmp_path):
    """In site-packages there is no pyproject.toml next to the package, so no bogus '<lib>/whatsapp' candidate."""
    fake_pkg = tmp_path / "lib" / "site-packages" / "wterm"
    fake_pkg.mkdir(parents=True)
    monkeypatch.setattr(cfgmod, "__file__", str(fake_pkg / "config.py"))
    assert [p.name for p in cfgmod.bridge_dir_candidates()] == ["bridge", "bridge_js"]


def test_explicit_env_dir_wins_even_without_installed_packages(monkeypatch, tmp_path):
    custom = _bridge(tmp_path / "custom", deps=False)
    monkeypatch.setenv("WTERM_BRIDGE_DIR", str(custom))
    assert cfgmod.find_bridge_dir() == custom


def test_prefers_a_candidate_whose_packages_are_installed(monkeypatch, tmp_path):
    no_deps = _bridge(tmp_path / "checkout", deps=False)
    with_deps = _bridge(tmp_path / "appbridge", deps=True)
    monkeypatch.setattr(cfgmod, "bridge_dir_candidates", lambda: [no_deps, with_deps])
    assert cfgmod.find_bridge_dir() == with_deps


def test_falls_back_to_first_bridge_so_the_error_can_name_the_missing_packages(monkeypatch, tmp_path):
    a, b = _bridge(tmp_path / "a"), _bridge(tmp_path / "b")
    monkeypatch.setattr(cfgmod, "bridge_dir_candidates", lambda: [a, b])
    assert cfgmod.find_bridge_dir() == a and not cfgmod.bridge_has_deps(a)
    monkeypatch.setattr(cfgmod, "bridge_dir_candidates", lambda: [tmp_path / "nothing"])
    assert cfgmod.find_bridge_dir() is None


# ---------------------------------------------------------------- system browser detection

class _FakeSys:
    def __init__(self, platform):
        self.platform = platform


def _windows_tree(tmp_path, monkeypatch, chrome=False, edge=False):
    pf, pf86, local = tmp_path / "PF", tmp_path / "PF86", tmp_path / "Local"
    for d in (pf, pf86, local):
        d.mkdir(exist_ok=True)
    monkeypatch.setenv("PROGRAMFILES", str(pf))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(pf86))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(cfgmod, "sys", _FakeSys("win32"))
    if chrome:
        f = pf / "Google" / "Chrome" / "Application" / "chrome.exe"
        f.parent.mkdir(parents=True)
        f.write_text("x")
    if edge:
        f = pf86 / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        f.parent.mkdir(parents=True)
        f.write_text("x")
    return pf, pf86


def test_windows_prefers_chrome_then_falls_back_to_edge(tmp_path, monkeypatch):
    _windows_tree(tmp_path, monkeypatch, chrome=True, edge=True)
    assert cfgmod.find_system_browser().name == "chrome.exe"


def test_windows_edge_is_found_when_only_edge_exists(tmp_path, monkeypatch):
    _windows_tree(tmp_path, monkeypatch, edge=True)
    assert cfgmod.find_system_browser().name == "msedge.exe"


def test_windows_no_browser_installed_returns_none(tmp_path, monkeypatch):
    _windows_tree(tmp_path, monkeypatch)
    assert cfgmod.find_system_browser() is None


def test_windows_with_missing_environment_variables_does_not_crash(monkeypatch):
    for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(cfgmod, "sys", _FakeSys("win32"))
    assert cfgmod.system_browser_candidates() == [] and cfgmod.find_system_browser() is None


def test_fallback_option_roundtrips_and_defaults_on(tmp_path):
    assert Config().system_browser_fallback is True
    p = tmp_path / "c.ini"
    save_config(Config(system_browser_fallback=False), p)
    assert load_config(p).system_browser_fallback is False
