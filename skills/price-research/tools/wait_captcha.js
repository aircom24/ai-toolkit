// CAPTCHA wait for the price-research skill.
//
// Run it with the Playwright MCP tool `browser_run_code_unsafe` (`filename` = the absolute path of this file)
// right after telling the user, in chat, to solve the check in the visible browser window. It never touches the
// check: it only looks every 5 seconds whether the page is still a verification page (Google /sorry/, reCAPTCHA,
// hCaptcha, DataDome, Cloudflare, Allegro and similar bot walls) and returns when it is gone or after 10 minutes.
// Result: {"solved": true, "after_s": 42, "url": "..."} or {"solved": false, "after_s": 600, "url": "..."}.
async (page) => {
  const LIMIT_MS = 10 * 60 * 1000;
  const STEP_MS = 5000;
  const blocked = async () => {
    const url = page.url();
    if (/\/sorry\/|captcha|challenge|cdn-cgi\/challenge|validate\.perfdrive|geo\.captcha-delivery/i.test(url)) return true;
    const selectors = [
      'form#captcha-form', 'iframe[src*="recaptcha"]', 'iframe[src*="hcaptcha"]', 'iframe[src*="captcha-delivery.com"]',
      'iframe[src*="challenges.cloudflare.com"]', '#challenge-form', '#cf-challenge-running', '[data-testid="captcha"]',
    ];
    for (const selector of selectors) {
      try { if (await page.locator(selector).count()) return true; } catch (e) { /* page navigating */ }
    }
    try {
      const text = (await page.locator('body').innerText({ timeout: 2000 })).slice(0, 2000);
      return /nietypowy ruch|unusual traffic|potwierdź, że jesteś człowiekiem|verify you are human|jesteś robotem|are you a robot/i.test(text);
    } catch (e) { return false; }
  };
  const start = Date.now();
  while (Date.now() - start < LIMIT_MS) {
    if (!(await blocked())) {
      return JSON.stringify({ solved: true, after_s: Math.round((Date.now() - start) / 1000), url: page.url() });
    }
    await page.waitForTimeout(STEP_MS);
  }
  return JSON.stringify({ solved: false, after_s: Math.round((Date.now() - start) / 1000), url: page.url() });
}
