const EventEmitter = require('events');

function mkMsg(o) {
  return Object.assign({
    id: { _serialized: o.sid, remote: o.remote || o.from || o.to },
    from: 'a@c.us', to: 'me@c.us', fromMe: false, author: undefined, body: '', timestamp: 1700000000,
    ack: 0, type: 'chat', hasMedia: false, isForwarded: false, hasQuotedMsg: false, _data: {},
  }, o);
}

class Client extends EventEmitter {
  constructor(opts) {
    super(); this.opts = opts; global.__stubClient = this;
    const ep = (opts && opts.puppeteer && opts.puppeteer.executablePath) || '';
    process.stderr.write('[stub] executable=' + require('path').basename(ep) + '\n');   // basename: long paths are redacted in logs
  }
  async initialize() {
    const mode = process.env.STUB_MODE || 'normal';
    if (mode === 'nobrowser') throw new Error('Could not find Chrome (ver. 1)');
    setTimeout(() => { this.emit('loading_screen', 50, 'WhatsApp'); this.emit('qr', '2@stub-pairing-payload-not-real'); }, 20);
    if (mode === 'qr_only') return;
    setTimeout(() => {
      this.info = { pushname: 'Tester', wid: { user: '10000000000' } };
      this.emit('authenticated');
      this.emit('ready');
      setTimeout(() => {
        this.emit('message_create', mkMsg({ sid: 'in1', from: 'a@c.us', body: 'incoming!', _data: { notifyName: 'Alice' } }));
        this.emit('message_create', mkMsg({ sid: 'st1', from: 'status@broadcast', remote: 'status@broadcast', body: 'status update' }));
        this.emit('message_create', mkMsg({ sid: 'sys1', from: 'a@c.us', type: 'e2e_notification' }));
        this.emit('message_create', mkMsg({ sid: 'grp1', from: 'g@g.us', author: '9198@c.us', body: 'in group', _data: { notifyName: 'Dana' } }));
        this.emit('message_ack', mkMsg({ sid: 'in1', from: 'a@c.us', fromMe: true, to: 'a@c.us' }), 3);
      }, 80);
    }, 120);
  }
  async getChats() {
    return [
      { id: { _serialized: 'status@broadcast', user: 'status' }, name: 'Status', timestamp: 999 },
      { id: { _serialized: 'old@c.us', user: 'old' }, name: 'Old', timestamp: 10, unreadCount: 0 },
      { id: { _serialized: 'a@c.us', user: 'a' }, name: 'Alice', isGroup: false, unreadCount: 2, timestamp: 100, pinned: true,
        lastMessage: { body: 'hey', type: 'chat', fromMe: false, timestamp: 100, ack: 0 } },
      { id: { _serialized: 'g@g.us', user: 'g' }, name: 'Team', isGroup: true, unreadCount: 0, timestamp: 50, lastMessage: null },
    ];
  }
  async getContacts() {
    return [
      { id: { _serialized: 'a@c.us', server: 'c.us' }, name: 'Alice', number: '1', isMyContact: true, isMe: false, isGroup: false },
      { id: { _serialized: 'x@c.us', server: 'c.us' }, pushname: 'Stranger', number: '2', isMyContact: false, isMe: false, isGroup: false },
      { id: { _serialized: 'me@c.us', server: 'c.us' }, name: 'Me', number: '3', isMyContact: true, isMe: true, isGroup: false },
      { id: { _serialized: 'g@g.us', server: 'g.us' }, name: 'Team', isMyContact: true, isMe: false, isGroup: true },
    ];
  }
  async getChatById(id) {
    if (id === 'missing@c.us') throw new Error('Chat not found');
    return {
      sendSeen: async () => true,
      fetchMessages: async ({ limit }) => [
        mkMsg({ sid: 'h1', from: id, body: 'old one', timestamp: 1 }),
        mkMsg({ sid: 'h2', from: id, type: 'e2e_notification' }),
        mkMsg({ sid: 'h3', to: id, from: 'me@c.us', fromMe: true, body: 'reply', ack: 3, hasQuotedMsg: true,
          _data: { quotedMsg: { body: 'old one', type: 'chat' }, quotedStanzaID: 'h1', quotedParticipant: { _serialized: id } } }),
        mkMsg({ sid: 'h4', from: id, type: 'image', hasMedia: true, body: 'caption' }),
      ].slice(-limit),
    };
  }
  async sendMessage(id, text, opts) {
    if (!opts || opts.sendSeen !== false) throw new Error('stub: expected sendSeen:false');
    const q = opts.quotedMessageId;
    return mkMsg({ sid: 'true_sent_1', to: id, from: 'me@c.us', fromMe: true, body: text, ack: 1, hasQuotedMsg: !!q,
      _data: q ? { quotedMsg: { body: 'quoted' }, quotedStanzaID: q } : {} });
  }
  async getNumberId(n) { return n.startsWith('91') ? { _serialized: n + '@c.us' } : null; }
  async logout() { global.__loggedOut = true; }
  async destroy() {}
}
class LocalAuth { constructor(o) { this.o = o; } }
module.exports = { Client, LocalAuth };
