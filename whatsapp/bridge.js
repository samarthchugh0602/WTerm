'use strict';
/*
 * WTerm WhatsApp bridge (UNOFFICIAL).
 *
 * Speaks a JSON-lines protocol on stdin/stdout:
 *   Python -> Node : {"id": 1, "cmd": "get_chats", "args": {...}}
 *   Node -> Python : {"id": 1, "ok": true, "result": ...}  |  {"id": 1, "ok": false, "error": "..."}
 *                    {"event": "qr" | "state" | "message" | "message_ack" | "fatal" | ..., ...}
 *
 * stdout is reserved for the protocol. console.* is redirected to stderr, and the
 * raw QR payload / session data are never written anywhere.
 */

const fs = require('fs');
const path = require('path');
const readline = require('readline');

// Keep stdout clean: anything a library prints via console goes to stderr.
const writeOut = process.stdout.write.bind(process.stdout);
for (const m of ['log', 'info', 'debug', 'warn']) {
  console[m] = (...a) => process.stderr.write(a.join(' ') + '\n');
}

const qrcodeTerminal = require('qrcode-terminal');
const { Client, LocalAuth } = require('whatsapp-web.js');

const PROTOCOL = 1;
const SESSION_DIR = process.env.WTERM_SESSION_DIR || path.join(process.cwd(), '.wterm-session');
const BROWSER_PATH = process.env.WTERM_BROWSER_PATH || undefined;
// A system Chrome/Edge found by the Python side; only used if Puppeteer's bundled Chrome is missing.
const FALLBACK_BROWSER = process.env.WTERM_FALLBACK_BROWSER || undefined;
const CHAT_LIMIT = parseInt(process.env.WTERM_CHAT_LIMIT || '200', 10);
const SKIP_TYPES = new Set(['e2e_notification', 'notification_template', 'protocol', 'call_log', 'broadcast_notification']);

function send(obj) { writeOut(JSON.stringify(obj) + '\n'); }
function emit(event, data) { send(Object.assign({ event }, data || {})); }
function log(msg) { process.stderr.write('[bridge] ' + msg + '\n'); }

let state = 'starting';   // starting | qr | authenticated | ready | disconnected | logged_out
let me = null;
let shuttingDown = false;
let client = null;

function setState(s, extra) {
  state = s;
  emit('state', Object.assign({ state: s }, extra || {}));
}

// ---------- serialisation ----------

function serializeMessage(m, chatIdOverride) {
  const chatId = chatIdOverride || (m.fromMe ? m.to : m.from);
  const d = m._data || {};
  let reply = null;
  try {
    if (m.hasQuotedMsg && d.quotedMsg) {
      reply = {
        id: d.quotedStanzaID || null,
        body: typeof d.quotedMsg.body === 'string' ? d.quotedMsg.body : '',
        type: d.quotedMsg.type || 'chat',
        sender_id: d.quotedParticipant ? (d.quotedParticipant._serialized || String(d.quotedParticipant)) : null,
      };
    }
  } catch (e) { reply = null; }
  return {
    id: m.id._serialized,
    chat_id: chatId,
    from_me: !!m.fromMe,
    sender_id: m.fromMe ? 'me' : (m.author || m.from),
    sender_name: d.notifyName || null,
    body: typeof m.body === 'string' ? m.body : '',
    timestamp: m.timestamp || 0,
    ack: typeof m.ack === 'number' ? m.ack : 0,
    type: m.type || 'chat',
    has_media: !!m.hasMedia,
    forwarded: !!m.isForwarded,
    reply_to: reply,
  };
}

function serializeChat(c) {
  const lm = c.lastMessage || null;
  return {
    id: c.id._serialized,
    name: c.name || (c.id && c.id.user) || '',
    is_group: !!c.isGroup,
    unread: c.unreadCount || 0,
    timestamp: c.timestamp || (lm && lm.timestamp) || 0,
    archived: !!c.archived,
    pinned: !!c.pinned,
    last_message: lm ? {
      body: typeof lm.body === 'string' ? lm.body : '',
      type: lm.type || 'chat',
      from_me: !!lm.fromMe,
      timestamp: lm.timestamp || 0,
      ack: typeof lm.ack === 'number' ? lm.ack : 0,
    } : null,
  };
}

// ---------- commands ----------

function requireReady() {
  if (state !== 'ready') throw new Error('WhatsApp is not connected yet (state: ' + state + ')');
}

const commands = {
  async hello() { return { protocol: PROTOCOL, state, me }; },

  async status() { return { state, me }; },

  async get_chats() {
    requireReady();
    const chats = await client.getChats();
    return chats
      .filter((c) => c.id && c.id._serialized !== 'status@broadcast')
      .map(serializeChat)
      .sort((a, b) => b.timestamp - a.timestamp)
      .slice(0, CHAT_LIMIT);
  },

  async get_contacts() {
    requireReady();
    const contacts = await client.getContacts();
    return contacts
      .filter((c) => c.isMyContact && !c.isMe && !c.isGroup && c.id && c.id.server === 'c.us')
      .slice(0, 5000)
      .map((c) => ({
        id: c.id._serialized,
        name: c.name || c.pushname || c.number || '',
        number: c.number || (c.id && c.id.user) || '',
      }));
  },

  async get_messages(args) {
    requireReady();
    const limit = Math.max(1, Math.min(parseInt(args.limit || 50, 10), 1000));
    const chat = await client.getChatById(args.chat_id);
    const msgs = await chat.fetchMessages({ limit });
    return msgs.filter((m) => !SKIP_TYPES.has(m.type)).map((m) => serializeMessage(m, args.chat_id));
  },

  async send_message(args) {
    requireReady();
    if (!args.chat_id || typeof args.text !== 'string' || !args.text.trim()) {
      throw new Error('chat_id and non-empty text are required');
    }
    // sendSeen:false avoids a known whatsapp-web.js failure path; we mark read explicitly.
    const opts = { sendSeen: false };
    if (args.reply_to) opts.quotedMessageId = args.reply_to;
    const m = await client.sendMessage(args.chat_id, args.text, opts);
    return serializeMessage(m, args.chat_id);
  },

  async mark_read(args) {
    requireReady();
    const chat = await client.getChatById(args.chat_id);
    await chat.sendSeen();
    return true;
  },

  async resolve_number(args) {
    requireReady();
    const digits = String(args.number || '').replace(/\D/g, '');
    if (digits.length < 6) throw new Error('That does not look like a phone number');
    const id = await client.getNumberId(digits);
    return id ? { id: id._serialized, number: digits } : null;
  },

  async logout() {
    if (!client) throw new Error('Client not started');
    await client.logout();
    setState('logged_out');
    return true;
  },

  async shutdown() {
    setImmediate(() => gracefulExit(0));
    return true;
  },
};

async function handleLine(line) {
  line = line.trim();
  if (!line) return;
  let req;
  try {
    req = JSON.parse(line);
  } catch (e) {
    emit('protocol_error', { error: 'invalid JSON from controller' });
    return;
  }
  const id = req && req.id;
  const fn = req && commands[req.cmd];
  if (!fn) {
    send({ id: id === undefined ? null : id, ok: false, error: 'unknown command: ' + (req && req.cmd) });
    return;
  }
  try {
    const result = await fn(req.args || {});
    send({ id, ok: true, result });
  } catch (e) {
    send({ id, ok: false, error: (e && e.message) ? e.message : String(e) });
  }
}

// ---------- WhatsApp client ----------

// Decide which browser to launch. Never guesses silently: the choice is reported as a 'browser' event.
function resolveBrowser() {
  if (BROWSER_PATH) return { source: 'configured', path: BROWSER_PATH };
  let bundled = null;
  try { bundled = require('puppeteer').executablePath(); } catch (e) { bundled = null; }
  if (bundled && fs.existsSync(bundled)) return { source: 'bundled', path: null };
  if (FALLBACK_BROWSER && fs.existsSync(FALLBACK_BROWSER)) return { source: 'system', path: FALLBACK_BROWSER };
  return { source: 'none', path: null };
}

function buildClient() {
  const puppeteer = {
    headless: true,
    args: ['--disable-gpu', '--no-first-run', '--disable-dev-shm-usage'],
  };
  const browser = resolveBrowser();
  if (browser.path) puppeteer.executablePath = browser.path;
  emit('browser', { source: browser.source, path: browser.path });
  return new Client({
    authStrategy: new LocalAuth({ clientId: 'wterm', dataPath: SESSION_DIR }),
    puppeteer,
  });
}

function wire(c) {
  c.on('qr', (qr) => {
    // Render here (the raw payload is a pairing secret; it is never forwarded or logged).
    qrcodeTerminal.generate(qr, { small: true }, (text) => {
      setState('qr');
      emit('qr', { text });
    });
  });
  c.on('loading_screen', (percent, msg) => emit('state', { state: 'loading', percent, detail: String(msg || '') }));
  c.on('authenticated', () => setState('authenticated'));
  c.on('auth_failure', (msg) => setState('auth_failure', { detail: String(msg || '') }));
  c.on('ready', () => {
    try {
      me = { name: c.info.pushname || '', number: c.info.wid ? c.info.wid.user : '' };
    } catch (e) { me = null; }
    setState('ready', { me });
  });
  c.on('disconnected', async (reason) => {
    if (shuttingDown) return;
    const r = String(reason || '');
    if (r === 'LOGOUT' || r === 'NAVIGATION') {
      setState('logged_out', { detail: r });
      await restartClient();
    } else {
      setState('disconnected', { detail: r });
    }
  });
  // message_create fires for incoming AND outgoing (including sends from the phone).
  c.on('message_create', (m) => {
    try {
      if (m.id && m.id.remote === 'status@broadcast') return;
      if (m.from === 'status@broadcast' || SKIP_TYPES.has(m.type)) return;
      emit('message', { message: serializeMessage(m) });
    } catch (e) { log('message event error: ' + e.message); }
  });
  c.on('message_ack', (m, ack) => {
    try { emit('message_ack', { id: m.id._serialized, chat_id: m.fromMe ? m.to : m.from, ack }); } catch (e) { /* ignore */ }
  });
}

async function startClient() {
  client = buildClient();
  wire(client);
  setState('starting');
  await client.initialize();
}

async function restartClient() {
  try { if (client) await client.destroy(); } catch (e) { /* ignore */ }
  await new Promise((r) => setTimeout(r, 1500));
  if (shuttingDown) return;
  try { await startClient(); } catch (e) { emit('fatal', { error: String(e && e.message || e), code: 'restart_failed' }); }
}

function flushStdout() {
  return new Promise((resolve) => {
    const t = setTimeout(resolve, 1000);          // never hang if the reader is gone
    try { writeOut('', () => { clearTimeout(t); resolve(); }); } catch (e) { clearTimeout(t); resolve(); }
  });
}

async function gracefulExit(code) {
  if (shuttingDown) return;
  shuttingDown = true;
  const killer = setTimeout(() => process.exit(code), 8000);
  try { if (client) await client.destroy(); } catch (e) { /* ignore */ }
  await flushStdout();
  clearTimeout(killer);
  process.exit(code);
}

// ---------- main ----------

process.on('uncaughtException', (e) => {
  emit('fatal', { error: String(e && e.message || e), code: 'uncaught' });
  gracefulExit(1);
});
process.on('unhandledRejection', (e) => {
  log('unhandled rejection: ' + String(e && e.message || e));
});
process.on('SIGINT', () => gracefulExit(0));
process.on('SIGTERM', () => gracefulExit(0));

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on('line', (l) => { handleLine(l); });
rl.on('close', () => gracefulExit(0)); // controller went away: do not leave a browser running

emit('hello', { protocol: PROTOCOL, node: process.version });

startClient().catch((e) => {
  const msg = String(e && e.message || e);
  const noBrowser = /Could not find|Failed to launch|executablePath|chrome|chromium/i.test(msg);
  emit('fatal', { error: msg, code: noBrowser ? 'browser_launch_failed' : 'init_failed' });
  gracefulExit(3);
});
