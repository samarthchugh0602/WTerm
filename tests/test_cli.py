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
