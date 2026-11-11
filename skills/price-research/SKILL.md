---
name: price-research
description: Researches current online prices, deals, coupons and price-per-unit comparisons, ranks only offers verified as purchasable and presents them as a report page. Use when the user asks to find the cheapest offer for a product or to verify shopping deals.
version: 0.8.0
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
---

# Price Research

Research current online offers. Optimize for verified purchaseability, not search-result price alone.

## Purpose and scope

- **Purpose:** find every plausible current offer for a product, verify which ones can actually be bought, and rank
  the verified ones by the metric the user asked for.
- **In scope:** discovery on search engines, brand stores, retailers, comparison sites and marketplaces; variant and
  package-size sweeps; reading product pages; deal checks (public coupon codes, delivery thresholds, multipacks,
  30-day lowest price); reversible cart checks of public coupon codes; price and unit-price calculations; ranking
  from the ledger; a report page rendered from the ledger.
- **Out of scope:** placing orders, paying, signing up, sending messages or any other consequential action;
  bypassing CAPTCHA, rate limits, logins or other access controls; using the user's real browser profile or saved
  logins; judging quality from brand claims alone.

## Principles

- **The ledger is the source of truth.** Every discovered URL goes into the ledger kept by
  [the ledger tool](tools/price_ledger.py), not into model memory or prose notes.
- **No URL is silently dropped.** Every row ends with a final status and, unless confirmed, a reason.
- **Cheapest means confirmed.** A cheapest-offer claim rests on a `confirmed` row. Unconfirmed prices stay visible
  but are never presented as guaranteed.
- **Accuracy:** follow [accuracy](_shared/rules/accuracy.md). Every price, stock state and coupon result has a URL
  and a check date.

## Inputs

| Input | Required | Description | Question when missing |
|-------|----------|-------------|-----------------------|
| `product` | yes | The product or category to buy, with any required function, material, composition, compatibility, variant or size. | "Which product are you looking for, and which features are required?" |
| `market` | yes | Country, currency and delivery destination. | "Search in Poland, prices in PLN, delivery to Poland? (yes / other)" |
| `channel` | no | `online` (shops that deliver), `in-store` (promotions in retail chains' leaflets and apps, bought in a shop near the user) or `both`, plus the town for `in-store`. Skipped: `both` when the user names a town, chains, "gazetka" or "promocje w sieciach", otherwise `online`. | "Online with delivery, in-store promotions from leaflets near you (which town?), or both? (skip = both)" |
| `metric` | no | Headline ranking metric: `item` price, `delivered` price, `effective` (what the user pays: verified coupon plus delivery), `unit` price (per kg, litre, piece) or `active` (per unit of active ingredient, for example per kg of protein). Skipped: `effective` when delivery data exists for every confirmed row, otherwise `unit` for products sold in different sizes, otherwise `item`; the report shows every other metric the data supports. | "Rank by item price, total you pay (with coupon and delivery), or price per unit? (skip = all relevant)" |
| `exclusions` | no | Sellers, brands, formulations, used or refurbished items, marketplaces the user does not want. | "Anything to exclude? (skip = nothing)" |
| `depth` | no | `quick` (rounds R1–R2 and R6, no coverage gates, never called exhaustive), `standard` (all rounds and gates, one agent) or `deep` (all rounds and gates, more query variants; may split the shop sweep between worker agents). Skipped: `standard`. | "Search depth: quick, standard or deep? (skip = standard)" |
| `conditions` | no | Which promotion conditions count toward the ranked price: `app` (Lidl Plus, Moja Biedronka, Mój Lewiatan…), `card` (free loyalty card), `coupon`, `membership` (paid or business card such as Makro, Selgros). Skipped: `app`, `card` and `coupon` count and are marked on every offer; `membership` does not. | "Count prices that need a free app or loyalty card? Wholesale membership (Makro, Selgros)? (skip = app and card yes, membership no)" |

## Requirements

No capability from the preflight catalog. The skill needs these agent tools:

- **Isolated browser session** (for example a Playwright browser with a fresh profile): required. Discovery
  starts in the browser on the search engine the market's shoppers use (`google.pl` for Poland, the matching Google
  domain elsewhere): its Shopping results and its web results. The built-in web search tool is not a substitute: it
  may run from another country and has no shopping results, so it misses marketplaces such as Amazon. The browser
  also reads stock, variants, sellers and cart conditions on rendered pages. Without a browser, stop and say why.
  Never use a browser that runs the user's own profile or saved logins.
- **Page fetch** (`WebFetch`): required for reading product pages. Without it, stop.
- **Web search** (`WebSearch`): optional, a supplement to the browser searches for extra query variants.
- **Python 3** for the ledger tool, standard library only.
- **Sub-agent tool** (`Agent`): optional, used only in `deep` mode to split the shop sweep. Without it, `deep` runs
  sequentially.
- **Artifact publishing** (`Artifact` tool, claude.ai pages): optional, for the report page. Without it, the page is
  saved as a local HTML file and the chat gets the Markdown tables.

## Steps

1. **Check requirements.** Follow the [environment preflight](_shared/rules/environment-preflight.md). Report in one
   short list whether the isolated browser, page fetch, web search and `python3` are available, and whether the
   browser window is visible to the user (needed when a CAPTCHA appears). If the browser or page fetch is missing,
   stop.
2. **Interview the user.** Follow the [requirements interview](_shared/rules/requirements-interview.md). Ask every
   missing required input and the optional ones in one numbered message, using the questions from `Inputs`, and wait.
   Ambiguous product terms are asked about, following [uncertainty handling](_shared/rules/uncertainty-handling.md),
   only when they can change the result. This completes checkpoint CP0.
3. **Start the ledger.** Create one ledger per run in the temporary folder:

   ```bash
   LEDGER="$TMPDIR/price-research-<run-id>.json"
   python3 <skill-dir>/tools/price_ledger.py init "$LEDGER" \
     --scope '{"product":"<short product name>","country":"PL","currency":"PLN","depth":"standard","metric":"unit","conditions":["app","card","coupon"]}'
   ```

   Use the confirmed `product`, `market`, `metric` and `depth` values in `--scope`; leave `metric` out when the user
   skipped it and set it once the data shows which default applies. The `audit` search gate applies in every depth
   (at least one `--kind search` source `done`); the coverage gates follow `depth`;
   the report page uses `product` as its heading and `metric` as its headline ranking.
4. **Build a dynamic terminology map:**
   - canonical product attributes;
   - synonyms, abbreviations, translations, spelling variants and regional terms in the market's language;
   - brand-specific product names;
   - formulations, bundles, blends and broader commercial labels;
   - likely near-matches and misleading labels.
   - Derive terms from the user's wording, category structure, current product pages and search results. Do not rely
     on a fixed domain-specific keyword list. Extend the map whenever a round reveals a new term or brand.
   - Product titles are discovery hints, not authoritative classification.
5. **Run the discovery rounds** from [the discovery rounds](references/discovery-rounds.md) (R1–R5, then R6 on the leaders; `quick` runs R1–R2 and R6). Follow `Reading listings completely` on every
   listing. After every search result list, listing page or offers list, add **every** candidate URL:

   ```bash
   python3 <skill-dir>/tools/price_ledger.py add "$LEDGER" \
     --source "<round>: <query or listing URL>" --url "<exact URL>" --title "<result title>"
   ```

   `add` registers the URL's domain as a pending source; the audit fails until each source is searched or blocked.
   Preserve URLs with query parameters such as `selected_size`, flavor, seller or marketplace offer ID. Never replace
   one result list with another; merge all into the same ledger. Do not narrow discovery by package size, weight,
   count, flavor or price unless the user requires it; package-size queries are an expansion, not the start.
6. **Harvest every plausible candidate before ranking.** Keep direct matches, qualified variants, blends and formulas,
   near-matches and uncertain candidates. One row per exact offer URL, product ID, package size and selectable
   variant. Do not discard a candidate because its commercial name differs from the user's wording. Do not sample a
   long result list; process every row, in batches if needed.
7. **Classify candidates from current evidence:** direct match, qualified variant, blend or formula with the requested
   component, near-match, not a match, or uncertain. Evidence priority: ingredients, specifications and label data;
   product type or category; description; title; search snippet. Exclude only after evidence shows the candidate fails
   the requested intent. Keep uncertain candidates as `unconfirmed` and name the missing evidence.
8. **Open each candidate page** with page fetch, or in the isolated browser when rendered state, stock, variants,
   seller or checkout conditions matter. Then run the `Variant price sweep` below on every page with a selector.
9. **Record evidence for each row** with `set`:

   ```bash
   python3 <skill-dir>/tools/price_ledger.py set "$LEDGER" --id offer-0001 --status confirmed \
     --field item_price=129.90 --field seller="Shop" --field stock_status="in stock" \
     --field evidence_url="<URL>" --field checked_at=2026-11-09 --field quantity_value=1.0
   ```

   Record: product name, variant and net quantity; match classification and its basis; item price and currency;
   normalized price per kg, litre, unit or other measure; stock status; seller and fulfillment source; delivery price,
   threshold and timing; coupon code, eligibility, expiry and resulting price; exact URL and check date.
   A confirmed row needs at least `title`, `item_price`, `seller`, `stock_status`, `evidence_url` and `checked_at`,
   plus the checkout facts from `Checkout facts` below: delivery cost, free delivery threshold, the coupon search
   result and a product photo. `audit` fails while any of them is missing.
   Use these field names, so the ranking and the report page read them:

   | Field | Meaning |
   |---|---|
   | `quantity_value`, `quantity_unit` | Net quantity as printed, unit `g`, `kg`, `ml`, `l`, `pcs`, `m` and similar. The tool converts to kg, l, pcs or m. Needed for `unit`. |
   | `active_quantity_value` | Quantity of the active component in the same unit as `quantity_unit` (for example 1.52 for 2 kg at 76 % protein). Needed for `active`. |
   | `delivery_price` or `delivered_price` | Cheapest delivery to the destination, or item plus delivery. `0` when free. Needed for `delivered` and `effective`. |
   | `delivery_unknown` | Why the delivery cost could not be read (for example "marketplace seller rate shown only after the postal code"). Allowed instead of `delivery_price` only after the delivery page was read. |
   | `free_delivery_threshold`, `delivery_note` | Order value for free delivery (`none` when the shop has no free delivery, `unknown` when not stated); cheapest method, pickup point, timing. |
   | `coupon_code`, `coupon_price`, `coupon_note` | Verified public code, the item price after it, its conditions and expiry. |
   | `coupon_checked` | Where codes were searched and what was found, for example "pepper.pl/kupony, picodi, shop promotions page, product banner: no code; newsletter -10% first order only". Required for every confirmed row. |
   | `image_url`, `image_file`, `image_unavailable` | Product photo URL from the product page (`og:image` or JSON-LD `image`); a local copy for the report page; or why there is no photo. |
   | `final_price` | Total checked in the cart, when the cart shows it; overrides the `effective` calculation. |
   | `lowest_30d` | Lowest price of the last 30 days as the shop shows it (EU Omnibus rule) or as an aggregator's price history shows it. |
   | `match`, `variant`, `variants_unchecked`, `quantity_text` | Match class, selected option, unpriced options, size as shown. |
   | `promo` | Mechanic of a multi-buy or conditional promotion, never a hand-computed price: `2+1`, `1+1` (pay N, get N+M), `second:-50%`, `second:2.00`, `each:3@9.89` (each pack when buying 3), `price:10.99` (one pack at a promo price). With a `promo`, `item_price` is one pack at the regular price and `quantity_value` is one pack; the tool computes packs and total. See `Promotions`. |
   | `promo_requires`, `promo_valid`, `promo_limit` | Condition as `none`, `app:<name>`, `card:<name>`, `coupon:<name>` or `membership:<name>`; validity dates; purchase limit. |
   | `promo_none` | Why a row that mentions a promotion has no `promo` (no base price in the leaflet, brand-wide action without a product price, duplicate). |
10. **Verify purchaseability:** the product page shows the current price; the requested variant is selectable; stock
    or an actionable purchase state is visible; the price is not only an old, indexed or snippet value; a marketplace
    listing identifies the seller and the current offer.
11. **Collect the checkout facts** for every confirmed row (see `Checkout facts`): delivery cost and free delivery
    threshold, the coupon search, and the product photo. Test public coupon codes in the cart only when safe and
    reversible. Never submit an order, payment, signup, message or other consequential action.
12. **Handle access barriers honestly** (see `Error handling`). Never bypass them.
13. **Deduplicate** identical products and variants. Keep materially different formulations as separate candidates.
14. **Audit, then rank.**

    ```bash
    python3 <skill-dir>/tools/price_ledger.py audit "$LEDGER"
    python3 <skill-dir>/tools/price_ledger.py rank "$LEDGER" --metric item
    ```

    A non-zero audit exit or any error blocks the result. Run `rank` once per requested metric (`item`, `delivered`,
    `effective`, `unit`, `active`); each row shows its gap to the best offer. If a missed URL is found later, discard the ranking, add the URL, process it, audit again and rerank.
    Final invariant: `discovered == ledger rows == processed rows` and `pending == 0`.
15. **Recheck the leaders.** Right before reporting, open the top 3 offers of the headline metric again. A changed
    price or stock state goes into the ledger with `set`; then audit and rerank.
16. **Render the report page.**

    ```bash
    python3 <skill-dir>/tools/render_report.py "$LEDGER" "$TMPDIR/price-research-<run-id>.html" --lang pl \
      --note "<price basis, coupon restrictions, other notes>"
    ```

    `--lang` follows the user's language (`en` or `pl`). `--metric` (repeatable, first is the headline) forces
    metrics; without it the page shows `scope.metric` first and every metric that all confirmed rows support, and
    lists the partly supported ones as not ranked. The renderer refuses a ledger that fails `audit`.
17. **Publish and report.** Run the quality checklist. If the Artifact tool is available, publish the HTML file with
    it as is (icon `chart`, a one-sentence description naming the product and check date); the page follows the
    Artifact page contract and is private until the user shares it. To refresh a published report after a recheck,
    render to the same file and publish it again to the same URL. Then write the chat output described below.

## Discovery rounds

Rounds R1 (search engine), R2 (aggregators), R2b (chain leaflets and app promotions, for `in-store`), R3 (family
sweep), R4 (shop sweep), R5 (saturation) and R6 (deal check on the leaders). Read
[the discovery rounds](references/discovery-rounds.md) before step 5 and follow it round by round.

## Promotions

Multi-buy and conditional promotions change the ranking, so the tool prices them, not the agent:

- Store the mechanic in `promo` and the regular single-pack price in `item_price`. The tool computes the packs to buy
  and the total paid; `unit` is the total divided by all packs, `item` is the price per pack after the promotion,
  `delivered` and `effective` use the total.
- A discount on the second pack is rounded to the grosz/cent as the till does (7,99 zł −50% = 4,00 zł).
- `promo_requires` names the condition. Kinds in `scope.conditions` (default `app`, `card`, `coupon`) are counted;
  `membership` is shown on the report as "not counted" unless the user allowed it.
- The report shows each promotion as chips (mechanic, condition, validity) and the "you pay" column with the packs
  and the regular price, so the user sees what the bundle costs and what it takes.
- `audit` fails when a confirmed row describes a multi-buy in its text without `promo`, when a row is set aside for an
  app or loyalty-card condition, and when a `promo` cannot be read. Fix the row or explain it in `promo_none`.

## Checkout facts

Collected for every confirmed row, in every depth, before the audit. The price alone does not show what the user
pays or which offer it is.

- **Delivery.** Read the shop's delivery page (`dostawa`, `koszty dostawy`, `shipping`) and the product page delivery
  box once per shop. Record the cheapest method to the destination as `delivery_price` (`0` for free pickup that the
  user can use), the order value for free delivery as `free_delivery_threshold` (`none` or `unknown` when so), and the
  other methods in `delivery_note`. Marketplace sellers have their own rates: read the seller's terms; when the rate
  is shown only after a postal code or login, set `delivery_unknown` with that reason. A shop delivery page counts
  for all its offers; in `deep` mode the workers' `source` lines carry `delivery`, `free_delivery_threshold` and
  `codes` for their domains, so copy them onto the confirmed rows and open the pages only to check them.
- **Discount codes (coupon sweep).** Once per shop with a confirmed offer, and once for the product brand:
  - web search with the current month and year: `"<shop> kod rabatowy <month> <year>"`, `"<shop> kupon"`,
    `"<shop> promo code"`, `"<brand> kod rabatowy"`; in `deep` also `"<shop> Black Friday kod"` or the current sale
    event, and `"<shop> cashback"`;
  - the coupon aggregators: `pepper.pl/kupony/<shop domain>` and one more site (picodi, kuponation or a local
    equivalent); the shop's own promotions, newsletter and app pages; banners on the product page and in the cart;
  - a code counts when it appears on the shop's own page or a cart test accepts it; a code seen only on a coupon
    site is recorded in `coupon_note` as unverified, never as a price. Record conditions: minimum order, first order,
    newsletter, app only, category, expiry, not combinable;
  - record the sweep in `coupon_checked` ("searched: …; found: …" or "none found"). Codes that need more than the
    user accepted in `conditions` are reported separately.
- **Photo.** Take the product photo URL from the product page (`og:image` meta, JSON-LD `image`, or the main gallery
  image) into `image_url`. For the report page, download the photos of the confirmed rows into their own folder
  `$TMPDIR/price-research-<run-id>/img/` (for example `curl -sL -o <offer-id>.jpg <image_url>`) and set
  `image_file`; the renderer embeds only real JPEG, PNG, WebP or GIF files up to 400 KB and ignores anything else.
  When the page has no photo or the download is blocked, set `image_unavailable` with the reason.
  Resize photos to at most 600 px (`sips -Z 600` on macOS); the renderer embeds each photo once. For a leaflet offer,
  crop the product from the leaflet page (`sips -c <height> <width> --cropOffset <y> <x>`) so the thumbnail shows
  the product, not the whole page.

## Reading listings completely

A missed page is a missed offer. On every listing (search results, category, aggregator, shop search):

- Read every page. Follow the pagination links or page parameter until the last page; record the count in
  `source done --pages`.
- Page fetch tools may summarize or truncate long pages. Ask the fetch for a complete list of every product with
  name, size, price and URL, not a summary. If the answer looks cut (fewer items than the listing count, or the end
  of the list missing), fetch again with a narrower request (the second half, a filter, a smaller page size) until
  the totals match.
- Compare the number of products read with the count the listing shows. A mismatch blocks `source done`.
- Sorting by price shows the cheapest package sizes first, often sachets or samples. Read past them, or apply the
  size filter, so larger packages with a lower unit price are not hidden.

## Deep mode workers

Only in `deep` and only when the sub-agent tool is available. Workers never write to the ledger.

1. The main agent runs R1–R3 alone. Search queries are not split: two queries return overlapping results.
2. It splits the pending sources between at most 4 workers by domain, so every URL has exactly one owner:
   `source add <domain> --owner A`. Aggregators and marketplaces stay with the main agent.
3. Each worker gets the brief in [the shop worker brief](references/shop-worker.md), filled with its domains, the
   family list, the terminology map, the market and its shard path `$TMPDIR/price-research-<run-id>/worker-<label>.jsonl`.
4. After a worker ends, import its shard: `price_ledger.py import "$LEDGER" <shard>`. The import is atomic and skips
   URLs already in the ledger. Domains a worker reports outside its list become new sources for the next turn.
5. The main agent opens the candidate pages (steps 7–12) and runs R5 itself.

## Variant price sweep

A product page shows the price of its default variant only. Other flavors, colors or sizes often cost less, and the
static HTML that page fetch reads does not show their prices. On every candidate page with a variant selector
(flavor, color, size, package):

- List every option of the selector. Read each option's price and stock: select it in the isolated browser, or
  request the shop's own public variant URL or variant refresh endpoint the page itself calls when an option is
  chosen (for example the PrestaShop `?controller=product&id_product=<id>&group[<g>]=<value>&ajax=1&action=refresh`
  POST, a `?variant=` or `?selected_size=` link, or embedded variant JSON). Use only what an anonymous visitor's
  page requests; never go past the cart.
- Add one ledger row per option, with a URL that identifies the option (variant parameter or attribute ID), and
  record its own price, stock and evidence.
- When options cannot be read (no browser, no public variant data), keep the default-variant row and add
  `--field variants_unchecked="<option list>"`; the row may be confirmed, but the report states that other
  options were not priced.
- Delegated workers do the same for the product pages they open, or list the option names in the shard so the main
  agent can price them.

## Checkpoint flow

Track checkpoints CP0 (scope locked) to CP7 (output audit) with
[the checkpoint checklist](references/checkpoints.md): copy it at the start of the run and tick each box only after
its step is done. Do not start a checkpoint while an earlier box is unchecked.

## Evidence classes

- **Confirmed:** the current page or a safe cart check confirms price and purchaseability. Report the direct offer
  link, exact item price, normalized price, stock or purchase evidence, delivery impact and the verified coupon result.
- **Unconfirmed:** comparison sites such as Ceneo, marketplace listings without current proof, snippets, cached pages,
  inaccessible pages, or prices without stock proof. Report the source link, displayed or indexed price, check date,
  why it is unverified, and what the user must check.

## Calculations

- `price per kg = item price / kilograms`. Record the net quantity with its printed unit (`quantity_value=700`,
  `quantity_unit=g`); the ledger tool converts to kg, l, pcs or m and blocks a unit ranking that mixes kg and l.
- Promotions: `unit = total paid for the packs the promotion needs / (packs × quantity)`; see `Promotions`. Never
  type a bundle total into `item_price`.
- `effective = final_price`, or `(coupon_price or item_price) + delivery cost`. It is the headline when the user
  wants the cheapest purchase, because a cheap item with expensive delivery is not the cheapest purchase.
- For bundles, divide by total net quantity.
- Use net quantity, not serving count, scoop count, package count or marketing claims.
- Never assume a larger package is preferred. Compare all discovered package sizes before ranking.
- Do not compare unlike formulations as equivalent. Report product price per unit separately from price per active
  ingredient when composition data supports it.

## Quality checks for products

- Inspect the evidence relevant to the category: composition, specifications, certifications, compatibility,
  condition, expiry, authenticity, seller and fulfillment.
- Compare like with like. Separate pure products, blends, formulas, bundles, used or refurbished items, and variants
  with materially different specifications.
- Flag additives, missing specifications, unusually low active-content percentage, short expiry, questionable seller or
  fulfillment, and claims supported only by marketing copy.
- Do not call a product high quality based only on brand claims. Prefer label and specification data from the
  current product page.

**Domain example, protein products:** treat WPC, whey concentrate, whey protein, pure whey, blends and formulas as
discovery candidates, not automatic classifications. Inspect ingredients, category, nutrition table and protein
source. Classify pure concentrate, blend, formula with additives, near-match or non-match. Report protein per 100 g
when available. Flag WPI or WPH, collagen, creatine, amino acids, maltodextrin, sugar and fillers. Report price per kg
of product separately from price per kg of protein.

## Browser and privacy

- Use an isolated browser session only, never the user's real profile or saved login state.
- Cookies of the isolated session may support normal navigation but do not guarantee access.
- Do not extract, print, transmit or request browser cookies, tokens, passwords or saved logins.
- On a CAPTCHA, ask the user to solve it in the visible browser window and resume after it. The user solves it;
  the agent never does, scripts it or uses a solving service.
- Do not go past reversible cart inspection. Close browser sessions after the research.

## Output decision

- **Template:** the report page layout is fixed in [the report renderer](tools/render_report.py): a compact
  headline card (photo, price per unit, what you pay, promotion chips; long evidence folded), the next two offers as
  cards, ranking tabs per metric with one or two lines per row (photo, title, chips, seller, metric, what you pay,
  gap) and a details row for delivery, stock, codes and source, unconfirmed candidates with folded reasons, rejected
  rows and the method section with ledger counts and the counted conditions. Photos open enlarged on click; on
  phones the ranking rows become cards. Keep long text in fields the details row shows, not in `title`.
- **Output format:** an HTML report page published on claude.ai with the Artifact tool, plus a short Markdown summary
  in the chat. Without the Artifact tool: the HTML file path and the Markdown tables below. A file (Markdown, CSV
  or the ledger JSON) only when the user asks for one.
- **Generator:** [the report renderer](tools/render_report.py) builds the page from the audited ledger only, never
  from prose notes. [The ledger tool](tools/price_ledger.py) is the working store, auditor and ranker; its JSON file
  lives in `$TMPDIR`.
- **Design is fixed in the renderer.** A run never writes, edits or restyles the report HTML or CSS and does not
  load design guidance; it fills the ledger and runs the renderer. A layout problem is fixed once in
  `tools/render_report.py` and its tests in the toolkit repository, then reinstalled.

## Error handling and missing data

- **Required input missing:** ask in the interview step and wait. Never research a guessed product or market.
- **`HTTP 429`:** request-rate or anti-bot block. Mark the row `inaccessible` with this reason.
- **CAPTCHA or DataDome:** automated verification. Ask the user to solve it in the visible browser window and
  continue after it. If the user cannot, mark the row `inaccessible` (or the source `blocked`); never bypass.
- **Stale or indexed result only:** not current proof. Mark `unconfirmed`.
- **Out of stock or variant not selectable:** keep the row as `unconfirmed` with the exact reason.
- **Audit fails:** do not rank. Process the listed rows and audit again.
- **No confirmed offer:** do not claim a cheapest offer. Report the unconfirmed table and what the user must check.
- **Ledger tool fails:** report the error line. Do not continue from memory.
- **Shop search blocked:** `source block` with the reason; its offers seen on aggregators stay `unconfirmed`.
- **Worker shard rejected:** the import names the bad lines and writes nothing. Fix or drop those lines and import
  again; never retype the shard from memory.
- **User reports a missed offer:** add the URL, find why the rounds missed it (search engine not read in the
  browser, Shopping results skipped, missing family, unvisited source, unread page), fix that coverage gap in the
  ledger, audit and rerank.

## Expected output

### With the report page

The chat message is short; the page holds the detail:

1. The best verified offer by the headline metric: product, seller, price, unit price, delivery cost and the order
   value for free delivery, what the user pays with delivery and coupon, the coupon search result (code found or
   none), and its link. The page shows the product photo.
2. The next two offers, one line each, with the gap to the best.
3. Anything that changes the decision: a coupon condition, a free delivery threshold, a price above its 30-day low,
   unpriced variants, blocked shops.
4. The report link, and the counts: rows, confirmed, sources searched and blocked.

### Without the report page

Start with the best verified offer, then two tables, unless the user asks for another format.

#### Confirmed offers

| Offer | Match | Quantity | Item price | Unit price | Stock | Delivery (free from) | Coupon search | Link |
|---|---|---:|---:|---:|---|---|---|---|

#### Unconfirmed candidates

| Offer | Match | Displayed price | Unit price | Source/status | Why unconfirmed | Link |
|---|---|---:|---:|---|---|---|

End with a short note: price basis (item only or with delivery), check date, coupon validity and restrictions,
barriers met, important quality or variant differences, the search depth, and the ledger counts (rows, sources
searched and blocked, families, saturation rounds). Follow
[output quality](_shared/rules/output-quality.md).

## Quality checklist

- [ ] Preflight reported and the interview answered before any search.
- [ ] R1 read the search engine's Shopping and web results in the browser; the built-in web search only supplemented it.
- [ ] `audit` passed with `pending = 0` and no coverage error before `rank`.
- [ ] Every listing was read to its last page and the product counts matched.
- [ ] Every cheapest claim rests on a `confirmed` row with URL and check date.
- [ ] Every confirmed row has its checkout facts: delivery cost, free delivery threshold, coupon sweep, photo.
- [ ] R6 ran on the leaders: codes tested, multipacks and 30-day low checked; the top 3 rechecked before the report.
- [ ] Quantities carry `quantity_unit`; no unit ranking mixes kg and l.
- [ ] For `in-store`: every nearby chain's own leaflet list and app promotions were read (R2b), not only aggregators.
- [ ] Every multi-buy or app/card promotion carries `promo` and `promo_requires`; app and card prices are ranked and
      marked, membership prices are shown as not counted.
- [ ] The report page was rendered from the audited ledger and published, or its file path given.
- [ ] Every ledger row appears in the output or is rejected with evidence.
- [ ] Unconfirmed prices are never presented as guaranteed.
- [ ] The price basis (item, delivered, unit) is stated for every ranking.
- [ ] No consequential action was taken and no access control was bypassed.
