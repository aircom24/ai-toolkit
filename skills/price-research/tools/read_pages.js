// Browser page reader for the price-research skill (stage C3 and D1).
//
// Run it with the Playwright MCP tool `browser_run_code_unsafe` (`filename` = this file, copied into the
// Playwright output folder at A1) after navigating to
//   about:blank#list=<absolute path of the list file>&tabs=3&mode=offers
// The list file is what `price_ledger.py queue --out <file> [--limit N]` writes: a JSON array of
// [id, url] pairs, interleaved by domain and cheapest card first. `mode=terms` takes the list from
// `queue --terms --out <file>` (homepage URLs) and reads each shop's delivery page instead.
//
// The reader opens up to `tabs` pages at once (default 3, at most 6), never two pages of one domain at the
// same time, declines cookie banners, and returns for every page the raw visible text a model needs:
// the heading, short windows of text around each price, stock and delivery words, the seller line and the
// product photo URL. It does not parse, compare or choose prices: the model reads the windows, quotes the
// price and writes the verification shard. A verification page (CAPTCHA, bot wall) is reported as
// `blocked`, never solved; the main agent follows CAPTCHA in SKILL.md.
async (page) => {
  const hash = new URL(page.url()).hash.slice(1);
  const params = new URLSearchParams(hash);
  const listPath = params.get('list');
  if (!listPath) return JSON.stringify({ error: 'navigate to about:blank#list=<list file>&tabs=3 first' });
  const tabs = Math.max(1, Math.min(6, Number(params.get('tabs') || 3)));
  const mode = params.get('mode') === 'terms' ? 'terms' : 'offers';
  await page.goto('file://' + listPath);
  let list;
  try { list = JSON.parse(await page.locator('body').innerText()); }
  catch (e) { return JSON.stringify({ error: 'list file is not a JSON array of [id, url]: ' + listPath }); }

  const COOKIE = ['Odrzuć wszystkie', 'Odrzuć', 'Tylko niezbędne', 'Nie zgadzam się', 'Reject all',
    'Akceptuj wszystkie', 'Zaakceptuj wszystkie', 'Akceptuję', 'Zgadzam się', 'Accept all', 'OK'];
  const BLOCK_URL = /\/sorry\/|captcha|challenge|validate\.perfdrive|geo\.captcha-delivery/i;
  const BLOCK_TEXT = /nietypowy ruch|unusual traffic|potwierdź, że jesteś człowiekiem|verify you are human|jesteś robotem|are you a robot|Cierpliwości\.\.\./i;
  const MONEY = /(zł|PLN|€|EUR)/g;
  const STOCK = /(niedostępn\w*|brak w magazynie|brak na stanie|wyprzedan\w*|sold out|powiadom o dostępności|dostępn\w*[^.]{0,40}|w magazynie|do koszyka|kup teraz)/gi;
  const SELLER = /(Sprzedawca|Sprzedaje|Sprzedawane przez|Sprzedający|Sold by|Dostarcza i sprzedaje)[:\s]{0,3}.{0,80}/i;
  const DELIVERY = /[^.]{0,80}(darmowa dostawa|darmowa wysyłka|wysyłka za|dostawa od|koszt dostawy|cena przesyłki|wysyłka od)[^.]{0,100}/gi;
  const TERMS_WORDS = /(Paczkomat|InPost|Pocztex|Orlen Paczka|DPD|DHL|GLS|Kurier|kurier|odbiór)/;
  const clip = (t, n) => t.length > n ? t.slice(0, n) + '…' : t;

  const settle = async (p) => {
    await p.waitForTimeout(2500);
    for (const name of COOKIE) {
      try { await p.getByRole('button', { name, exact: true }).first().click({ timeout: 300 }); break; } catch (e) { /* none */ }
    }
  };
  // Many shops embed an invisible reCAPTCHA (newsletter, login); a challenge iframe only means a wall when the
  // page shows almost nothing else.
  const isBlocked = async (p, text) => BLOCK_URL.test(p.url()) || BLOCK_TEXT.test(text.slice(0, 3000))
    || (text.length < 1500
      && (await p.locator('iframe[src*="captcha"], iframe[src*="challenges.cloudflare.com"], #challenge-form').count()) > 0);

  const readOffer = async (p, id, url) => {
    const response = await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await settle(p);
    const text = (await p.locator('body').innerText()).replace(/\s+/g, ' ');
    if (await isBlocked(p, text)) return { id, status: response && response.status(), blocked: 'captcha or bot wall', url: p.url() };
    const h1 = (await p.locator('h1').first().innerText({ timeout: 1500 }).catch(() => '')).replace(/\s+/g, ' ').trim();
    const img = await p.locator('meta[property="og:image"]').first().getAttribute('content', { timeout: 800 }).catch(() => '');
    const start = h1 ? Math.max(0, text.indexOf(h1.slice(0, 25))) : 0;
    const windows = [];
    MONEY.lastIndex = start;
    let m;
    while ((m = MONEY.exec(text)) && windows.length < 5) {
      windows.push(text.slice(Math.max(0, m.index - 90), m.index + 35));
      MONEY.lastIndex = m.index + 60;
    }
    const stock = [...new Set((text.match(STOCK) || []).map((s) => clip(s, 60)))].slice(0, 5);
    const delivery = [...new Set((text.match(DELIVERY) || []).map((s) => clip(s.trim(), 180)))].slice(0, 3);
    const seller = clip((text.match(SELLER) || [''])[0], 110);
    // The page's own structured data (schema.org Product offers, itemprop price), copied as raw text: on
    // marketplaces the visible text near the heading is often a sponsored box, while this names the offer itself.
    const data = await p.evaluate(() => {
      const out = [];
      const walk = (node) => {
        if (!node || typeof node !== 'object') return;
        if (Array.isArray(node)) { node.forEach(walk); return; }
        const type = [].concat(node['@type'] || []).join(',');
        if (/Product|Offer/.test(type)) {
          const offers = [].concat(node.offers || []).flatMap((o) => [].concat(o.offers || o));
          out.push(JSON.stringify({ type, name: node.name, offers: offers.slice(0, 3).map((o) => ({
            price: o.price ?? o.lowPrice, currency: o.priceCurrency, availability: o.availability,
            seller: o.seller && (o.seller.name || o.seller) })), price: node.price, availability: node.availability }));
        }
        if (node['@graph']) walk(node['@graph']);
      };
      document.querySelectorAll('script[type="application/ld+json"]').forEach((s) => {
        try { walk(JSON.parse(s.textContent)); } catch (e) { /* not JSON */ }
      });
      const meta = [...document.querySelectorAll('[itemprop="price"], meta[property="product:price:amount"]')]
        .slice(0, 2).map((m) => `itemprop price: ${m.getAttribute('content') || m.textContent.trim()}`);
      return out.slice(0, 2).concat(meta);
    }).catch(() => []);
    // Marketplaces put the offer's own facts in labelled blocks far from the heading (Allegro: "Warunki oferty",
    // "Wielopak 1 x … 2 x …", "Sprzedaż i wysyłka <seller>"); copy short windows after those labels.
    const marks = [];
    for (const label of ['Warunki oferty', 'Wielopak', 'Sprzedaż i wysyłka', 'od innych sprzedających']) {
      const at = text.indexOf(label);
      if (at >= 0) marks.push(clip(text.slice(at, at + 160), 160));
    }
    return { id, status: response && response.status(), url: p.url(), h1: clip(h1, 140), seller, prices: windows,
      data: data.map((d) => clip(d, 400)), marks, stock, delivery, image: clip(img || '', 220) };
  };

  const readTerms = async (p, id, url) => {
    const response = await p.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await settle(p);
    let text = (await p.locator('body').innerText()).replace(/\s+/g, ' ');
    if (await isBlocked(p, text)) return { id, blocked: 'captcha or bot wall', url: p.url() };
    const links = await p.locator('a').evaluateAll((as) => as
      .filter((a) => /dostaw|wysył|koszt|shipping|delivery/i.test(a.innerText + ' ' + a.href))
      .map((a) => a.href).filter((h) => h.startsWith('http')));
    const target = links.find((h) => /koszt|cennik|czas|dostawa|wysylk|shipping/i.test(h)) || links[0];
    if (target) {
      await p.goto(target, { waitUntil: 'domcontentloaded', timeout: 30000 }).catch(() => {});
      await settle(p);
      text = (await p.locator('body').innerText()).replace(/\s+/g, ' ');
    }
    const at = text.search(TERMS_WORDS);
    return { id, status: response && response.status(), url: p.url(), terms: at < 0 ? clip(text, 600) : text.slice(Math.max(0, at - 250), at + 1400),
      banner: [...new Set((text.match(DELIVERY) || []).map((s) => clip(s.trim(), 180)))].slice(0, 3) };
  };

  const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u; } };
  const busy = new Set();
  const todo = list.slice();
  const out = [];
  const worker = async (p) => {
    while (todo.length) {
      const index = todo.findIndex(([, u]) => !busy.has(host(u)));
      if (index < 0) { await p.waitForTimeout(300); continue; }
      const [id, url] = todo.splice(index, 1)[0];
      busy.add(host(url));
      try { out.push(await (mode === 'terms' ? readTerms : readOffer)(p, id, url)); }
      catch (e) { out.push({ id, error: String(e.message || e).slice(0, 120) }); }
      finally { busy.delete(host(url)); }
    }
  };
  const pages = [page];
  for (let i = 1; i < Math.min(tabs, list.length); i++) pages.push(await page.context().newPage());
  await Promise.all(pages.map(worker));
  for (const extra of pages.slice(1)) await extra.close();
  const order = new Map(list.map(([id], i) => [id, i]));
  out.sort((a, b) => order.get(a.id) - order.get(b.id));
  return JSON.stringify({ mode, read: out.length, blocked: out.filter((r) => r.blocked).map((r) => r.id), pages: out });
}
