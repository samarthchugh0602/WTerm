from pathlib import Path

import pytest

from wterm import __version__, cli


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_help_lists_commands(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert e.value.code == 0
    assert all(w in out for w in ("login", "logout", "status", "UNOFFICIAL"))


def test_status_reports_environment_without_starting_whatsapp(capsys):
    rc = cli.main(["status"])
    out = capsys.readouterr().out
    assert "Node.js" in out and "Session" in out and "none - run `wterm login`" in out
    assert rc in (0, 1)


def test_logout_without_session_is_a_noop(capsys):
    assert cli.main(["logout", "--yes"]) == 0
    assert "No saved WhatsApp session" in capsys.readouterr().out


def test_logout_declined_keeps_session(capsys, monkeypatch, isolated_home):
    from wterm.config import ensure_dirs, session_dir

    ensure_dirs()
    (session_dir() / "dummy").write_text("x")
    monkeypatch.setattr("builtins.input", lambda *_: "n")
    assert cli.main(["logout"]) == 1
    assert (session_dir() / "dummy").exists()


def test_remove_session_deletes_contents(isolated_home):
    from wterm.config import ensure_dirs, session_dir

    ensure_dirs()
    (session_dir() / "Default").mkdir()
    (session_dir() / "Default" / "f").write_text("secret")
    assert cli._remove_session() is True
    assert list(session_dir().iterdir()) == []


# ---------------------------------------------------------------- status: browser diagnostics

def test_browser_report_variants(tmp_path, monkeypatch):
    from wterm import installer
    from wterm.installer import BrowserStatus

    d = tmp_path / "bridge"
    (d / "node_modules" / "whatsapp-web.js").mkdir(parents=True)
    monkeypatch.setattr(cli, "find_system_browser", lambda: None)
    # bundled Chrome present
    monkeypatch.setattr(installer, "check_browser", lambda b: BrowserStatus("C:/c/chrome.exe", True, "24.38.0"))
    text, ok = cli._browser_report(d)
    assert ok and "found" in text
    # bundled missing, no system browser -> actionable
    monkeypatch.setattr(installer, "check_browser", lambda b: BrowserStatus("C:/c/chrome.exe", False))
    text, ok = cli._browser_report(d)
    assert not ok and "wterm setup" in text and "npm run install-browser" in text and "C:/c/chrome.exe" in text
    # bundled missing but a system browser exists -> usable via fallback, and says so
    monkeypatch.setattr(cli, "find_system_browser", lambda: Path("C:/Edge/msedge.exe"))
    text, ok = cli._browser_report(d)
    assert ok and "fall back" in text and "msedge.exe" in text
    # bridge packages missing -> cannot tell
    text, ok = cli._browser_report(tmp_path / "empty")
    assert not ok and "wterm setup" in text


def test_browser_report_validates_a_configured_path(tmp_path, monkeypatch):
    exe = tmp_path / "chrome.exe"
    exe.write_text("x")
    monkeypatch.setenv("WTERM_BROWSER_PATH", str(exe))
    assert cli._browser_report(None)[1] is True
    monkeypatch.setenv("WTERM_BROWSER_PATH", str(tmp_path / "missing.exe"))
    text, ok = cli._browser_report(None)
    assert not ok and "NOT FOUND" in text


# ---------------------------------------------------------------- help text must survive legacy code pages

def test_all_help_text_is_encodable_in_windows_codepages():
    parser = cli.build_parser()
    texts = [parser.format_help()] + [sp.format_help() for sp in parser._subparsers._group_actions[0].choices.values()]
    for t in texts:
        t.encode("cp1252")       # PowerShell 5.1 default on many systems
        t.encode("cp437")


def test_setup_command_is_registered():
    args = cli.build_parser().parse_args(["setup", "--skip-browser"])
    assert args.func is cli.cmd_setup and args.skip_browser is True


# ---------------------------------------------------------------- deleting a Chrome profile on Windows

def test_rmtree_removes_trees_containing_read_only_files_and_folders(isolated_home):
    import os
    import stat

    root = isolated_home / "tree"
    (root / "Default" / "Cache").mkdir(parents=True)
    f = root / "Default" / "Cache" / "data"
    f.write_text("x")
    os.chmod(f, stat.S_IREAD)                       # Windows read-only attribute / POSIX r--r--r--
    os.chmod(root / "Default" / "Cache", stat.S_IREAD | stat.S_IEXEC)
    cli._rmtree(root)
    assert not root.exists()


def test_rm_handler_clears_read_only_flag_then_retries(isolated_home):
    import os
    import stat

    isolated_home.mkdir(parents=True, exist_ok=True)
    f = isolated_home / "ro"
    f.write_text("x")
    os.chmod(f, stat.S_IREAD)
    cli._make_rm_handler()(os.unlink, str(f), PermissionError())
    assert not f.exists()
