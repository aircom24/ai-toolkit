# Thorough ledger procedure

The full verification procedure of price-research 1.1, kept for runs that must check every offer by hand: delivery
and coupon terms per shop, in-store leaflets, memberships and cart checks. The agent farm in `SKILL.md` is the
default; use this procedure only when the user asks for a thorough run or for something the farm does not do yet.
Its shared rules (accuracy, preflight, requirements interview, uncertainty, output quality) are installed with the
skill under `_shared/rules/`.

## Contents

- Purpose and scope
- Principles
- Inputs
- Requirements
- Tools
- Stages
- CAPTCHA
- Dashboard
- Promotions
- Row fields
- Calculations and quality
- Browser and privacy
- Output
- Error handling
- Quality checklist
Research current offers for a product, verify which ones can really be bought and rank them by what the user pays.
Every run follows the same procedure, stages A to E, and shows its progress on a live dashboard.

## Purpose and scope

- **Purpose:** find every plausible current offer, verify each on its own page, collect each shop's delivery and
  coupon terms, and rank the verified offers by the metric the user asked for.
- **In scope:** Google Shopping and web results, Ceneo offer lists, chain leaflets for in-store shopping, reading
  product pages, variant and package sweeps, delivery, membership (Allegro Smart, Prime) and coupon terms, reversible
  cart checks of public codes, price and unit-price ranking, a report page and a live run dashboard.
- **Out of scope:** placing orders, paying, signing up, sending messages or any other consequential action;
  bypassing CAPTCHA, rate limits, logins or other access controls; using the user's real browser profile.

## Principles

- **One procedure, run to the end.** There are no quick or deep modes. A run reads dozens of pages and makes many tool
  calls; that is expected. Time, tool calls, context length or a guess that more checks "will not change the
  decision" are never reasons to stop, skip a stage or answer from search cards. Never offer a "preliminary",
  "quick" or "partial" result, and never ask whether to continue.
- **The only reasons to stop early:** no isolated browser or no page fetch (preflight); every search engine blocked
  and the user did not solve the CAPTCHA within the wait; the user says stop. Then report the run as incomplete
  before any result, naming the open stages. When the context grows long, keep going from the ledger in batches.
- **The ledger is the source of truth.** Every URL, query, lead, shop term and stage lives in the ledger kept by
  [the ledger tool](../tools/price_ledger.py), never in prose notes. No URL is silently dropped.
- **The model reads, scripts count.** A model (you or a verification agent) reads every price, old price, 30-day low,
  promotion, stock state and shop term from the page and quotes the price in `price_quote`. Scripts only collect
  links, store state, compute totals and units, check gates and render pages. Never write a script that parses
  prices or promotions out of page text, and never write your own scraping script: use the bundled tools. A price on
  a Google card (`search_price`) is a hint; when the page differs, the audit asks you to explain it.
- **Cheapest means confirmed.** A ranking rests on `confirmed` rows with a URL, a quote and a check date.
- **Fast by structure, never by skipping.** Speed comes from doing the same reading in parallel and in the right
  order, not from reading less: verification starts as soon as the first Google batch is imported and runs while
  discovery continues; agents and browser tabs work in parallel; rows are read cheapest card first; domains that
  needed the browser in earlier runs go straight to the browser queue; one marketplace offer reached by several URLs
  is read once (`product_key`); triage and status changes are done in bulk (`rows`, `set --id a,b,…`).
- **Accuracy:** follow accuracy (`accuracy.md`).

## Inputs

| Input | Required | Description | Question when missing |
|-------|----------|-------------|-----------------------|
| `product` | yes | Product or category, with required features, composition, compatibility, variant or size. | "Which product are you looking for, and which features are required?" |
| `market` | yes | Country, currency, delivery destination. | "Search in Poland, prices in PLN, delivery to Poland? (yes / other)" |
| `channel` | no | `online`, `in-store` (chain leaflets and apps near a town) or `both`, plus the town. Skipped: `both` when the user names a town, chains or leaflets, otherwise `online`. | "Online with delivery, in-store promotions near you (which town?), or both? (skip = online)" |
| `memberships` | no | Programs and apps the user has: `allegro-smart`, `amazon-prime`, `empik-premium`, `lidl-plus`… Delivery and prices behind them are counted. Skipped: none. | "Do you have Allegro Smart, Amazon Prime, Empik Premium or shop apps like Lidl Plus? (skip = none)" |
| `metric` | no | `item`, `delivered`, `effective` (what the user pays with coupon and delivery), `piece` (what one item costs delivered: sticks, cans, tubes, also in multipacks), `unit` (per kg, l) or `active`. Skipped: `piece` for products bought as countable items when every confirmed row has delivery, else `effective` when every confirmed row has delivery, else `unit` for products sold in sizes, else `item`. | "Rank by item price, total you pay, or price per unit? (skip = all relevant)" |
| `exclusions` | no | Sellers, brands, formulations, used items, marketplaces to leave out. | "Anything to exclude? (skip = nothing)" |
| `conditions` | no | Promotion conditions counted in the ranking: `app`, `card`, `coupon`, `membership`. Skipped: app, card and coupon count; membership counts only for programs in `memberships`. | (asked only when in-store or app promotions are found) |

## Requirements

- **Isolated browser with a visible window** (Playwright MCP, `browser_navigate`, `browser_run_code_unsafe`):
  required. Google, CAPTCHA and pages that render prices with JavaScript need it. Never a browser with the user's
  own profile. Without it, stop.
- **Page fetch** (`WebFetch`): required; verification agents read product pages with it.
- **Web search** (`WebSearch`): coupon and terms searches.
- **Python 3**, standard library only, for the tools.
- **Sub-agent tool** (`Agent`): verification agents in stage C. Without it, process the packages yourself one by one;
  the procedure is the same.
- **Artifact and ArtifactData tools**: the dashboard and the report page. Without them, save the report as a local
  file and print the stage list in chat after each stage.
- **PushNotification**: optional; tells the user when the run waits for them.

## Tools

| Tool | Runs | Does |
|---|---|---|
| [google_shopping.js](../tools/google_shopping.js) | in the browser, `browser_run_code_unsafe` with `filename` | Reads every Google Shopping or web result card, resolves shop URLs, writes them to the console as a batch |
| [wait_captcha.js](../tools/wait_captcha.js) | in the browser | Waits up to 10 minutes until the user has solved a verification page |
| [read_pages.js](../tools/read_pages.js) | in the browser | Reads the browser queue (or shop delivery pages) in up to 6 parallel tabs and returns raw text windows around prices, stock, delivery and seller for the model to read; never parses prices |
| [price_ledger.py](../tools/price_ledger.py) | shell | Ledger: queries, offers, leads, packages, shop terms, stages, audit, ranking, dashboard snapshot |
| [render_report.py](../tools/render_report.py) | shell | Report page from the audited ledger |
| [dashboard.html](../tools/dashboard.html) | published once | Live run page fed by `price_ledger.py status` |

## Stages

Mark each stage on the dashboard as it starts and ends (`Dashboard` below). Tick a box only after the stage ran,
with its evidence: counts of queries, rows, pages, packages or terms.

### A · Setup

- [ ] **A1 Preflight.** Follow the environment preflight (`environment-preflight.md`). Check the
  Playwright tools (run `async (page) => 'ok'`), WebFetch, `python3`, the sub-agent tool, Artifact and ArtifactData.
  Playwright MCP only runs files inside its output folder, so copy the browser tools there first:
  `mkdir -p /tmp/playwright-mcp/pr && cp <skill-dir>/tools/*.js /tmp/playwright-mcp/pr/` and pass
  `/tmp/playwright-mcp/pr/<tool>.js` as `filename` (use the folder the Playwright tool names when it differs).
  Open `https://www.google.pl` in the browser and confirm the window is visible to the user. Report one short list.
  Without a browser or page fetch, stop. Then open the dashboard (`Dashboard`, first run: publish it).
  **CAPTCHA up front:** while the user is still at the keyboard (right after the interview), open one Google
  Shopping result page and the marketplaces the market needs (`allegro.pl` in Poland) once; if a check appears,
  follow `CAPTCHA` now. A check solved at the start keeps the session usable for hours; one met at stage C, when the
  user has left, costs a marketplace's whole offer list.
- [ ] **A2 Interview.** Follow the requirements interview (`requirements-interview.md`): ask every
  missing required input and the optional ones in one numbered message, then wait. Then start the ledger:

  ```bash
  RUN=<yyyymmdd-hhmm-short-name>; LEDGER="$TMPDIR/price-research-$RUN.json"; WORK="$TMPDIR/price-research-$RUN"
  python3 <skill-dir>/tools/price_ledger.py init "$LEDGER" --run-id "$RUN" --scope \
    '{"product":"<name>","country":"PL","currency":"PLN","channel":"online","memberships":["allegro-smart"],"lang":"pl"}'
  ```

  Add `metric` when the user chose one; `lang` follows the user's language.

### B · Discovery (main agent only)

Read the discovery guide (`discovery.md`) before B1 and follow it.

- [ ] **B1 Query map.** Build the terminology map (synonyms, brand product names, sizes, formulations, misleading
  labels) and turn it into queries: `query add "$LEDGER" "<query>"` adds a Google Shopping query. Add web results
  (`--kind both`) only for the 2–4 core product names; elsewhere they repeat Shopping. At least 8 queries, and for
  products bought as countable items always the multipack queries ("<product> zestaw", "<product> 6x<size>",
  "<product> multipak"): sets of 2–6 often beat the single item per piece.
- [ ] **B2 Google Shopping and web.** Repeat until `query batch` says "no pending queries": `query batch "$LEDGER"`
  prints an `about:blank#pr=…` address for up to 6 queries; `browser_navigate` to it, run the extractor once (it runs
  every query of the batch, about 10 s each), then import with the `import-console` line it returns. The import
  closes the leads that repeat known offers, turns "… i inne ceny" product cards into families and text ads into
  sources; close the few leads left by hand. CAPTCHA: follow `CAPTCHA`.
  **Triage and start verifying early.** After each import, list the new rows compactly (`rows "$LEDGER" --status
  pending`, narrow with `--match "spray|żel|roll-on"`), and reject the clear non-matches by title in one call
  (`set "$LEDGER" --id offer-0011,offer-0019,… --status "rejected — evidence" --reason "spray (title)"`). Then run
  C1 and start the agents for the rows so far (C2) while you continue with B2b and B3; later rounds only add new
  packages. Discovery and verification overlap; neither is shortened.
- [ ] **B2b Ceneo and leaflets.** For each product family, read its Ceneo offer list and add every shop. For
  `in-store` or `both`, read the chains' leaflets and app promotions near the town.
- [ ] **B3 Saturation.** Add queries from new terms, brands and sizes found so far; run B2 for them; record
  `saturation --new-rows N`. Repeat until a round adds no relevant row.

### C · Verification

- [ ] **C1 Packages.** `package "$LEDGER" --out-dir "$WORK/packages"` splits pending rows by domain into packages
  (about 30 offers per agent, up to 8 agents, cheapest card first within each package) and leaves rows that need the
  browser to you: domains already marked `access browser|user`, and domains remembered from earlier runs
  (`~/.claude/price-research/domains.json`, written by `source access` and by worker source lines; entries expire
  after 120 days, and `source access <domain> --mode fetch` clears one). Run it again whenever new rows arrive.
- [ ] **C2 Page reading.** Start one verification agent per package, in parallel, with the brief in
  the verification worker (`verify-worker.md`) filled in, in the background. Agents write their shard in
  parts as they go; import every finished part at once, without waiting for the agent:
  `import "$LEDGER" "$WORK"/packages/shard-<label>-part*.jsonl` (already imported parts update nothing). Rows the
  agents could not read return with `needs_browser`; start C3 on them while the agents still run. Run `package` again
  if new pending rows appeared.
- [ ] **C3 Browser queue.** `queue "$LEDGER" --out "$WORK/list.json" --limit 40` writes the next rows that need the
  browser (CAPTCHA, HTTP 403, prices loaded by JavaScript, a domain marked or remembered as browser-only), interleaved
  by domain and cheapest first. `browser_navigate` to `about:blank#list=$WORK/list.json&tabs=3` and run
  [read_pages.js](../tools/read_pages.js) (`filename`); it reads the pages in parallel tabs, one page per domain at a time,
  and returns the heading, text windows around each price, stock and delivery words, the seller line and the photo.
  Read every page's windows yourself, like a worker reads a page, and write one shard line per row (the `id` is
  enough; `url` is filled in) with `read_in_browser: true`; import it. Repeat until the queue is empty. When a window
  is ambiguous (two prices without labels, a missing seller), open that page alone with `browser_navigate` and read
  it fully. Rows the reader returns as `blocked` follow `CAPTCHA`.

### D · Terms

- [ ] **D1 Delivery, coupons and memberships.** For every domain with a confirmed offer, and on marketplaces for every
  seller with one, record the terms once (agents return them for their domains; check and complete them):

  ```bash
  python3 <skill-dir>/tools/price_ledger.py source terms "$LEDGER" allegro.pl --seller "<seller>" \
    --field delivery_price=9.99 --field free_delivery_threshold=none \
    --field member_program=allegro-smart --field member_delivery_price=0 --field member_free_from=45
  python3 <skill-dir>/tools/price_ledger.py source terms "$LEDGER" mediaexpert.pl \
    --field delivery_price=14.90 --field free_delivery_threshold=99 \
    --field coupon_checked="pepper.pl/kupony, picodi, shop promotions page: no code"
  ```

  Terms fields: `delivery_price` (cheapest method to the destination; `0` for free pickup), `delivery_unknown` (why),
  `free_delivery_threshold` (amount, `none` or `unknown`), `delivery_note`, `coupon_checked` (where codes were
  searched and what was found), `coupon_code`, `coupon_note`, `member_program`, `member_delivery_price`,
  `member_free_from`. Mark offers that carry a program badge with `--field program=allegro-smart`. Coupon sweep and
  delivery reading: see the verification worker (`verify-worker.md`). Shops whose delivery page the
  agents could not read: `queue "$LEDGER" --terms --out "$WORK/terms.json"`, then `read_pages.js` with
  `about:blank#list=$WORK/terms.json&tabs=3&mode=terms` finds and reads each shop's delivery page. Run D1 for a shop
  as soon as its first offer is confirmed, not after all of C.

### E · Result

- [ ] **E1 Audit and ranking.** `audit "$LEDGER"`, fix every listed row, audit again until OK, then
  `rank "$LEDGER" --metric <m>` for every metric the data supports; for countable items always `piece`, so a
  multipack competes per item with single packs. Unit metrics rank one base-unit group at a time (rows sold in g are
  listed apart from rows sold in ml; `--unit-group kg` ranks them).
- [ ] **E2 Leader recheck.** Open the top 5 of the headline metric again in the browser: price, stock, promotion,
  30-day low; test public codes in the cart when safe and reversible; search multipacks in their shops and compare
  them per item (`piece`). Record changes with `set`, audit and rank again.
- [ ] **E3 Report.** Render, publish and answer (`Output`). Mark E3 done with `--link <report URL>`.

## CAPTCHA

When the extractor returns `error: CAPTCHA` or a page shows a verification check:

1. `stage "$LEDGER" <stage> waiting --note "CAPTCHA on <domain>" --why "Solve it in the browser window"`, push the
   dashboard snapshot, and send a PushNotification ("price-research waits for you: CAPTCHA on <domain>").
2. Write one line to the user: "Rozwiąż weryfikację w oknie przeglądarki; czekam do 10 minut." Then run
   [wait_captcha.js](../tools/wait_captcha.js) with `browser_run_code_unsafe` (`filename`). Never solve, script or bypass
   the check.
3. `solved: true`: set the stage `active` again and continue where you were.
4. `solved: false`: for Google, run the same query on `duckduckgo.com` (never Bing); for a shop, `source access
   <domain> --mode user --reason "CAPTCHA not solved"` and leave its rows `unconfirmed` with that reason. When every
   search engine is blocked, end your turn with one question to the user and wait for the answer.

## Dashboard

A fixed page, [dashboard.html](../tools/dashboard.html), shows the newest snapshot of the run. Design is fixed in the
file; a run never edits it.

- **First run:** read `~/.claude/price-research/dashboard.json`. If it is missing, or its `version` differs from
  this skill's version, publish `<skill-dir>/tools/dashboard.html` with the Artifact tool (icon `gauge`; capabilities
  `{"db": {"rules": [{"path": "", "read": "view", "write": "admin"}]}}`; with `url` when the file has one), then
  write `{"url": "<artifact url>", "version": "<skill version>"}` to that file. Give the user the link once, at A1.
- **Stages:** run `stage "$LEDGER" <id> active` when a stage starts and `stage … done` when it ends, with `--note`
  saying what is happening ("query 7 of 12: ariel 7,15 kg").
- **Pushing is driven by the ledger.** Every ledger command that changes something checks whether the dashboard is
  due an update (a stage or waiting state changed, rows were imported, or 3 minutes passed). When it is, the command
  writes the snapshot file and prints a line on stderr:

  `DASHBOARD: push this update now, before the next step -> ArtifactData action=set url=… collection=snapshots doc_id=… file_path=…`

  Whenever you see that line, make exactly that ArtifactData call next, before any other step. It is one call; each
  snapshot is a new document, so no version is needed. Never skip it because the run is busy: it is how the user
  follows the run. `status "$LEDGER" --out <file>` writes a snapshot on demand.
- A missing dashboard (no ArtifactData tool, a failed write) never stops the run.

## Promotions

Multi-buy and conditional promotions change the ranking, so the tool prices them:

- Store the mechanic in `promo` (`2+1`, `1+1`, `second:-50%`, `second:2.00`, `each:3@9.89`, `price:10.99`) and the
  regular single-pack price in `item_price`; never type a bundle total. The tool computes packs and total.
- `promo_requires` names the condition (`none`, `app:<name>`, `card:<name>`, `coupon:<name>`, `membership:<name>`);
  kinds in `scope.conditions` count. The audit fails when a confirmed row describes a multi-buy without `promo`, or
  when a row is set aside for an app or card condition; fix it or explain it in `promo_none`.

## Row fields

A confirmed row needs `title`, `item_price`, `price_quote`, `seller`, `stock_status`, `evidence_url`, `checked_at`,
delivery (its own or its shop's terms), `free_delivery_threshold`, `coupon_checked` and `image_url` or
`image_unavailable`. Other fields: `price_before`, `lowest_30d`, `price_note` (why the page differs from the card),
`quantity_value` and `quantity_unit` (net quantity of one item, as printed), `pack_count` (identical items in the pack:
6 for "6 x 50 ml"; `pack_none` explains a title that only looks like a multipack), `active_quantity_value`, `match`,
`variant`,
`variants_unchecked`, `program`, `coupon_price`, `final_price` (cart total), `promo` fields, `image_file`.
Unconfirmed, inaccessible and rejected rows need a `reason`.

## Calculations and quality

- Unit price = total paid / (packs × pack_count × net quantity of one item); the tool converts g, ml, pcs and ranks
  each base unit (kg, l, pcs) as its own group, never mixing them. Use net quantity, never servings or marketing
  counts. Compare all package sizes; never assume bigger is cheaper.
- `effective` = `final_price`, or (coupon price or total) + delivery after shop terms and memberships.
- `piece` = `effective` / (packs × pack_count). A multipack is one row with `pack_count`, never a total typed by
  hand; the audit fails when a title reads like a multipack ("6x50 ml", "2x", "3 szt.", "4-pak") without it.
- Compare like with like: separate pure products, blends, formulas, bundles, refurbished items and variants with
  different specifications. Judge quality from label and specification data on the product page, not brand claims.

## Browser and privacy

Use the isolated session only. Never extract, print or send cookies, tokens or saved logins. The user solves every
CAPTCHA. Go no further than a reversible cart check. Close the browser at the end of the run.

## Output

- **Report:** `render_report.py "$LEDGER" "$WORK/report.html" --lang <pl|en> --note "<price basis, coupon
  restrictions>"`; it refuses a ledger that fails the audit. Publish the file with the Artifact tool as is (icon
  `chart`, one-sentence description with product and check date). Design is fixed in the renderer.
- **Chat:** the best verified offer (product, seller, price, unit price, delivery and free-delivery threshold, what
  the user pays with membership and coupon, coupon search result, link); the next two, one line each with the gap;
  anything that changes the decision (coupon conditions, threshold, price above its 30-day low, unpriced variants,
  blocked shops); the report and dashboard links; the counts (queries, rows, confirmed, blocked domains).
- Without the Artifact tool: the report file path and two Markdown tables, confirmed and unconfirmed offers.
- Follow output quality (`output-quality.md`).

## Error handling

- **Required input missing:** ask in A2 and wait; never research a guessed product or market.
- **HTTP 403, 429, empty JavaScript page in WebFetch:** the row goes to the browser queue (`needs_browser`); after two
  failures on a domain, `source access <domain> --mode browser --reason …`. The domain is remembered for later runs.
- **Blocked in the browser too:** `source block <domain> --reason "<code, attempts>"`; its rows stay `unconfirmed`.
- **Out of stock or variant not selectable:** `unconfirmed` with the exact reason.
- **Audit fails:** do not rank; fix the listed rows and audit again.
- **Ledger tool error:** report the error line; never continue from memory.
- **Agent shard rejected:** the import names the bad lines and writes nothing; fix or drop them and import again.
- **User reports a missed offer:** add the URL, find which stage missed it, fix that gap, audit and rank again.

## Quality checklist

- [ ] Every stage A1–E3 ran and is `done` on the dashboard; no stage was skipped or shortened.
- [ ] No preliminary result was offered; the run stopped early only for a listed reason, named in the output.
- [ ] Every query is done, every lead closed, every listing source done or blocked, the last saturation round 0.
- [ ] Every price was read by a model from the page and quoted; differences from search cards are explained.
- [ ] Every multipack carries `pack_count`; countable items were ranked per item (`piece`).
- [ ] No script written during the run parsed prices or pages; only the bundled tools ran.
- [ ] Every domain and marketplace seller with a confirmed offer has terms; memberships applied as the user stated.
- [ ] The audit passed before ranking; the top 5 were rechecked; the report was rendered from the audited ledger.
- [ ] Unconfirmed prices are never presented as guaranteed; no consequential action was taken.
