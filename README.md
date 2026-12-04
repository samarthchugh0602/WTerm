# WTerm (UNDER BUILDING......)

A WhatsApp-style messaging client that runs inside Windows CMD and PowerShell (and works on macOS/Linux terminals too).

> **Unofficial.** WTerm talks to WhatsApp through the WhatsApp Web protocol using the community library
> [whatsapp-web.js](https://github.com/pedroslopez/whatsapp-web.js). It is **not** affiliated with, endorsed by or
> supported by WhatsApp or Meta. WhatsApp's terms do not permit unofficial clients, and accounts using them can be
> restricted. Use it for your own personal chats only, at your own risk. WTerm has no bulk-messaging or automation
> features and never will.

```
 ◉ WTerm  unofficial        │ Alice Johnson                        +91…  ·  Connected
 ╭ Search chats ──────────╮ │
 │                         │ │              Yesterday
 ╰─────────────────────────╯ │  ┌───────────────────────────┐
  Bob                Yesterday│  │ Hey! Are we still on?  13:57│
  ok                          │  └───────────────────────────┘
  Alice Johnson         14:56 │            ┌───────────────────────────────┐
  ✓ Sent but not yet…       2 │            │ Yes! Table is booked.  14:50 ✓✓│
  Weekend Trip          13:50 │            └───────────────────────────────┘
  ✓✓ Booked the hotel!        │ ╭ Type a message · Enter to send ─────────────╮
 ● Connected │ 1 unread chat     ^F Search  ^N New  ^R Refresh  F2 Settings  ^Q Quit
```
(Illustrative; real rendering uses a dark theme with green accents.)

## Status: what is and is not verified

Be aware of this before relying on it. The project was built and tested in a Linux sandbox with no WhatsApp account,
no phone and no Windows machine.

| Verified here | How |
|---|---|
| Python UI, store, config, models, JSON-lines protocol, CLI | 100+ automated tests (`pytest`) |
| Python ⇄ Node subprocess handling: framing, 3 MB lines, timeouts, crashes + restart with back-off, garbage output, protocol mismatch, no restart loop on a missing browser | integration tests against a **fake** bridge |
| `bridge.js` command handlers, serialisation, event filtering, QR rendering, graceful exit | integration tests against a **stub** of whatsapp-web.js |
| Real TUI in a pseudo-terminal, real `bridge.js`, real subprocess pipe, clean quit with no leftover process | `tests/test_e2e_pty.py` (library stubbed) |
| Real `bridge.js` + real whatsapp-web.js fail cleanly when no browser exists | run manually |

| **Not verified (you must check)** | |
|---|---|
| Real QR linking, real chats, history, sending, receiving, session persistence | needs your phone — see *Live verification* |
| Windows CMD / PowerShell / Windows Terminal rendering and keyboard behaviour | needs Windows |
| Python 3.14 | tested on 3.12; Textual 8.2.8 lists 3.14 support, and the code uses nothing version-specific |
| The Windows-only code paths (UTF-8/ANSI console setup, `taskkill` tree kill, `CREATE_NO_WINDOW`) | written defensively, never executed |

whatsapp-web.js is reverse-engineered and breaks whenever WhatsApp changes its web client. If login or messaging
suddenly stops working, update the library (`npm update whatsapp-web.js` in `whatsapp/`) and check its issue tracker.

## Requirements

* Windows 10/11 (or macOS/Linux)
* Python 3.11+ (written to be 3.14-compatible)
* Node.js 18+ (<https://nodejs.org>)
* A Chromium-based browser for the bridge: puppeteer downloads Chrome on `npm install` (~150 MB),
  **or** point WTerm at the Microsoft Edge/Chrome you already have (see below).
* A terminal with UTF-8 and a font that has box-drawing characters: **Windows Terminal** is recommended; classic
  `cmd.exe` works but legacy raster fonts render poorly.

Pinned/checked versions: Textual 8.2.8, whatsapp-web.js 1.34.8 (puppeteer 24.38, Node ≥ 18), qrcode-terminal 0.12.0.

## Install

PowerShell or CMD, from the project folder:

```bat
python -m venv .venv
.venv\Scripts\activate            :: PowerShell: .venv\Scripts\Activate.ps1
pip install -e .

cd whatsapp
npm install
cd ..
```

Install in editable mode (`-e`): the Node bridge lives in the `whatsapp/` folder next to `src/`, and WTerm locates it
relative to the source tree (or via `WTERM_BRIDGE_DIR`).

**Use Edge instead of downloading Chrome** (optional): create `%APPDATA%\wterm\config.ini` with

```ini
[general]
browser_path = C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe
```

and skip the download with `set PUPPETEER_SKIP_DOWNLOAD=true` before `npm install`. (Edge is Chromium, but this
combination is untested.)

## Use

```bat
wterm login        :: shows a QR code; scan it with your phone
wterm              :: opens the full interface
wterm status       :: environment + session info   (add --live to test the connection)
wterm logout       :: unlink this device and delete the local session
wterm --version
wterm --help
```

### Linking your account

1. Run `wterm login` and wait (first start can take up to a minute while the browser loads WhatsApp Web).
2. On your phone: **WhatsApp ▸ Settings ▸ Linked devices ▸ Link a device**.
3. Scan the QR code in the terminal. It refreshes automatically.
4. When it prints `Linked as …`, the session is saved; run `wterm`.

The QR is drawn assuming a **dark** terminal background (white blocks on black). On a light theme it will look
inverted and may not scan. If the terminal window is too small the code will be cut off: enlarge it or reduce the
font size. If your session later expires or is unlinked from the phone, WTerm shows the QR screen again.

### Keyboard

| Key | Action |
|---|---|
| ↑ / ↓ | Move through the chat list (when it has focus) |
| Enter | Open the selected chat · send the message in the composer |
| Esc | Back to the chat list (cancels a reply / clears search first) |
| Ctrl+F | Search chats and contacts (Enter opens the first result) |
| Ctrl+N | Start a conversation: pick a contact or type a number with country code |
| Ctrl+R | Refresh conversations (also restarts a stopped bridge) |
| Page Up / Page Down | Scroll the message history (Page Up at the top loads older messages) |
| Ctrl+B | Load older messages |
| Tab | Cycle focus; with the message list focused: ↑/↓ select a message, **r** replies to it |
| F2 | Settings (notifications, bell, sidebar width, log out) |
| Ctrl+Q | Quit (asks for confirmation) |

Every global shortcut is a Ctrl/Fn chord, so ordinary typing in the composer (including `r`, `q`, `/`, digits and the
arrow keys) can never trigger navigation. This is covered by a test.

On terminals narrower than 80 columns WTerm shows one pane at a time (chat list **or** conversation).

### Notifications

Incoming messages for chats you are not looking at show a toast inside the TUI. Toasts never take keyboard focus,
so they cannot interrupt typing. `use_terminal_bell = true` additionally rings the terminal bell.

### Configuration

`%APPDATA%\wterm\config.ini` (created by the settings screen, or by hand):

```ini
[general]
notifications = true
use_terminal_bell = false
notification_timeout = 5
backlog_messages = 50      ; messages loaded per chat / per "older" request
chat_limit = 200
browser_path =
ascii_icons = false        ; ASCII ticks for consoles that cannot render ✓

[ui]
sidebar_width = 34

[colors]
accent = #00a884
background = #0b141a
panel = #111b21
incoming = #202c33
outgoing = #005c4b
text = #e9edef
muted = #8696a0
```

## Security and privacy

* WhatsApp Web session data (cookies, keys) is stored by whatsapp-web.js in `%APPDATA%\wterm\session\`.
  **Treat that folder like a password: anyone who can read it can use your WhatsApp session.**
  WTerm does **not** encrypt it. On Windows it relies on your user profile's normal permissions; on Linux/macOS the
  folder is created owner-only.
* Nothing is uploaded anywhere by WTerm. It talks only to WhatsApp (via the bridge's browser) and your terminal.
* Logs (`%APPDATA%\wterm\logs\wterm.log`) contain connection events and errors only: no message text, no contact
  names, no session data. The raw QR pairing payload is never forwarded from the bridge or logged; long token-like
  strings from the bridge's stderr are redacted before logging.
* Media is **never downloaded automatically**; attachments are shown as labels such as `[Photo]` or `[Voice message]`.
* Never commit the session folder. `.gitignore` excludes the usual locations.
* `wterm logout` unlinks the device via WhatsApp and deletes the local session. If WTerm cannot reach WhatsApp, remove
  the device under *Linked devices* on your phone as well.

## Architecture

```
src/wterm/
  cli.py            wterm / login / logout / status
  app.py            controller: bridge events -> ChatStore -> widgets; user actions -> bridge requests
  config.py         paths, INI config, logging
  format.py         timestamps, truncation, tick icons
  backend/
    models.py       Message, Chat, Contact, Ack, ConnectionState
    events.py       JSON-lines encode/decode
    bridge.py       async subprocess supervisor (timeouts, restart/back-off, redaction)
    store.py        ChatStore: de-duplication, previews, unread counts, search
  ui/
    styles.py       dark/green theme (colours from config)
    screens/        chat_screen, login_screen, settings_screen, dialogs
    widgets/        chat_list, message_list, message_composer, status_bar
whatsapp/
  bridge.js         whatsapp-web.js <-> JSON lines
tests/              unit, UI (headless Textual), integration (subprocess), e2e pty
```

The UI never touches the subprocess: it reads the `ChatStore` and asks `app.py` to act. The Node side never touches
the UI. All I/O is asyncio, so the Textual event loop is never blocked.

### Protocol (one JSON object per line, UTF-8)

```
→  {"id":7,"cmd":"send_message","args":{"chat_id":"…@c.us","text":"hi","reply_to":null}}
←  {"id":7,"ok":true,"result":{…message…}}          or  {"id":7,"ok":false,"error":"…"}
←  {"event":"state","state":"ready","me":{…}}
←  {"event":"qr","text":"<rendered QR>"}
←  {"event":"message","message":{…}}   {"event":"message_ack",…}   {"event":"fatal",…}
```

Commands: `hello, status, get_chats, get_contacts, get_messages, send_message, mark_read, resolve_number, logout, shutdown`.
stdout is reserved for the protocol; `console.log` inside the bridge is redirected to stderr.

### Failure handling

* Bridge crashes → detected, UI shows *Reconnecting*, restarted with exponential back-off (up to 5 times), then
  *Offline*; **Ctrl+R** starts it again.
* Missing browser / Node / dependencies → actionable message in the UI and no restart loop.
* Malformed lines → counted, logged (redacted), skipped.
* Python exits or crashes → the bridge notices stdin closing and shuts its browser down.
* Send failure → the message stays visible marked `!` and an error toast explains why. Sending while disconnected
  returns your text to the composer instead of losing it.

### Credit

The design borrows ideas from [normen/whatscli](https://github.com/normen/whatscli) (a Go terminal client built on
whatsmeow): the separation of session manager from UI, a message database that de-duplicates and updates chat
previews/unread counts, message-selection mode, backlog loading, INI configuration and terminal-bell notifications.
No code was copied.

## Tests

```bat
pip install -e ".[dev]"
pytest -m "not integration"      :: unit + headless UI tests
pytest -m integration            :: subprocess / stub / pty tests (need Node + bridge deps)
```

Integration tests use a fake bridge and a stubbed library. **They do not prove live WhatsApp works.**

## Live verification checklist (do this on Windows with your phone)

1. `wterm status --live` → reports login required (no session yet).
2. `wterm login` → QR appears in CMD *and* PowerShell; scan it; "Linked as …" appears.
3. `wterm` → your real chats appear with correct names, previews, times and unread counts.
4. Open a chat → recent history shows; Ctrl+B / Page Up at the top loads older messages.
5. Send a message → it appears on your phone; ticks progress ✓ → ✓✓ → blue.
6. Send yourself a message from the phone → it appears in WTerm without restarting; with another chat open you get a toast.
7. Quit (Ctrl+Q), start again → no QR needed (session persisted).
8. Unlink the device from the phone → WTerm shows the QR screen again.
9. Kill the node process in Task Manager → WTerm shows *Reconnecting*, then recovers (or *Offline* + Ctrl+R).

Please report anything that differs. Windows console behaviour is the largest untested area.

## Known limitations

* Text only: no sending of media/voice; incoming media is labelled, never fetched.
* Single-line composer (long messages scroll sideways; they wrap fine when displayed).
* "Older messages" re-fetches a larger window (whatsapp-web.js has no "before id" API) and merges.
* Group sender names depend on WhatsApp push names; unsaved numbers show as `+number`.
* Newer WhatsApp accounts may use `@lid` identifiers, which can show a long number instead of a name for some people.
* No message search inside a conversation, reactions, polls, calls or status/stories.

## License

MIT, see [LICENSE](LICENSE).
