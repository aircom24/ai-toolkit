// Google results extractor for the price-research skill (stage B2).
//
// Run it with the Playwright MCP tool `browser_run_code_unsafe`, passing the absolute path of this file as
// `filename`. Two ways to start it:
//   Batch (normal): navigate to the URL that `price_ledger.py query batch` prints (`about:blank#pr=…`, which
//     lists up to 6 queries and the Google domain). The script runs every query itself, one after another.
//   Single page: navigate to a results page (`search?q=…&udm=28` for Shopping, without `udm` for web results).
// For each results page it declines the cookie banner, scrolls until no new cards load, reads every offer card and
// product ad, resolves the Google redirects to shop URLs (eight at a time, one GET each without following
// redirects; a click on the card for a few slow interstitials), strips tracking parameters and dedupes the URLs.
// Organic web results hide their target, so their domains become `source` lines. Priced cards still without a shop
// address become `lead` lines; the ledger closes the ones that duplicate an offer it already has.
//
// Every query's lines go to the page console as `PRICE_SHARD <batch> {json}`, starting with a `query` line that
// closes the query in the ledger; Playwright MCP saves them to its console-*.log files. The script returns a short
// summary with the batch id and the import command:
//   python3 <skill-dir>/tools/price_ledger.py import-console "$LEDGER" --batch <batch> --expect <lines>
// Card prices are hints (`search_price`) for the audit's comparison; a model reads the real price on the product
// page. The script reads only what an anonymous visitor sees and never goes past the results page.
async (page) => {
  const TRACKING = /^(utm_|gclid|gad_|gbraid|wbraid|gclsrc|srsltid|xid|xidv|adgroupid|campaignid|clientid|sig$|inventoryunitid|ev_|kwd|businessslotid|_gl$|fbclid|msclkid)/i;
  const GOOGLE = /(^|\.)(google\.[a-z.]+|doubleclick\.net|googleadservices\.com|gstatic\.com)$/;
  const PRICE = /(\d{1,3}(?:[  .]\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)\s*(zł|PLN|€|EUR)/;
  const CLICK_LIMIT = 6;
  const PARALLEL = 8;
  const batch = 'gs' + Date.now().toString(36);

  const clean = (raw) => {
    try {
      const u = new URL(raw);
      for (const key of [...u.searchParams.keys()]) if (TRACKING.test(key)) u.searchParams.delete(key);
      u.hash = '';
      return u.toString();
    } catch (e) { return ''; }
  };
  const price = (text) => {
    const m = text.match(PRICE);
    return m ? `${m[1].replace(/[  .]/g, '')} ${m[2]}` : '';
  };
  const key = (text) => text.replace(/\s+/g, '').slice(0, 60);
  const host = (u) => new URL(u).hostname.replace(/^www\./, '');
  const captcha = async () => /\/sorry\//.test(new URL(page.url()).pathname)
    || (await page.locator('form#captcha-form, iframe[src*="recaptcha"]').count()) > 0;

  const resolve = async (href) => {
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
        const response = await page.request.get(current, { maxRedirects: 0, timeout: 8000 });
        const location = response.headers()['location'];
        if (!location) return '';
        current = new URL(location, current).toString();
        if (!GOOGLE.test(new URL(current).hostname)) return current;
      }
    } catch (e) { /* unresolved */ }
    return '';
  };
  // A slow Google interstitial: open the card the way a user does and read the shop address from the new tab.
  const viaClick = async (mark) => {
    const locator = page.locator(`[data-pr-card="${mark}"]`);
    try {
      await locator.scrollIntoViewIfNeeded({ timeout: 2000 });
      const [popup] = await Promise.all([page.context().waitForEvent('page', { timeout: 4000 }), locator.click({ timeout: 2000 })]);
      await popup.waitForURL((u) => u.startsWith('http') && !GOOGLE.test(new URL(u).hostname), { timeout: 8000 }).catch(() => {});
      const target = popup.url();
      await popup.close();
      return target.startsWith('http') && !GOOGLE.test(new URL(target).hostname) ? target : '';
    } catch (e) { return ''; }
  };

  const collect = (withOrganic) => page.evaluate((organicToo) => {
    const roots = new Set();
    for (const el of document.querySelectorAll('[data-is-shopping-property], .pla-unit, a[href*="/goto?url="], a[href*="/aclk"]')) {
      roots.add(el.closest('[data-is-shopping-property], .pla-unit, [data-docid], [data-cid]') || el);
    }
    const out = [];
    let mark = document.querySelectorAll('[data-pr-card]').length;
    for (const root of roots) {
      const a = root.matches('a[href]') ? root
        : root.querySelector('a[href*="/goto?url="], a[href*="/aclk"], a[href^="http"]:not([href*="google."])');
      const text = (root.innerText || '').replace(/\s+/g, ' ').trim();
      if (!root.hasAttribute('data-pr-card')) root.setAttribute('data-pr-card', String(mark++));
      if (text) out.push({ text: text.slice(0, 300), href: a ? a.href : '', ad: true, mark: root.getAttribute('data-pr-card') });
    }
    if (organicToo) {
      for (const h3 of document.querySelectorAll('#search a[href] h3')) {
        const a = h3.closest('a');
        const block = a.closest('[data-hveid]') || a.parentElement;
        const cite = block.querySelector('cite');
        out.push({ text: h3.innerText.replace(/\s+/g, ' ').trim().slice(0, 160), site: cite ? cite.innerText.split(' ')[0] : '', ad: false });
      }
    }
    return out;
  }, withOrganic);

  // Read the results page currently open; returns its ledger lines and counts.
  const extract = async (query, shopping) => {
    const kind = shopping ? 'google shopping' : 'google web';
    const source = `B2: ${kind}: ${query}`;
    for (const name of ['Odrzuć wszystko', 'Reject all', 'Alle ablehnen']) {
      try { await page.getByRole('button', { name }).click({ timeout: 800 }); break; } catch (e) { /* no banner */ }
    }
    let cards = await collect(!shopping);
    for (let i = 0, stable = 0; i < 15 && stable < 2; i++) {
      await page.mouse.wheel(0, 4000);
      await page.waitForTimeout(700);
      const next = await collect(!shopping);
      stable = next.length > cards.length ? 0 : stable + 1;
      if (next.length > cards.length) cards = next;
    }
    const lines = [], seen = new Set(), resolvedKeys = [], missed = [], sources = new Set();
    const ads = [];
    for (const card of cards) {
      if (card.ad) { ads.push(card); continue; }
      let domain = '';
      try { domain = host(card.site); } catch (e) { /* no address shown */ }
      if (domain && !GOOGLE.test(domain) && !sources.has(domain)) {
        sources.add(domain);
        lines.push(JSON.stringify({ type: 'source', name: domain, found_via: source }));
      }
    }
    for (let i = 0; i < ads.length; i += PARALLEL) {
      const chunk = ads.slice(i, i + PARALLEL);
      const urls = await Promise.all(chunk.map((card) => resolve(card.href)));
      chunk.forEach((card, j) => {
        const shopUrl = clean(urls[j]);
        if (!shopUrl) { missed.push(card); return; }
        resolvedKeys.push(key(card.text));
        if (seen.has(shopUrl)) return;
        seen.add(shopUrl);
        lines.push(JSON.stringify({ type: 'offer', source, url: shopUrl, title: card.text.slice(0, 160), search_price: price(card.text) }));
      });
    }
    const leads = [];
    let clicks = 0;
    for (const card of missed) {
      const k = key(card.text);
      if (!PRICE.test(card.text) || k.length < 15) continue;
      if (resolvedKeys.some((r) => r.includes(k.slice(0, 40)) || k.includes(r.slice(0, 40)))) continue;
      if (leads.some((text) => key(text) === k)) continue;
      const shopUrl = clicks++ < CLICK_LIMIT ? clean(await viaClick(card.mark)) : '';
      if (shopUrl) {
        resolvedKeys.push(k);
        if (!seen.has(shopUrl)) {
          seen.add(shopUrl);
          lines.push(JSON.stringify({ type: 'offer', source, url: shopUrl, title: card.text.slice(0, 160), search_price: price(card.text) }));
        }
        continue;
      }
      leads.push(card.text.slice(0, 160));
    }
    for (const text of leads) lines.push(JSON.stringify({ type: 'lead', text, query, search_price: price(text) }));
    const offers = lines.length - sources.size - leads.length;
    lines.unshift(JSON.stringify({ type: 'query', text: query, kind: shopping ? 'shopping' : 'web',
      engine: host(page.url()), found: offers }));
    await page.evaluate(([mark, items]) => { for (const item of items) console.log(mark + ' ' + item); },
      [`PRICE_SHARD ${batch}`, lines]);
    return { lines: lines.length, offers, sources: sources.size, leads: leads.length, cards: cards.length };
  };

  const here = new URL(page.url());
  const plan = (here.hash.match(/[#&]pr=([^&]+)/) || [])[1] || here.searchParams.get('pr');
  if (plan) {
    let spec;
    try { spec = JSON.parse(decodeURIComponent(escape(atob(plan.replace(/-/g, '+').replace(/_/g, '/'))))); }
    catch (e) { return JSON.stringify({ error: 'unreadable pr parameter; print a new URL with `query batch`' }); }
    const done = [];
    let total = 0;
    for (const item of spec.queries) {
      const shopping = item.kind === 'shopping';
      const target = `https://${spec.engine || 'www.google.pl'}/search?q=${encodeURIComponent(item.text)}&hl=${spec.hl || 'pl'}&gl=${spec.gl || 'pl'}${shopping ? '&udm=28' : ''}`;
      await page.goto(target, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForTimeout(800);
      if (await captcha()) {
        return JSON.stringify({ batch, done, stopped: `CAPTCHA at "${item.text}" (${item.kind})`, expect: total,
          next: `import-console "$LEDGER" --batch ${batch} --expect ${total}; then follow CAPTCHA in SKILL.md and run query batch again` });
      }
      const stats = await extract(item.text, shopping);
      total += stats.lines;
      done.push(`${item.kind} "${item.text}": ${stats.offers} offers, ${stats.leads} leads`);
    }
    return JSON.stringify({ batch, done, expect: total,
      next: `python3 <skill-dir>/tools/price_ledger.py import-console "$LEDGER" --batch ${batch} --expect ${total}` });
  }

  const query = here.searchParams.get('q') || '';
  if (!/google\./.test(here.hostname) || !query) {
    return JSON.stringify({ error: 'open the URL from `query batch`, or a Google results page (search?q=…)' });
  }
  if (await captcha()) {
    return JSON.stringify({ error: 'CAPTCHA: tell the user, run tools/wait_captcha.js, then run this again' });
  }
  const stats = await extract(query, here.searchParams.get('udm') === '28');
  return JSON.stringify({ batch, query, ...stats, expect: stats.lines,
    next: `python3 <skill-dir>/tools/price_ledger.py import-console "$LEDGER" --batch ${batch} --expect ${stats.lines}` });
}
