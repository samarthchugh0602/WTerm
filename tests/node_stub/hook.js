// Test-only: makes `require('whatsapp-web.js')` inside bridge.js resolve to a scripted stub.
// This exercises bridge.js's own code (protocol, serialisation, command handling). It does NOT
// talk to WhatsApp and says nothing about how the real library behaves.
const Module = require('module');
const path = require('path');
const origLoad = Module._load;
Module._load = function (request, parent, isMain) {
  if (request === 'whatsapp-web.js') return origLoad.call(this, path.join(__dirname, 'stub_wwebjs.js'), parent, isMain);
  return origLoad.call(this, request, parent, isMain);
};
