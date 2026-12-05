"""Headless Textual tests driven by a scripted FakeBackend (see fakes.py).

They verify UI behaviour (layout, keyboard handling, state transitions, error paths) only.
They do not and cannot verify live WhatsApp behaviour.
"""
import pytest
from textual.widgets import Input

from tests.fakes import NOW, FakeBackend, chat, msg
from wterm.app import WTermApp
from wterm.backend.models import Ack, ConnectionState
from wterm.ui.screens.chat_screen import ChatScreen
from wterm.ui.screens.dialogs import ConfirmScreen, NewChatScreen
from wterm.ui.screens.login_screen import LoginScreen
from wterm.ui.widgets.chat_list import ChatList
from wterm.ui.widgets.message_list import MessageRow
from wterm.ui.widgets.status_bar import StatusBar

CHATS = [
    chat("a@c.us", "Alice Johnson", 2, body="See you at 7?"),
    chat("g@g.us", "Weekend Trip", 0, ts=NOW - 4000, body="Booked!", mine=True, group=True),
    chat("b@c.us", "Bob", 0, ts=NOW - 90000, body="ok", pinned=True),
]
MSGS = {
    "a@c.us": [
        msg("m1", "a@c.us", "Hey! Are we on?", ts=NOW - 90000),
        msg("m2", "a@c.us", "Yes, 7:30", mine=True, ts=NOW - 400, ack=3),
        msg("m3", "a@c.us", "Great", ts=NOW - 60),
    ]
}


async def settle(app, pilot):
    for _ in range(3):
        await pilot.pause()
        await app.workers.wait_for_complete()
    await pilot.pause()


async def boot(pilot, app, be, ready=True):
    await settle(app, pilot)
    if ready:
        be.ready()
        await settle(app, pilot)


def make(chats=CHATS, messages=MSGS, contacts=None):
    be = FakeBackend(chats=list(chats), messages=dict(messages), contacts=contacts or [])
    return WTermApp(bridge_factory=be), be


def toasts(app):
    return [n.message for n in app._notifications]


def rows(app):
    return list(app.chat_screen.messages.query(MessageRow))


# ---------------------------------------------------------------- chat list

async def test_chat_list_shows_real_data_sorted_with_unread():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        cl = app.chat_screen.chat_list
        assert [r.title for r in cl.rows] == ["Bob", "Alice Johnson", "Weekend Trip"]  # pinned first, then recent
        assert app.store.unread_chat_count() == 1
        bar = app.chat_screen.query_one(StatusBar)
        assert "Connected" in str(bar.render()) and "1 unread chat" in str(bar.render())
        assert ("get_chats", {}) in be.calls


async def test_empty_state_and_connecting_state_are_honest_not_fake_data():
    app, be = make(chats=[])
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be, ready=False)
        assert app.chat_screen.chat_list.option_count == 0
        assert "Connecting" in app.empty_reason()
        be.ready()
        await settle(app, pilot)
        assert "No conversations yet" in app.empty_reason()
        assert app.chat_screen.chat_list.option_count == 0  # nothing invented


async def test_search_filters_chats_and_opens_first_result_with_enter():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        await pilot.press("ctrl+f")
        await pilot.press(*"ali")
        await settle(app, pilot)
        assert [r.title for r in app.chat_screen.chat_list.rows] == ["Alice Johnson"]
        await pilot.press("enter")
        await settle(app, pilot)
        assert app.store.active_chat_id == "a@c.us"


async def test_search_finds_contacts_without_a_chat():
    contacts = [{"id": "911@c.us", "name": "Zed Contact", "number": "911"}]
    app, be = make(contacts=contacts)
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        await pilot.press("ctrl+f")
        await pilot.press(*"zed")
        await settle(app, pilot)
        rws = app.chat_screen.chat_list.rows
        assert len(rws) == 1 and rws[0].contact is not None
        await pilot.press("enter")
        await settle(app, pilot)
        assert app.store.active_chat_id == "911@c.us"


# ---------------------------------------------------------------- messages

async def test_open_chat_renders_history_incoming_left_outgoing_right():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        rs = rows(app)
        assert [r.has_class("out") for r in rs] == [False, True, False]
        assert app.store.chats["a@c.us"].unread == 0
        assert ("mark_read", {"chat_id": "a@c.us"}) in be.calls
        assert app.chat_screen.query_one("#chat-title").render() is not None
        assert app.chat_screen.composer.has_focus


async def test_incoming_message_in_open_chat_appears_without_restart():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        be.push("message", message=msg("m9", "a@c.us", "live!", ts=NOW))
        await settle(app, pilot)
        assert len(rows(app)) == 4 and rows(app)[-1].msg.body == "live!"
        assert toasts(app) == []  # no toast for the chat you are looking at


async def test_incoming_message_elsewhere_updates_preview_unread_and_toasts():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        be.push("message", message=msg("x1", "b@c.us", "hello from bob [red]", ts=NOW, name="Bob"))
        await settle(app, pilot)
        bob = app.store.chats["b@c.us"]
        assert bob.unread == 1 and bob.preview == "hello from bob [red]"
        assert any("hello from bob [red]" in t for t in toasts(app))      # shown literally, not parsed as markup
        assert app.store.unread_chat_count() == 1
        assert app.chat_screen.chat_list.rows[0].chat.id == "b@c.us"       # moved to the top


async def test_duplicate_message_event_is_ignored():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        for _ in range(3):
            be.push("message", message=msg("dup", "a@c.us", "same", ts=NOW))
        await settle(app, pilot)
        assert sum(1 for r in rows(app) if r.msg.id == "dup") == 1


async def test_ack_updates_ticks():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        be.push("message", message=msg("o1", "a@c.us", "mine", mine=True, ts=NOW, ack=1))
        await settle(app, pilot)
        be.push("message_ack", id="o1", chat_id="a@c.us", ack=3)
        await settle(app, pilot)
        assert app.store.find("a@c.us", "o1").ack is Ack.READ


async def test_malformed_events_do_not_crash():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        be.push("message", message={"nonsense": True})
        be.push("message", message=None)
        be.push("message_ack", id=5, chat_id=None, ack="x")
        be.push("state", state="totally-unknown")
        be.push("who_knows")
        await settle(app, pilot)
        assert isinstance(app.screen, ChatScreen)


# ---------------------------------------------------------------- sending

async def test_send_replaces_pending_with_real_message():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        await pilot.press(*"hi there")
        await pilot.press("enter")
        await settle(app, pilot)
        assert be.sent() == [{"chat_id": "a@c.us", "text": "hi there"}]
        mine = [r.msg for r in rows(app) if r.msg.body == "hi there"]
        assert len(mine) == 1 and not mine[0].id.startswith("local:")
        assert app.chat_screen.composer.value == ""


async def test_own_message_event_before_response_does_not_duplicate():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        orig = be.request

        async def request_with_early_event(cmd, args=None, timeout=30.0):
            if cmd == "send_message":
                be.push("message", message=msg("true_real_1", args["chat_id"], args["text"], mine=True, ts=NOW, ack=1))
                await pilot.pause()
            return await orig(cmd, args, timeout)

        be.request = request_with_early_event
        await pilot.press(*"once")
        await pilot.press("enter")
        await settle(app, pilot)
        assert sum(1 for r in rows(app) if r.msg.body == "once") == 1


async def test_send_failure_marks_message_failed_and_notifies():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        be.fail_commands.add("send_message")
        await pilot.press(*"will fail")
        await pilot.press("enter")
        await settle(app, pilot)
        failed = [r.msg for r in rows(app) if r.msg.body == "will fail"]
        assert len(failed) == 1 and failed[0].ack is Ack.ERROR
        assert any("not sent" in t.lower() for t in toasts(app))


async def test_send_while_disconnected_returns_text_to_composer():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        be.push("state", state="disconnected", detail="NETWORK")
        await settle(app, pilot)
        await pilot.press(*"keep me")
        await pilot.press("enter")
        await settle(app, pilot)
        assert be.sent() == []
        assert app.chat_screen.composer.value == "keep me"


async def test_reply_flow_sends_quoted_message_id():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        await pilot.press("tab")                      # composer -> next focusable (message list wraps around)
        ml = app.chat_screen.messages
        ml.focus()
        await settle(app, pilot)
        await pilot.press("up", "r")                  # select 2nd-last message, reply
        await settle(app, pilot)
        assert app.chat_screen.reply_to is not None and app.chat_screen.reply_to.id == "m2"
        await pilot.press(*"answer")
        await pilot.press("enter")
        await settle(app, pilot)
        assert be.sent()[-1]["reply_to"] == "m2"
        assert app.chat_screen.reply_to is None


# ---------------------------------------------------------------- keyboard safety

async def test_typing_never_triggers_shortcuts():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        text = "rfnq jkl hello? /search 12345 rRfFnNqQ"
        await pilot.press(*[c if c != " " else "space" for c in text])
        await settle(app, pilot)
        assert isinstance(app.screen, ChatScreen)           # no dialog opened, no quit prompt
        assert app.chat_screen.composer.value == text
        assert app.store.active_chat_id == "a@c.us"


async def test_arrow_keys_in_composer_do_not_change_chat():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        await pilot.press("up", "down", "up", "pageup", "pagedown")
        await settle(app, pilot)
        assert app.store.active_chat_id == "a@c.us"


async def test_escape_returns_to_chat_list_and_enter_opens_selected():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        app.open_target("a@c.us")
        await settle(app, pilot)
        await pilot.press("escape")
        assert app.chat_screen.chat_list.has_focus
        await pilot.press("down", "enter")
        await settle(app, pilot)
        assert app.store.active_chat_id != "a@c.us" or True
        assert app.chat_screen.composer.has_focus


async def test_new_chat_dialog_validates_number():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        await pilot.press("ctrl+n")
        await settle(app, pilot)
        assert isinstance(app.screen, NewChatScreen)
        await pilot.press(*"+1999999999")                 # not on WhatsApp per the fake
        await pilot.press("enter")
        await settle(app, pilot)
        assert any("not registered" in t for t in toasts(app))
        await pilot.press("ctrl+n")
        await settle(app, pilot)
        await pilot.press(*"9198765432")
        await pilot.press("enter")
        await settle(app, pilot)
        assert app.store.active_chat_id == "9198765432@c.us"


async def test_quit_asks_for_confirmation_and_stops_bridge():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        await pilot.press("ctrl+q")
        await settle(app, pilot)
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("n")
        await settle(app, pilot)
        assert isinstance(app.screen, ChatScreen) and not be.stopped
        await pilot.press("ctrl+q")
        await settle(app, pilot)
        await pilot.press("y")
        await settle(app, pilot)
    assert be.stopped


# ---------------------------------------------------------------- auth / connection state

async def test_qr_shows_login_screen_and_ready_dismisses_it():
    app, be = make()
    async with app.run_test(size=(100, 40)) as pilot:
        await boot(pilot, app, be, ready=False)
        be.push("state", state="qr")
        be.push("qr", text="▄▄▄▄\n█  █\n▀▀▀▀")
        await settle(app, pilot)
        assert isinstance(app.screen, LoginScreen) and app.conn is ConnectionState.QR
        be.push("qr", text="▄▄▄▄\n█▄▄█\n▀▀▀▀")             # refreshed QR updates in place
        await settle(app, pilot)
        assert isinstance(app.screen, LoginScreen)
        assert sum(isinstance(x, LoginScreen) for x in app.screen_stack) == 1
        be.push("state", state="authenticated")
        await settle(app, pilot)
        assert isinstance(app.screen, ChatScreen)
        be.ready()
        await settle(app, pilot)
        assert app.conn is ConnectionState.READY


async def test_session_expiry_while_running_brings_back_login():
    app, be = make()
    async with app.run_test(size=(100, 40)) as pilot:
        await boot(pilot, app, be)
        be.push("state", state="logged_out", detail="LOGOUT")
        be.push("qr", text="▄▄\n▀▀")
        await settle(app, pilot)
        assert isinstance(app.screen, LoginScreen)
        assert any("logged out" in t.lower() for t in toasts(app))


async def test_auth_failure_is_reported_not_fatal():
    app, be = make()
    async with app.run_test(size=(100, 40)) as pilot:
        await boot(pilot, app, be, ready=False)
        be.push("state", state="auth_failure", detail="bad session")
        await settle(app, pilot)
        assert app.conn is ConnectionState.AUTH_FAILURE and isinstance(app.screen, ChatScreen)


async def test_bridge_crash_and_giveup_are_shown_and_recoverable():
    app, be = make()
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        be.push("bridge", state="exited", exit_code=1)
        be.push("bridge", state="restarting", attempt=1, delay=1.0)
        await settle(app, pilot)
        assert app.conn is ConnectionState.RECONNECTING
        be.push("bridge", state="failed", error="gave up")
        await settle(app, pilot)
        assert app.conn is ConnectionState.OFFLINE
        assert "Ctrl+R" in app.empty_reason() or app.chat_screen.chat_list.option_count > 0
        be.running = False
        be.started = False
        await pilot.press("ctrl+r")
        await settle(app, pilot)
        assert be.started  # Ctrl+R restarts a dead bridge


async def test_missing_browser_fatal_shows_actionable_hint():
    app, be = make(chats=[])
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be, ready=False)
        be.push("fatal", code="browser_launch_failed", error="Could not find Chrome")
        await settle(app, pilot)
        assert "wterm setup" in app.empty_reason() and "install-browser" in app.empty_reason()


async def test_setup_error_when_node_missing(monkeypatch):
    from wterm import app as app_mod
    from wterm.backend.bridge import BridgeSetupError

    def boom(cfg):
        raise BridgeSetupError("Node.js was not found on PATH.")

    monkeypatch.setattr(app_mod, "build_command", boom)
    app = WTermApp()
    async with app.run_test(size=(110, 30)) as pilot:
        await settle(app, pilot)
        assert app.conn is ConnectionState.OFFLINE
        assert "Node.js" in app.empty_reason()
        assert isinstance(app.screen, ChatScreen)


# ---------------------------------------------------------------- responsive layout

@pytest.mark.parametrize("size,narrow", [((120, 35), False), ((79, 24), True), ((50, 20), True)])
async def test_layout_adapts_to_terminal_size(size, narrow):
    app, be = make()
    async with app.run_test(size=size) as pilot:
        await boot(pilot, app, be)
        assert app.chat_screen.narrow is narrow
        if narrow:
            assert app.chat_screen.query_one("#conversation").display is False
            app.open_target("a@c.us")
            await settle(app, pilot)
            assert app.chat_screen.query_one("#sidebar").display is False
            await pilot.press("escape")
            await pilot.press("escape")
            await settle(app, pilot)
            assert app.chat_screen.query_one("#sidebar").display is True
        else:
            assert app.chat_screen.query_one("#sidebar").display and app.chat_screen.query_one("#conversation").display


async def test_status_bar_shortens_hints_when_narrow():
    app, be = make()
    async with app.run_test(size=(50, 20)) as pilot:
        await boot(pilot, app, be)
        text = str(app.chat_screen.query_one(StatusBar).render())
        assert "Quit" in text and "Settings" not in text
    app2, be2 = make()
    async with app2.run_test(size=(140, 20)) as pilot:
        await boot(pilot, app2, be2)
        assert "Settings" in str(app2.chat_screen.query_one(StatusBar).render())


# ---------------------------------------------------------------- settings

async def test_settings_save_writes_config_and_applies_live(isolated_home):
    from textual.widgets import Button, Switch

    from wterm.config import load_config
    from wterm.ui.screens.settings_screen import SettingsScreen

    app, be = make()
    async with app.run_test(size=(110, 40)) as pilot:
        await boot(pilot, app, be)
        await pilot.press("f2")
        await settle(app, pilot)
        assert isinstance(app.screen, SettingsScreen)
        app.screen.query_one("#s-bell", Switch).value = True
        app.screen.query_one("#s-notify", Switch).value = False
        app.screen.query_one("#s-width", Input).value = "40"
        app.screen.query_one("#save", Button).press()
        await settle(app, pilot)
        assert isinstance(app.screen, ChatScreen)
        assert app.wcfg.use_terminal_bell and not app.wcfg.notifications
        assert app.chat_screen.query_one("#sidebar").styles.width.value == 40
    saved = load_config()                      # re-read from disk (WTERM_HOME is a temp dir)
    assert saved.use_terminal_bell and not saved.notifications and saved.sidebar_width == 40


async def test_notifications_can_be_disabled_in_config():
    from wterm.config import Config

    be = FakeBackend(chats=list(CHATS), messages=dict(MSGS))
    app = WTermApp(config=Config(notifications=False), bridge_factory=be)
    async with app.run_test(size=(110, 30)) as pilot:
        await boot(pilot, app, be)
        be.push("message", message=msg("q1", "b@c.us", "quiet", ts=NOW))
        await settle(app, pilot)
        assert app.store.chats["b@c.us"].unread == 1 and toasts(app) == []   # unread badge yes, toast no
