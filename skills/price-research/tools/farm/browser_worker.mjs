// Browser worker for the price-research farm: drives the user's Chrome without a model in the loop.
//
// Started by browser.py as `node browser_worker.mjs <profile-dir> [--headless] [--minimized]` with NODE_PATH pointing at a
// directory that holds `playwright-core`. It reads one JSON command per line on stdin and answers one JSON line per
// command on stdout, with the same `id`. Commands run concurrently, each in its own tab:
//   {"id":1,"cmd":"search","query":"wpc 2kg","domain":"www.google.pl","hl":"pl","gl":"pl"}
//      -> {"id":1,"ok":true,"cards":[{"title","price","url","shop"}],"kb":123,"captcha":false}
//   {"id":2,"cmd":"page","url":"https://shop/p/1"}
//      -> {"id":2,"ok":true,"url","title","text","kb","captcha":false}   ("blocked":true: a ban page, nothing to solve)
//   {"id":3,"cmd":"show","url":"https://..."}   restores the window and brings a tab with the URL to the front
//                                                (CAPTCHA); with --minimized the window otherwise stays in the Dock
//   {"id":4,"cmd":"close"}                         closes the browser and exits
// Images, media, fonts and known ad and analytics hosts are blocked; `kb` counts what was actually downloaded.
// The profile directory keeps cookies, consents and solved CAPTCHAs between runs.
import { createInterface } from 'node:readline';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');

const [profile, ...flags] = process.argv.slice(2);
const headless = flags.includes('--headless');
const minimized = !headless && flags.includes('--minimized');
const BLOCK_TYPES = new Set(['image', 'media', 'font']);
const BLOCK_HOSTS = /(doubleclick\.net|googlesyndication\.com|google-analytics\.com|googletagmanager\.com|facebook\.net|hotjar\.com|criteo\.(com|net)|adnxs\.com|taboola\.com|outbrain\.com|tiktok\.com|clarity\.ms|bing\.com\/bat)/;
const TRACKING = /^(utm_|af_|att_|pk_|hsa_|mtm_|gclid|gad_|gbraid|wbraid|gclsrc|srsltid|xid|xidv|adgroupid|campaignid|clientid|sig$|inventoryunitid|ev_|kwd|businessslotid|_gl$|fbclid|msclkid)/i;
const GOOGLE = /(^|\.)(google\.[a-z.]+|doubleclick\.net|googleadservices\.com|gstatic\.com)$/;
const PRICE = /(\d{1,3}(?:[  .]\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)\s*(zł|PLN)/;
const TEXT_LIMIT = 60000;

const context = await chromium.launchPersistentContext(profile, {
  channel: 'chrome', headless, viewport: { width: 1280, height: 900 }, locale: 'pl-PL',
  args: ['--disable-blink-features=AutomationControlled'],
});
const send = (obj) => process.stdout.write(JSON.stringify(obj) + '\n');

// The same visible Chrome, kept minimized so it does not cover the user's screen; `show` brings it back for a CAPTCHA.
// A new tab restores a minimized window on macOS, so the tabs are opened once, before the window is minimized, and
// reused: a command takes a free tab and gives it back on about:blank. When every tab is busy, a command waits for one.
async function windowState(page, state) {
  try {
    const cdp = await context.newCDPSession(page);
    const { windowId } = await cdp.send('Browser.getWindowForTarget');
    await cdp.send('Browser.setWindowBounds', { windowId, bounds: { windowState: state } });
    await cdp.detach();
  } catch (e) { /* the window cannot be resized: leave it as it is */ }
}

const POOL = 6;
const free = [];
const waiting = [];      // commands waiting for a free tab
let opened = 0;          // pool tabs alive, busy or free
const shownTabs = new Map();   // CAPTCHA tabs on screen (`show`), watched by `check` and closed by `release`
let nextTab = 1;

async function openTab() {
  const page = await context.newPage();
  opened++;
  page.on('close', () => { opened--; const next = waiting.shift(); if (next) next(); });
  const tally = { bytes: 0 };
  await page.route('**/*', (route) => {
    const req = route.request();
    if (BLOCK_TYPES.has(req.resourceType()) || BLOCK_HOSTS.test(req.url())) return route.abort();
    return route.continue();
  });
  page.on('requestfinished', async (req) => {
    try { const s = await req.sizes(); tally.bytes += s.responseBodySize + s.responseHeadersSize; } catch (e) { /* gone */ }
  });
  return { page, tally };
}

async function newTab() {
  for (;;) {
    const tab = free.pop();
    if (tab && !tab.page.isClosed()) { tab.tally.bytes = 0; return tab; }
    if (tab) continue;
    if (opened < POOL) {     // a tab crashed or was closed: replace it, and hide the window it brought back
      const fresh = await openTab();
      if (minimized && !shownTabs.size) await windowState(fresh.page, 'minimized');
      return fresh;
    }
    await new Promise((resolve) => waiting.push(resolve));
  }
}

async function giveBack(tab) {
  if (tab.page.isClosed()) return;
  await tab.page.goto('about:blank', { timeout: 5000 }).catch(() => {});
  free.push(tab);
  const next = waiting.shift();
  if (next) next();
}

if (!headless) {
  const first = context.pages()[0];
  for (let i = 0; i < POOL; i++) free.push(await openTab());
  if (first) await first.close().catch(() => {});   // its route is not set: the pool replaces it
  if (minimized) await windowState(free[0].page, 'minimized');
}

// A CAPTCHA counts only when the user can see a test on screen. Many shops embed an invisible reCAPTCHA v3 (or an
// invisible v2 whose challenge frame stays hidden until a form is sent) for login and newsletter forms; those frames
// are on every page and are not a test, so they are ignored.
const visibleChallenge = (page) => page.evaluate(() => {
  const shown = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width >= 60 && r.height >= 60 && s.visibility !== 'hidden' && s.display !== 'none'
      && Number(s.opacity) > 0.1 && r.bottom > 0 && r.right > 0;
  };
  for (const f of document.querySelectorAll('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="captcha-delivery"], iframe[src*="challenges.cloudflare.com"], [id*="captcha" i] iframe')) {
    if (/[?&]size=invisible/.test(f.getAttribute('src') || '')) continue;
    if (shown(f)) return true;
  }
  for (const el of document.querySelectorAll('form#captcha-form, #px-captcha')) if (shown(el)) return true;
  return false;
}).catch(() => false);
// A ban is a block page with nothing to solve: DataDome's "Zostałeś zablokowany" (its frame carries t=bv, while a
// test it lets the user solve carries t=fe), Cloudflare's "Sorry, you have been blocked", Akamai's "Access Denied".
// Waiting for the user would not help, so the farm drops the shop for the run instead of showing it.
const BAN_TEXT = /(zostałeś zablokowany|zostałaś zablokowana|you have been blocked|sorry, you have been blocked|access to this page has been denied|^\s*access denied)/i;
const isBanned = async (page) => {
  const banFrame = await page.evaluate(() => [...document.querySelectorAll('iframe[src*="captcha-delivery"]')]
    .some((f) => /[?&]t=bv\b/.test(f.getAttribute('src') || ''))).catch(() => false);
  if (banFrame) return true;
  const frames = page.frames().filter((f) => /captcha-delivery/.test(f.url()));
  for (const f of frames) {
    if (/[?&]t=bv\b/.test(f.url())) return true;
    if (BAN_TEXT.test((await f.locator('body').innerText({ timeout: 1500 }).catch(() => '')).slice(0, 600))) return true;
  }
  return BAN_TEXT.test(await page.title() + '\n' + (await page.locator('body').innerText().catch(() => '')).slice(0, 600));
};
const isCaptcha = async (page) => /\/sorry\//.test(page.url())
  || await visibleChallenge(page)
  || /(potwierdź, że jesteś człowiekiem|nie jesteś robotem|verify you are human|are you a robot|press & hold)/i.test(await page.title() + ' ' + (await page.locator('body').innerText().catch(() => '')).slice(0, 2000));

const clean = (raw) => {
  try {
    const u = new URL(raw);
    for (const k of [...u.searchParams.keys()]) if (TRACKING.test(k)) u.searchParams.delete(k);
    u.hash = '';
    return u.toString();
  } catch (e) { return ''; }
};
const priceOf = (text) => { const m = text.match(PRICE); return m ? `${m[1].replace(/[  .]/g, '')} ${m[2]}` : ''; };

async function resolveGoogle(page, href) {
  if (!href) return '';
  try {
    const u = new URL(href);
    if (!GOOGLE.test(u.hostname)) return href;
    for (const name of ['url', 'adurl', 'q']) {
      const target = u.searchParams.get(name);
      if (target && /^https?:/.test(target) && !GOOGLE.test(new URL(target).hostname)) return target;
    }
    let current = href;
    for (let hop = 0; hop < 5; hop++) {
      const res = await page.request.get(current, { maxRedirects: 0, timeout: 8000 });
      const location = res.headers()['location'];
      if (!location) return '';
      current = new URL(location, current).toString();
      if (!GOOGLE.test(new URL(current).hostname)) return current;
    }
  } catch (e) { /* unresolved */ }
  return '';
}

async function declineCookies(page) {
  for (const name of ['Odrzuć wszystko', 'Reject all', 'Nie zgadzam się', 'Odrzuć']) {
    try { await page.getByRole('button', { name }).first().click({ timeout: 700 }); return; } catch (e) { /* none */ }
  }
}

async function search(cmd) {
  const tab = await newTab();
  const { page, tally } = tab;
  try {
    const url = `https://${cmd.domain || 'www.google.pl'}/search?q=${encodeURIComponent(cmd.query)}&hl=${cmd.hl || 'pl'}&gl=${cmd.gl || 'pl'}&udm=28`;
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(800);
    if (await isCaptcha(page)) return { captcha: true, url: page.url(), kb: tally.bytes / 1024 };
    await declineCookies(page);
    // Google's spelling fix ("Wyświetlane są wyniki dla …", "Czy chodziło Ci o …") sits above the results
    const top = (await page.locator('body').innerText().catch(() => '')).slice(0, 2500);
    const collect = () => page.evaluate(() => {
      const roots = new Set();
      for (const el of document.querySelectorAll('[data-is-shopping-property], .pla-unit, a[href*="/goto?url="], a[href*="/aclk"]')) {
        roots.add(el.closest('[data-is-shopping-property], .pla-unit, [data-docid], [data-cid]') || el);
      }
      const out = [];
      for (const root of roots) {
        const a = root.matches('a[href]') ? root
          : root.querySelector('a[href*="/goto?url="], a[href*="/aclk"], a[href^="http"]:not([href*="google."])');
        const text = (root.innerText || '').replace(/\s+/g, ' ').trim();
        // the star rating is only in the stars' accessible label ("Ocena: 4,6 na 5")
        const labels = [...root.querySelectorAll('[aria-label]')].map((e) => e.getAttribute('aria-label')).join(' | ');
        if (text && a) out.push({ text: text.slice(0, 400), href: a.href, labels: labels.slice(0, 300) });
      }
      return out;
    });
    let cards = await collect();
    for (let i = 0, stable = 0; i < (cmd.scrolls || 8) && stable < 2; i++) {
      await page.mouse.wheel(0, 4000);
      await page.waitForTimeout(600);
      const next = await collect();
      stable = next.length > cards.length ? 0 : stable + 1;
      if (next.length > cards.length) cards = next;
    }
    const seen = new Set(), out = [];
    for (let i = 0; i < cards.length; i += 8) {
      const chunk = cards.slice(i, i + 8);
      const urls = await Promise.all(chunk.map((c) => resolveGoogle(page, c.href)));
      chunk.forEach((c, j) => {
        const shopUrl = clean(urls[j]);
        if (!shopUrl || seen.has(shopUrl)) return;
        seen.add(shopUrl);
        out.push({ title: c.text.slice(0, 160), text: c.text, labels: c.labels || '', price: priceOf(c.text), url: shopUrl,
          shop: new URL(shopUrl).hostname.replace(/^www\./, '') });
      });
    }
    return { cards: out, seen_cards: cards.length, kb: tally.bytes / 1024, captcha: false, top };
  } finally { await giveBack(tab); }
}

// Google web results (not Shopping) for review research: title, address and the snippet under each result.
async function webSearch(cmd) {
  const tab = await newTab();
  const { page, tally } = tab;
  try {
    const url = `https://${cmd.domain || 'www.google.pl'}/search?q=${encodeURIComponent(cmd.query)}&hl=${cmd.hl || 'pl'}&gl=${cmd.gl || 'pl'}&num=10`;
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(700);
    if (await isCaptcha(page)) return { captcha: true, url: page.url(), kb: tally.bytes / 1024 };
    await declineCookies(page);
    // the cookie banner may send the tab through a consent page first: wait for the results themselves
    await page.waitForSelector('a[href] h3', { timeout: 8000 }).catch(() => {});
    const raw = await page.evaluate((limit) => {
      const out = [];
      for (const h3 of document.querySelectorAll('a[href] h3, a[href] [role="heading"]')) {
        const a = h3.closest('a');
        if (!a || !/^https?:/.test(a.href)) continue;
        const block = a.closest('[data-hveid], .g, .MjjYud') || a.parentElement;
        const snippet = block ? (block.innerText || '').replace(h3.innerText, '').replace(/\s+/g, ' ').trim() : '';
        out.push({ title: h3.innerText.trim(), href: a.href, snippet: snippet.slice(0, 320) });
        if (out.length >= limit) break;
      }
      return out;
    }, cmd.limit || 8);
    // result links are Google redirects (goto?url=…): resolve them to the pages they open
    const targets = await Promise.all(raw.map((r) => resolveGoogle(page, r.href)));
    // an unresolved redirect still opens the page from the user's browser, so keep it rather than drop the result
    const results = raw.map((r, i) => ({ title: r.title, url: targets[i] || r.href, snippet: r.snippet }));
    return { results, kb: tally.bytes / 1024, captcha: false };
  } finally { await giveBack(tab); }
}

async function readPage(cmd) {
  const tab = await newTab();
  const { page, tally } = tab;
  try {
    await page.goto(cmd.url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(cmd.settle || 1500);
    if (await isBanned(page)) return { blocked: true, captcha: false, url: page.url(), kb: tally.bytes / 1024 };
    if (await isCaptcha(page)) return { captcha: true, url: page.url(), kb: tally.bytes / 1024 };
    await declineCookies(page);
    const data = await page.evaluate((limit) => {
      const pick = (sel) => [...document.querySelectorAll(sel)].map((n) => n.textContent.trim()).filter(Boolean);
      const ld = [];
      for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
        try { ld.push(JSON.parse(s.textContent)); } catch (e) { /* broken JSON-LD */ }
      }
      const meta = {};
      for (const m of document.querySelectorAll('meta[property^="product:"], meta[property^="og:"], meta[itemprop]')) {
        meta[m.getAttribute('property') || m.getAttribute('itemprop')] = m.getAttribute('content');
      }
      return { title: document.title, h1: pick('h1').slice(0, 3), text: document.body.innerText.slice(0, limit), ld, meta };
    }, cmd.limit || TEXT_LIMIT);
    return { url: page.url(), ...data, kb: tally.bytes / 1024, captcha: false };
  } finally { if (!cmd.keep) await giveBack(tab); }
}

// The tab shown to the user stays open and is only looked at (`check`), never reloaded, so a test in progress is
// not wiped out; `release` closes it once the farm stops waiting.
async function show(cmd) {
  const page = await context.newPage();
  await page.goto(cmd.url, { waitUntil: 'domcontentloaded', timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(1500);
  await windowState(page, 'normal');
  await page.bringToFront();
  const tab = nextTab++;
  shownTabs.set(tab, page);
  if (await isBanned(page)) return { shown: true, tab, captcha: false, blocked: true, url: page.url() };
  return { shown: true, tab, captcha: await isCaptcha(page), url: page.url() };
}

async function check(cmd) {
  const page = shownTabs.get(cmd.tab);
  if (!page || page.isClosed()) { shownTabs.delete(cmd.tab); return { gone: true, captcha: false }; }
  if (await isBanned(page)) return { captcha: false, blocked: true, url: page.url() };
  return { captcha: await isCaptcha(page), url: page.url() };
}

async function release(cmd) {
  const page = shownTabs.get(cmd.tab);
  shownTabs.delete(cmd.tab);
  if (page) await page.close().catch(() => {});
  if (minimized && !shownTabs.size) {
    const any = free[0]?.page || context.pages()[0];
    if (any) await windowState(any, 'minimized');
  }
  return { released: true };
}

const handlers = { search, web: webSearch, page: readPage, show, check, release };
const rl = createInterface({ input: process.stdin });
rl.on('line', async (line) => {
  let cmd;
  try { cmd = JSON.parse(line); } catch (e) { return send({ ok: false, error: 'bad json' }); }
  if (cmd.cmd === 'close') { await context.close().catch(() => {}); send({ id: cmd.id, ok: true }); process.exit(0); }
  const handler = handlers[cmd.cmd];
  if (!handler) return send({ id: cmd.id, ok: false, error: `unknown command ${cmd.cmd}` });
  try { send({ id: cmd.id, ok: true, ...(await handler(cmd)) }); }
  catch (e) { send({ id: cmd.id, ok: false, error: String(e && e.message || e).slice(0, 300) }); }
});
rl.on('close', async () => { await context.close().catch(() => {}); process.exit(0); });
send({ ready: true });
