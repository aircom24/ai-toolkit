// Playwright snippet template filled in by measure_page.py; do not run this file directly.
// It visits the target at every width and colour scheme, saves a first-screen screenshot of each, and returns one
// compact JSON string of layout metrics for check_metrics.py. It reads the page only; it never clicks or types.
async (page) => {
  const CONFIG = /*CONFIG*/;
  // Viewport heights per width: common phone, tablet and laptop screens.
  const HEIGHTS = {390: 844, 768: 1024, 1366: 900};

  const collect = () => {
    const visible = el => {
      const s = getComputedStyle(el);
      if (s.display === 'none' || s.visibility === 'hidden' || +s.opacity === 0) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    };
    const describe = el => {
      const id = el.id ? '#' + el.id : '';
      const cls = typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/)[0] : '';
      return el.tagName.toLowerCase() + id + cls;
    };
    const textOf = el => (el.innerText || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    const median = xs => { const a = [...xs].sort((p, q) => p - q); return a.length ? a[Math.floor(a.length / 2)] : 0; };

    // Colour contrast (WCAG 2.x relative luminance).
    const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null;
      const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1}; };
    const lum = ({r, g, b}) => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
    const background = el => { for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor);
      if (c && c.a > 0.5) return c; } return {r: 255, g: 255, b: 255, a: 1}; };
    const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };

    const textEls = [...document.body.querySelectorAll('*')].filter(el =>
      [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && visible(el)).slice(0, 600);
    const small = [], lowContrast = [];
    for (const el of textEls) {
      const s = getComputedStyle(el), size = parseFloat(s.fontSize), bold = +s.fontWeight >= 700;
      if (size < 12) small.push({el: describe(el), size, text: textOf(el)});
      const fg = parse(s.color);
      if (fg) { const need = size >= 24 || (bold && size >= 18.66) ? 3 : 4.5; const got = ratio(fg, background(el));
        if (got < need) lowContrast.push({el: describe(el), ratio: +got.toFixed(2), need, text: textOf(el)}); }
    }

    // Opening block: the first sizeable block of the main content after the page heading.
    const root = document.querySelector('main') || document.body;
    const h1 = root.querySelector('h1');
    const after = h1 ? h1.getBoundingClientRect().bottom : 0;
    const hint = root.querySelector('[data-hero], .hero');
    const opening = hint && visible(hint) ? hint : [...root.children].find(el => visible(el)
      && el.getBoundingClientRect().top >= after - 1 && el.getBoundingClientRect().height > 120);
    const openRect = opening ? opening.getBoundingClientRect() : null;

    const tables = [...document.querySelectorAll('table')].filter(visible).slice(0, 5).map(t => {
      // Rows inside a closed <details> are not on screen at rest, so they are not measured.
      const rows = [...t.querySelectorAll('tbody tr')].filter(r => visible(r) && !r.hidden
        && !r.closest('details:not([open])'));
      const heights = rows.slice(0, 30).map(r => Math.round(r.getBoundingClientRect().height));
      const headRow = t.querySelector('thead tr') || t.querySelector('tr');
      let scroller = null;
      for (let e = t.parentElement; e && e !== document.body; e = e.parentElement) {
        if (/(auto|scroll)/.test(getComputedStyle(e).overflowX)) { scroller = e; break; } }
      return {el: describe(t), columns: headRow ? headRow.children.length : 0, rows: rows.length,
        rowMedian: median(heights), rowMax: Math.max(0, ...heights), width: Math.round(t.scrollWidth),
        inScroller: !!scroller};
    });

    const interactive = [...document.querySelectorAll('a[href], button, input, select, textarea, summary, [role="button"]')]
      .filter(visible);
    const smallTargets = innerWidth <= 480 ? interactive.filter(el => !el.closest('p')).filter(el => {
      const r = el.getBoundingClientRect(); return r.width < 32 || r.height < 32; })
      .map(el => ({el: describe(el), w: Math.round(el.getBoundingClientRect().width),
        h: Math.round(el.getBoundingClientRect().height), text: textOf(el)})) : [];
    const unnamed = interactive.filter(el => el.matches('a, button, [role="button"]') && !textOf(el)
      && !el.getAttribute('title') && !el.querySelector('img[alt]:not([alt=""])')).map(describe);
    const unlabelled = [...document.querySelectorAll('input:not([type=hidden]), select, textarea')].filter(visible)
      .filter(el => !el.getAttribute('aria-label') && !el.closest('label') && !(el.id && document.querySelector(`label[for="${el.id}"]`)))
      .map(describe);

    const images = [...document.images].filter(visible);
    const content = images.filter(i => Math.min(i.getBoundingClientRect().width, i.getBoundingClientRect().height) >= 16);
    const smallImages = content.filter(i => Math.min(i.getBoundingClientRect().width, i.getBoundingClientRect().height) < 48);
    const dataSrcs = [...document.querySelectorAll('[src^="data:"]')].map(e => e.getAttribute('src'));
    const resources = performance.getEntriesByType('resource').reduce((sum, r) => sum + (r.transferSize || r.encodedBodySize || 0), 0);

    return {
      title: document.title || '',
      h1Count: document.querySelectorAll('h1').length,
      viewport: {w: innerWidth, h: innerHeight},
      overflowX: document.documentElement.scrollWidth - innerWidth,
      opening: openRect ? {el: describe(opening), height: Math.round(openRect.height),
        ratio: +(openRect.height / innerHeight).toFixed(2)} : null,
      tables,
      smallText: {count: small.length, examples: small.slice(0, 3)},
      lowContrast: {count: lowContrast.length, examples: lowContrast.slice(0, 3)},
      smallTargets: {count: smallTargets.length, examples: smallTargets.slice(0, 3)},
      images: {count: content.length, under48: smallImages.length,
        minSize: content.length ? Math.round(Math.min(...content.map(i => Math.min(i.getBoundingClientRect().width,
          i.getBoundingClientRect().height)))) : null,
        broken: images.filter(i => i.complete && !i.naturalWidth).length,
        noAlt: [...document.images].filter(i => !i.hasAttribute('alt')).length},
      unnamedControls: unnamed.slice(0, 5), unnamedCount: unnamed.length,
      unlabelledInputs: unlabelled.slice(0, 5), unlabelledCount: unlabelled.length,
      weight: {html: document.documentElement.outerHTML.length, resources,
        dataUris: dataSrcs.length, duplicateDataUris: dataSrcs.length - new Set(dataSrcs).size},
      background: getComputedStyle(document.body).backgroundColor,
    };
  };

  const runs = [];
  for (const width of CONFIG.widths) {
    for (const scheme of CONFIG.schemes) {
      await page.setViewportSize({width, height: HEIGHTS[width] || 900});
      await page.emulateMedia({colorScheme: scheme});
      await page.goto(CONFIG.url, {waitUntil: 'load', timeout: 45000});
      await page.waitForTimeout(CONFIG.settleMs);
      const metrics = await page.evaluate(collect);
      const shot = `${CONFIG.outDir}/shot-${width}-${scheme}.png`;
      await page.screenshot({path: shot});
      // One full-page screenshot per width (light) shows content below the first screen, such as tables.
      const full = scheme === CONFIG.schemes[0] ? `${CONFIG.outDir}/full-${width}-${scheme}.png` : null;
      if (full) await page.screenshot({path: full, fullPage: true});
      runs.push({width, scheme, screenshot: shot, fullScreenshot: full, ...metrics});
    }
  }
  await page.emulateMedia({colorScheme: 'light'});
  // The full result stays in the page for browser_evaluate to save as metrics.json; only a summary is returned,
  // so the large JSON never has to be copied by hand.
  const result = JSON.stringify({url: CONFIG.url, measuredAt: new Date().toISOString(), runs});
  await page.evaluate(text => { window.__designMetrics = text; }, result);
  return `measured ${runs.length} runs; save with browser_evaluate "() => window.__designMetrics" `
    + `to ${CONFIG.outDir}/metrics.json`;
}
