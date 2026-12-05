import json
import os
import subprocess
from pathlib import Path

import pytest

from wterm import cli, installer


def make_tree(root: Path, deps=False, lock=True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in ("bridge.js", "browser-check.js", "package.json", ".npmrc"):
        (root / name).write_text(name, encoding="utf-8")
    if lock:
        (root / "package-lock.json").write_text("{}", encoding="utf-8")
    if deps:
        (root / "node_modules" / "whatsapp-web.js").mkdir(parents=True)
    return root


def test_copy_bridge_copies_sources_but_never_node_modules(tmp_path):
    src = make_tree(tmp_path / "src", deps=True)
    (src / "unrelated.txt").write_text("x")
    copied = installer.copy_bridge(src, tmp_path / "dest")
    assert set(copied) == {"bridge.js", "browser-check.js", "package.json", "package-lock.json", ".npmrc"}
    assert not (tmp_path / "dest" / "node_modules").exists() and not (tmp_path / "dest" / "unrelated.txt").exists()


class Recorder:
    def __init__(self, rc=0):
        self.calls, self.rc = [], rc

    def __call__(self, cmd, cwd, env):
        self.calls.append((cmd, cwd, env))
        return self.rc


def test_install_deps_uses_ci_with_lockfile_and_skips_puppeteer_download(tmp_path, monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(installer, "_run", rec)
    installer.install_deps(make_tree(tmp_path / "a"), "NPM")
    cmd, cwd, env = rec.calls[0]
    assert cmd == ["NPM", "ci", "--no-fund"] and cwd == tmp_path / "a"
    assert env["PUPPETEER_SKIP_DOWNLOAD"] == "true"           # the browser is a separate, explicit step


def test_install_deps_falls_back_to_install_without_lockfile(tmp_path, monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(installer, "_run", rec)
    installer.install_deps(make_tree(tmp_path / "a", lock=False), "NPM")
    assert rec.calls[0][0][:2] == ["NPM", "install"]


def test_install_browser_runs_the_explicit_script_and_ignores_skip_download(tmp_path, monkeypatch):
    monkeypatch.setenv("PUPPETEER_SKIP_DOWNLOAD", "true")     # e.g. left over from an earlier shell
    rec = Recorder()
    monkeypatch.setattr(installer, "_run", rec)
    installer.install_browser(tmp_path, "NPM")
    cmd, _, env = rec.calls[0]
    assert cmd == ["NPM", "run", "install-browser"] and "PUPPETEER_SKIP_DOWNLOAD" not in env


def _fake_run(stdout):
    return lambda *a, **k: subprocess.CompletedProcess(a[0], 0, stdout=stdout, stderr="")


def test_check_browser_parses_the_json_line_among_warnings(tmp_path, monkeypatch):
    d = make_tree(tmp_path / "b", deps=True)
    monkeypatch.setattr(installer, "find_node", lambda: "node")
    out = '(node:1) [DEP0040] DeprecationWarning: punycode\n{"puppeteer":"24.38.0","executablePath":"C:\\\\x\\\\chrome.exe","exists":true,"error":null}\n'
    monkeypatch.setattr(installer.subprocess, "run", _fake_run(out))
    st = installer.check_browser(d)
    assert st.exists and st.executable_path == "C:\\x\\chrome.exe" and st.puppeteer_version == "24.38.0"


def test_check_browser_returns_none_when_it_cannot_ask(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, "find_node", lambda: "node")
    monkeypatch.setattr(installer.subprocess, "run", _fake_run("not json at all\n"))
    assert installer.check_browser(make_tree(tmp_path / "b", deps=True)) is None
    assert installer.check_browser(make_tree(tmp_path / "nodeps", deps=False)) is None     # packages not installed
    monkeypatch.setattr(installer, "find_node", lambda: None)
    assert installer.check_browser(make_tree(tmp_path / "c", deps=True)) is None


def test_source_bridge_dir_never_returns_the_install_target(tmp_path, monkeypatch):
    target = make_tree(tmp_path / "appbridge")
    other = make_tree(tmp_path / "checkout")
    monkeypatch.setattr(installer, "app_bridge_dir", lambda: target)
    monkeypatch.setattr(installer, "bridge_dir_candidates", lambda: [target, other])
    assert installer.source_bridge_dir() == other


# ---------------------------------------------------------------- wterm setup (everything external is faked)

@pytest.fixture
def setup_env(tmp_path, monkeypatch):
    src = make_tree(tmp_path / "src")
    dest = tmp_path / "dest"
    st = {"deps_calls": 0, "browser_calls": 0, "deps_rc": 0, "browser_rc": 0, "usable_after": True, "usable": False}
    monkeypatch.setattr(cli, "find_node", lambda: "node")
    monkeypatch.setattr(cli, "find_npm", lambda: "npm")
    monkeypatch.setattr(cli, "app_bridge_dir", lambda: dest)
    monkeypatch.setattr(installer, "node_major", lambda n: 22)
    monkeypatch.setattr(installer, "source_bridge_dir", lambda: src)

    def deps(d, npm):
        st["deps_calls"] += 1
        if st["deps_rc"] == 0:
            (d / "node_modules" / "whatsapp-web.js").mkdir(parents=True, exist_ok=True)
        return st["deps_rc"]

    def browser(d, npm):
        st["browser_calls"] += 1
        if st["browser_rc"] == 0:
            st["usable"] = st["usable_after"]
        return st["browser_rc"]

    monkeypatch.setattr(installer, "install_deps", deps)
    monkeypatch.setattr(installer, "install_browser", browser)
    monkeypatch.setattr(cli, "_browser_report", lambda d: ("fake browser report", st["usable"]))
    st["dest"] = dest
    return st


def run_setup(*flags):
    return cli.main(["setup", *flags])


def test_setup_happy_path_installs_deps_then_browser(setup_env, capsys):
    assert run_setup() == 0
    assert setup_env["deps_calls"] == 1 and setup_env["browser_calls"] == 1
    assert (setup_env["dest"] / "bridge.js").is_file()
    assert "wterm login" in capsys.readouterr().out


def test_setup_does_not_download_chrome_when_a_browser_is_already_usable(setup_env):
    setup_env["usable"] = True
    assert run_setup() == 0 and setup_env["browser_calls"] == 0


def test_setup_skip_browser(setup_env):
    assert run_setup("--skip-browser") == 0 and setup_env["browser_calls"] == 0


def test_setup_reports_blocked_or_failed_browser_download_with_manual_steps(setup_env, capsys):
    setup_env["browser_rc"] = 1
    assert run_setup() == 1
    err = capsys.readouterr().err
    assert "npm run install-browser" in err and "browser_path" in err and "HTTPS_PROXY" in err


def test_setup_fails_clearly_when_npm_install_fails(setup_env, capsys):
    setup_env["deps_rc"] = 1
    assert run_setup() == 1
    assert setup_env["browser_calls"] == 0 and "npm ci" in capsys.readouterr().err


def test_setup_requires_node_and_npm_and_a_recent_node(setup_env, monkeypatch, capsys):
    monkeypatch.setattr(installer, "node_major", lambda n: 16)
    assert run_setup() == 1 and "too old" in capsys.readouterr().err
    monkeypatch.setattr(cli, "find_npm", lambda: None)
    assert run_setup() == 1 and "nodejs.org" in capsys.readouterr().err


def test_setup_without_bridge_sources_explains_itself(setup_env, monkeypatch, capsys):
    monkeypatch.setattr(installer, "source_bridge_dir", lambda: None)
    assert run_setup() == 1 and "bridge.js" in capsys.readouterr().err
