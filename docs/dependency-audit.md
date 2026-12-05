# npm dependency audit (whatsapp/ bridge)

Audited December 2026 with npm 10.9. Re-run any time: `cd whatsapp && npm audit` (add `--include=optional`
to see what `.npmrc` hides).

## What `npm install` originally reported

16 findings (5 moderate, 11 high). That number is misleading: npm counts every package that *depends on* a
vulnerable package. Only six advisories in four root packages are behind all 16.

| Root package | Advisory | Pulled in by | Reachable by WTerm? |
|---|---|---|---|
| `glob`, `minimatch` (+ `archiver`, `archiver-utils`, `zip-stream` carrying them) | glob AbortSignal bypass; minimatch DoS / `escape()` | `whatsapp-web.js` **optionalDependencies** (`archiver`, `fs-extra`, `unzipper`) | **No.** Only `RemoteAuth` uses them. WTerm uses `LocalAuth` (checked: `LocalAuth.js` requires only Node's `fs`; the bridge never references `RemoteAuth`; a test enforces this). **Removed** from the install with `omit=optional`. |
| `basic-ftp` (3 advisories) | quadratic-time listing parser, `__proto__` crash, CR/LF crash | `@puppeteer/browsers` → `proxy-agent` → `pac-proxy-agent` → `get-uri` | **No at runtime.** Only used to fetch a proxy auto-config file over `ftp:`. The bridge never runs the browser downloader; `wterm setup` / `npm run install-browser` only use https. |
| `extract-zip` (2 advisories) | symlink path traversal / arbitrary file write from a hostile zip | `@puppeteer/browsers` (unpacking the Chrome download) | **Install-time only**, and only if the Chrome-for-Testing archive were malicious. No upstream fix exists (every published version is affected). |
| `zod` | memory exhaustion validating oversized collections | `chromium-bidi` (WebDriver BiDi protocol) | **Not exercised.** Puppeteer uses the DevTools protocol by default; BiDi is only used when requested, and `bridge.js` does not request it. (Static reasoning, not a runtime proof.) |

## What the repository does now

* `whatsapp/.npmrc` sets `omit=optional` → **16 → 11 findings** (all 5 moderate gone, 195 → 111 packages). The 11 that
  remain are the Puppeteer chain above (`basic-ftp`, `extract-zip`, `zod` and the packages that depend on them).
* Versions stay **pinned** (`whatsapp-web.js` 1.34.8, which pins `puppeteer` 24.38.0), because this is an unofficial,
  reverse-engineered API and an untested upgrade can silently break messaging.
* `package-lock.json` is committed and `npm ci` is what the docs/`wterm setup` use, so everyone gets the same tree.

## Why `npm audit fix --force` is not used

npm's suggested "fix" is `whatsapp-web.js@1.34.2`: a **downgrade** by six releases of a library that must track
WhatsApp Web changes. That trades theoretical install-time advisories for a real chance that login/messaging
stops working. Not done.

## Option: clean audit via a Puppeteer override (opt-in, NOT verified live)

`puppeteer@26.0.0` has a clean dependency tree (`@puppeteer/browsers` 3.x no longer uses `extract-zip` or
`proxy-agent`; `chromium-bidi` uses zod 4). Tested in a throwaway copy:

| | default | with override |
|---|---|---|
| packages | 111 | 38 |
| `npm audit` | 11 high | **0** |
| installs / `require('whatsapp-web.js')` loads / `puppeteer` CLI present | yes | yes |
| works against real WhatsApp Web | upstream-tested pair (24.38.0) | **unknown** (two major Puppeteer versions, newer Chrome) |

To try it, in `whatsapp/package.json` add

```json
"overrides": { "puppeteer": "26.0.0" }
```

then `npm install` and `npm run install-browser`, and work through the live-verification checklist in the README.
To go back: remove the override, delete `node_modules`, `npm ci`. Do not make this the default until it has been
verified with a real account.

## Python dependencies

Runtime: `textual` only. Dev: `pytest`, `pytest-asyncio`, `pytest-timeout`. Check with `pip-audit` if desired.
