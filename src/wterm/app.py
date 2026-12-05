"""WTerm application controller.

The UI never touches the subprocess directly: it reads from ChatStore and asks this class
to do things; this class talks to the Bridge (the Node.js side) and updates the store/UI.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from textual.app import App
from textual.binding import Binding
from textual.message import Message as TextualMessage

from wterm.backend.bridge import Bridge, BridgeError, BridgeSetupError, build_command
from wterm.backend.events import Event
from wterm.backend.models import Ack, Chat, ConnectionState, Contact, Message, Quoted, number_from_id
from wterm.backend.store import ChatStore
from wterm.config import Config, load_config, save_config
from wterm.format import truncate
from wterm.ui.screens.chat_screen import ChatScreen
from wterm.ui.screens.dialogs import ConfirmScreen, NewChatScreen
from wterm.ui.screens.login_screen import LoginScreen
from wterm.ui.screens.settings_screen import SettingsScreen
from wterm.ui.styles import CSS

log = logging.getLogger("wterm.app")

BROWSER_HINT = (
    "Chrome/Chromium could not be started by the bridge.\n"
    "Fix: quit and run  wterm setup  (installs Chrome for the bridge), or in the bridge folder run\n"
    "npm run install-browser, or set browser_path in config.ini to your Chrome/Edge."
)


class BridgeEventMsg(TextualMessage):
    """Carries a bridge event into Textual's message queue so UI work happens in-order, on the UI task."""

    def __init__(self, event: Event) -> None:
        super().__init__()
        self.event = event


BridgeFactory = Callable[[Callable[[Event], None]], Any]


class WTermApp(App[None]):
    TITLE = "WTerm"
    CSS = CSS
    ENABLE_COMMAND_PALETTE = False
    inherit_bindings = False
    BINDINGS = [Binding("ctrl+q", "request_quit", "Quit", priority=True)]

    def __init__(self, config: Config | None = None, bridge_factory: BridgeFactory | None = None) -> None:
        self.wcfg = config or load_config()
        super().__init__()
        self.store = ChatStore()
        self.bridge: Any = None
        self._bridge_factory = bridge_factory
        self.conn = ConnectionState.STARTING
        self.load_percent: int | None = None
        self.me: dict[str, Any] | None = None
        self.fatal_hint: str | None = None
        self.qr_text: str | None = None
        self.loading_chats = False
        self.status_extra = ""
        self._chat_screen: ChatScreen | None = None
        self._local_seq = 0
        self._stopped = False

    def get_css_variables(self) -> dict[str, str]:
        v = super().get_css_variables()
        c = self.wcfg
        v.update({
            "wt-accent": c.accent, "wt-bg": c.background, "wt-panel": c.panel,
            "wt-in": c.incoming, "wt-out": c.outgoing, "wt-text": c.text, "wt-muted": c.muted,
        })
        return v

    # ------------------------------------------------------------ lifecycle

    async def on_mount(self) -> None:
        self._chat_screen = ChatScreen()
        self.push_screen(self._chat_screen)  # not awaited: awaiting inside on_mount would deadlock the pump
        self.run_worker(self.start_bridge(), group="boot", exclusive=True)

    async def start_bridge(self) -> None:
        try:
            if self._bridge_factory is not None:
                self.bridge = self._bridge_factory(self._on_bridge_event)
            else:
                command, env, cwd = build_command(self.wcfg)
                self.bridge = Bridge(command, env=env, cwd=cwd, on_event=self._on_bridge_event)
        except BridgeSetupError as exc:
            self.conn = ConnectionState.OFFLINE
            self.fatal_hint = str(exc)
            self.notify(str(exc), title="Cannot start WhatsApp bridge", severity="error", timeout=20, markup=False)
            self.refresh_ui()
            return
        self.conn = ConnectionState.STARTING
        self.refresh_ui()
        await self.bridge.start()

    async def on_unmount(self) -> None:
        await self.shutdown_bridge()

    async def shutdown_bridge(self) -> None:
        if self._stopped or self.bridge is None:
            return
        self._stopped = True
        try:
            await self.bridge.stop()
        except Exception:
            log.exception("error while stopping the bridge")

    def action_request_quit(self) -> None:
        def done(yes: bool | None) -> None:
            if yes:
                self.run_worker(self._quit(), group="quit")

        self.push_screen(ConfirmScreen("Quit WTerm?", "WhatsApp stays linked; your session is kept for next time.",
                                       yes="Quit", no="Stay"), done)

    async def _quit(self) -> None:
        self.notify("Shutting down…", timeout=3)
        await self.shutdown_bridge()
        self.exit()

    # ------------------------------------------------------------ small helpers

    @property
    def chat_screen(self) -> ChatScreen | None:
        cs = self._chat_screen
        return cs if cs is not None and cs.is_mounted else None

    def refresh_ui(self) -> None:
        cs = self.chat_screen
        if cs:
            cs.refresh_all()

    def empty_reason(self) -> str:
        if self.fatal_hint:
            return self.fatal_hint
        if self.conn is ConnectionState.READY:
            return "No conversations yet.\nPress Ctrl+N to start one."
        if self.conn is ConnectionState.QR:
            return "Waiting for you to scan\nthe QR code…"
        if self.conn in (ConnectionState.DISCONNECTED, ConnectionState.OFFLINE, ConnectionState.LOGGED_OUT):
            return "Not connected to WhatsApp.\nPress Ctrl+R to retry."
        return "Connecting to WhatsApp…\nThe first start can take\nup to a minute."

    @property
    def ready(self) -> bool:
        return self.conn is ConnectionState.READY and self.bridge is not None and self.bridge.running

    # ------------------------------------------------------------ bridge events

    def _on_bridge_event(self, event: Event) -> None:
        self.post_message(BridgeEventMsg(event))

    async def on_bridge_event_msg(self, msg: BridgeEventMsg) -> None:
        try:
            await self._handle_event(msg.event)
        except Exception:
            log.exception("failed handling bridge event %s", msg.event.name)

    async def _handle_event(self, ev: Event) -> None:
        name, d = ev.name, ev.data
        if name == "state":
            await self._on_state(d)
        elif name == "qr":
            await self._on_qr(str(d.get("text") or ""))
        elif name == "message":
            await self._handle_incoming(d.get("message"))
        elif name == "message_ack":
            self._on_ack(d)
        elif name == "fatal":
            self._on_fatal(d)
        elif name == "bridge":
            await self._on_bridge_state(d)
        elif name == "browser":
            self._on_browser(d)
        elif name == "protocol_error":
            log.warning("bridge reported a protocol error")

    async def _on_state(self, d: dict[str, Any]) -> None:
        state = ConnectionState.parse(d.get("state"))
        self.conn = state
        self.load_percent = d.get("percent") if state is ConnectionState.LOADING else None
        if state in (ConnectionState.AUTHENTICATED, ConnectionState.READY):
            await self._close_login()
        if state is ConnectionState.READY:
            self.me = d.get("me") if isinstance(d.get("me"), dict) else None
            self.store.my_number = str((self.me or {}).get("number") or "")
            self.fatal_hint = None
            self.status_extra = ""
            self.run_worker(self.sync_all(), group="sync", exclusive=True)
        elif state is ConnectionState.LOGGED_OUT:
            self.notify("This WhatsApp session was logged out. Scan a new QR code to continue.",
                        severity="warning", timeout=10, markup=False)
        elif state is ConnectionState.AUTH_FAILURE:
            self.notify(f"WhatsApp authentication failed: {d.get('detail') or 'unknown reason'}",
                        severity="error", timeout=15, markup=False)
        elif state is ConnectionState.DISCONNECTED:
            self.notify(f"Disconnected from WhatsApp ({d.get('detail') or 'connection lost'}).",
                        severity="warning", timeout=10, markup=False)
        self.refresh_ui()

    async def _on_qr(self, text: str) -> None:
        self.qr_text = text
        self.conn = ConnectionState.QR
        top = self.screen
        if isinstance(top, LoginScreen):
            top.set_qr(text)
        else:
            reason = "Your previous session has expired or was unlinked." if self.store.chats else ""
            await self.push_screen(LoginScreen(text, reason))
        self.refresh_ui()

    async def _close_login(self) -> None:
        if isinstance(self.screen, LoginScreen):
            await self.pop_screen()
            cs = self.chat_screen
            if cs:
                cs.chat_list.focus()

    def _on_browser(self, d: dict[str, Any]) -> None:
        if d.get("source") == "system":
            self.notify(f"Puppeteer's Chrome is not installed, so the bridge is using {d.get('path')}. "
                        "Run `wterm setup` to install the recommended browser.",
                        title="Using system browser", severity="warning", timeout=12, markup=False)

    def _on_fatal(self, d: dict[str, Any]) -> None:
        code, err = d.get("code"), str(d.get("error") or "unknown error")
        self.fatal_hint = BROWSER_HINT if code == "browser_launch_failed" else f"WhatsApp bridge error: {err}"
        self.notify(self.fatal_hint, title="WhatsApp bridge", severity="error", timeout=20, markup=False)
        self.refresh_ui()

    async def _on_bridge_state(self, d: dict[str, Any]) -> None:
        st = d.get("state")
        if st == "exited":
            self.conn = ConnectionState.DISCONNECTED
            self.notify(f"The WhatsApp bridge stopped (exit code {d.get('exit_code')}).",
                        severity="warning", timeout=8, markup=False)
        elif st == "restarting":
            self.conn = ConnectionState.RECONNECTING
            self.status_extra = f"retry {d.get('attempt')} in {d.get('delay'):.0f}s" if d.get("delay") is not None else ""
        elif st == "failed":
            self.conn = ConnectionState.OFFLINE
            self.status_extra = ""
            msg = d.get("error") or "the WhatsApp bridge is not running"
            if not self.fatal_hint:
                self.fatal_hint = f"{msg}\nPress Ctrl+R to try again."
            self.notify(f"{msg} Press Ctrl+R to retry.", severity="error", timeout=15, markup=False)
        elif st == "malformed":
            log.warning("bridge sent %s malformed line(s)", d.get("count"))
        self.refresh_ui()

    # ------------------------------------------------------------ data loading

    async def sync_all(self) -> None:
        if self.bridge is None:
            return
        self.loading_chats = True
        self.refresh_ui()
        try:
            raw = await self.bridge.request("get_chats", timeout=120)
            chats: list[Chat] = []
            for item in raw or []:
                try:
                    chats.append(Chat.from_dict(item))
                except ValueError:
                    continue
            self.store.set_chats(chats)
        except BridgeError as exc:
            self.notify(f"Could not load conversations: {exc}", severity="error", timeout=10, markup=False)
        finally:
            self.loading_chats = False
            self.refresh_ui()
        try:
            raw = await self.bridge.request("get_contacts", timeout=120)
            contacts = []
            for item in raw or []:
                try:
                    contacts.append(Contact.from_dict(item))
                except ValueError:
                    continue
            self.store.set_contacts(contacts)
            self.refresh_ui()
        except BridgeError as exc:
            log.warning("contacts unavailable: %s", exc)
        active = self.store.active_chat_id
        if active:  # catch up on anything missed while disconnected
            await self.load_history(active, render=True)

    async def load_history(self, chat_id: str, *, limit: int | None = None, render: bool = True) -> int:
        """Fetch messages from the bridge into the store. Returns the number of NEW messages."""
        if not self.ready:
            return 0
        limit = limit or self.wcfg.backlog_messages
        try:
            raw = await self.bridge.request("get_messages", {"chat_id": chat_id, "limit": limit}, timeout=60)
        except BridgeError as exc:
            self.notify(f"Could not load messages: {exc}", severity="error", timeout=8, markup=False)
            return 0
        msgs = []
        for item in raw or []:
            try:
                msgs.append(Message.from_dict(item))
            except ValueError:
                continue
        added = self.store.add_messages(msgs, history=True)
        if render and self.store.active_chat_id == chat_id and self.chat_screen:
            await self.chat_screen.messages.render_messages(self.store.messages_for(chat_id))
        self.refresh_ui()
        return added

    # ------------------------------------------------------------ opening chats

    def open_target(self, target: str) -> None:
        self.run_worker(self.start_target(target), group="open", exclusive=True)

    async def start_target(self, target: str) -> None:
        kind, _, value = target.partition(":")
        if kind == "contact":
            name = self.store.contact_name(value) or ""
            self.store.get_or_create_chat(value, name)
            await self.open_chat(value)
        elif kind == "number":
            if not self.ready:
                self.notify("Not connected to WhatsApp yet.", severity="warning", markup=False)
                return
            try:
                res = await self.bridge.request("resolve_number", {"number": value}, timeout=30)
            except BridgeError as exc:
                self.notify(str(exc), severity="error", markup=False)
                return
            if not res:
                self.notify(f"+{value} is not registered on WhatsApp.", severity="warning", markup=False)
                return
            self.store.get_or_create_chat(res["id"])
            await self.open_chat(res["id"])
        elif kind == "chat":
            await self.open_chat(value)
        else:  # plain chat id from the chat list (ids contain '@' but never a ':' prefix we use)
            await self.open_chat(target)

    async def open_chat(self, chat_id: str) -> None:
        cs = self.chat_screen
        if cs is None:
            return
        chat = self.store.get_or_create_chat(chat_id)
        had_unread = chat.unread > 0
        self.store.set_active(chat_id)
        cs.show_chat_opened(chat)
        cached = self.store.messages_for(chat_id)
        await cs.messages.render_messages(cached) if cached else await cs.messages.show_placeholder("Loading messages…")
        cs.messages.loading = not cached and self.ready
        try:
            if self.ready:
                await self.load_history(chat_id)
                if self.store.active_chat_id == chat_id and not self.store.messages_for(chat_id):
                    await cs.messages.render_messages([])
                if had_unread:
                    self.mark_read_background(chat_id)
            elif not cached:
                await cs.messages.show_placeholder("Not connected.\nMessages will load when WhatsApp is ready.")
        finally:
            cs.messages.loading = False
        self.refresh_ui()

    def close_active_chat(self) -> None:
        self.store.set_active(None)
        self.refresh_ui()

    def mark_read_background(self, chat_id: str) -> None:
        async def _mark() -> None:
            try:
                await self.bridge.request("mark_read", {"chat_id": chat_id}, timeout=15)
            except BridgeError as exc:
                log.debug("mark_read failed: %s", exc)

        if self.ready:
            self.run_worker(_mark(), group="mark_read")

    async def load_older(self) -> None:
        chat_id = self.store.active_chat_id
        cs = self.chat_screen
        if not chat_id or cs is None:
            return
        current = self.store.messages_for(chat_id)
        first_id = current[0].id if current else None
        want = len(current) + self.wcfg.backlog_messages
        added = await self.load_history(chat_id, limit=want, render=True)
        if added == 0:
            self.notify("No older messages available.", timeout=3, markup=False)
        elif first_id:
            cs.messages.reveal(first_id)

    # ------------------------------------------------------------ sending

    async def send_message(self, text: str, reply: Message | None = None) -> None:
        chat_id = self.store.active_chat_id
        cs = self.chat_screen
        if not chat_id or cs is None:
            self.notify("Open a conversation first.", severity="warning", markup=False)
            return
        if not self.ready:
            self.notify("Not connected to WhatsApp: message not sent.", severity="error", markup=False)
            cs.composer.value = text  # give the text back instead of losing it
            return
        self._local_seq += 1
        temp = Message(
            id=f"local:{self._local_seq}", chat_id=chat_id, body=text, timestamp=time.time(), from_me=True,
            sender_id="me", ack=Ack.PENDING,
            reply_to=Quoted(reply.id, reply.body, reply.type, reply.sender_id) if reply else None,
        )
        self.store.add_message(temp)
        await cs.messages.append_message(temp)
        self.refresh_ui()
        args: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if reply and not reply.id.startswith("local:"):
            args["reply_to"] = reply.id
        try:
            res = await self.bridge.request("send_message", args, timeout=60)
            real = Message.from_dict(res)
        except (BridgeError, ValueError) as exc:
            temp.ack = Ack.ERROR
            cs.messages.refresh_message(temp)
            self.notify(f"Message not sent: {exc}", severity="error", timeout=10, markup=False)
            self.refresh_ui()
            return
        await self._drop_local(temp)
        self.store.add_message(real)
        if self.store.active_chat_id == real.chat_id:
            await cs.messages.append_message(self.store.find(real.chat_id, real.id) or real)
        self.refresh_ui()

    async def _drop_local(self, temp: Message) -> None:
        if self.store.remove_message(temp.chat_id, temp.id) and self.chat_screen:
            await self.chat_screen.messages.remove_message(temp.id)

    # ------------------------------------------------------------ incoming

    async def _handle_incoming(self, raw: Any) -> None:
        try:
            msg = Message.from_dict(raw)
        except ValueError:
            return
        cs = self.chat_screen
        active = self.store.active_chat_id
        if msg.from_me:  # the real copy of something we sent: replace the pending placeholder
            for m in self.store.messages_for(msg.chat_id):
                if m.id.startswith("local:") and m.ack == Ack.PENDING and m.body == msg.body:
                    await self._drop_local(m)
                    break
        is_new = self.store.add_message(msg)
        if cs is not None and msg.chat_id == active:
            await cs.messages.append_message(self.store.find(msg.chat_id, msg.id) or msg)
            if is_new and not msg.from_me:
                self.mark_read_background(msg.chat_id)
        elif is_new and not msg.from_me:
            self._notify_incoming(msg)
        self.refresh_ui()

    def _on_ack(self, d: dict[str, Any]) -> None:
        mid, cid = d.get("id"), d.get("chat_id")
        if not isinstance(mid, str) or not isinstance(cid, str):
            return
        msg = self.store.update_ack(cid, mid, Ack.coerce(d.get("ack")))
        cs = self.chat_screen
        if msg is not None and cs is not None and cid == self.store.active_chat_id:
            cs.messages.refresh_message(msg)
        self.refresh_ui()

    def _notify_incoming(self, msg: Message) -> None:
        """In-TUI toast. It never takes focus, so it cannot interrupt typing."""
        chat = self.store.chats.get(msg.chat_id)
        title = self.store.chat_title(chat) if chat else self.store.display_name(msg.chat_id, msg.sender_name)
        body = truncate(msg.text, 80)
        if chat and chat.is_group:
            body = f"{self.store.sender_label(msg)}: {body}"
        if self.wcfg.notifications:
            self.notify(body, title=title, timeout=self.wcfg.notification_timeout, markup=False)
        if self.wcfg.use_terminal_bell:
            self.bell()

    # ------------------------------------------------------------ dialogs / actions

    def start_new_chat_dialog(self) -> None:
        def done(target: str | None) -> None:
            if target:
                self.open_target(target)

        self.push_screen(NewChatScreen(), done)

    def open_settings(self) -> None:
        def done(result: Any) -> None:
            if isinstance(result, Config):
                try:
                    save_config(result)
                except OSError as exc:
                    self.notify(f"Could not save settings: {exc}", severity="error", markup=False)
                self.wcfg = result
                cs = self.chat_screen
                if cs:
                    cs.apply_layout()
                self.refresh_ui()
                self.notify("Settings saved.", timeout=3, markup=False)
            elif result == "logout":
                self.confirm_logout()

        self.push_screen(SettingsScreen(self.wcfg), done)

    def confirm_logout(self) -> None:
        def done(yes: bool | None) -> None:
            if yes:
                self.run_worker(self.logout(), group="logout")

        self.push_screen(ConfirmScreen(
            "Log out of WhatsApp?",
            "This unlinks WTerm from your account and deletes the local session. You will need to scan a QR code again.",
            yes="Log out", no="Cancel"), done)

    async def logout(self) -> None:
        if not self.ready:
            self.notify("Not connected: cannot log out right now.", severity="error", markup=False)
            return
        try:
            await self.bridge.request("logout", timeout=30)
        except BridgeError as exc:
            self.notify(f"Log out failed: {exc}", severity="error", markup=False)
            return
        self.store = ChatStore()
        self.me = None
        cs = self.chat_screen
        if cs:
            await cs.messages.show_placeholder("Logged out.")
        self.notify("Logged out. Scan a new QR code to link again.", timeout=8, markup=False)
        self.refresh_ui()

    async def refresh_everything(self) -> None:
        if self.bridge is None:
            await self.start_bridge()
            return
        if not self.bridge.running:
            self.fatal_hint = None
            self.notify("Restarting the WhatsApp bridge…", timeout=4, markup=False)
            self.conn = ConnectionState.STARTING
            self.refresh_ui()
            await self.bridge.start()
            return
        if self.ready:
            self.notify("Refreshing conversations…", timeout=2, markup=False)
            await self.sync_all()
        else:
            self.notify("Still connecting to WhatsApp…", timeout=3, markup=False)
