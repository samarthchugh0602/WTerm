'use strict';
// Prints ONE JSON line saying where Puppeteer expects its bundled Chrome and whether it is there.
// Used by `wterm status` / `wterm setup`; also runnable by hand:  npm run check-browser
const fs = require('fs');
const out = { puppeteer: null, executablePath: null, exists: false, error: null };
try {
  const puppeteer = require('puppeteer');
  out.executablePath = puppeteer.executablePath();
  out.exists = !!out.executablePath && fs.existsSync(out.executablePath);
  try { out.puppeteer = require('puppeteer/package.json').version; } catch (e) { /* version is informational */ }
} catch (e) {
  out.error = String((e && e.message) || e);
}
process.stdout.write(JSON.stringify(out) + '\n');
