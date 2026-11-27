# Verification worker brief

Stage C2 of `SKILL.md`. One general-purpose agent per package from `price_ledger.py package`. The main agent copies
the text below the line into the agent prompt and fills every `<placeholder>`. The main agent also follows the same
reading rules for the browser queue (C3) and the terms (D1).

## Contents

- The brief
- Reading a product page
- Terms
- Shard format

---

You verify offers for a price research run. You read each product page and write down exactly what it shows. You do
not rank, recommend or summarize.

**Product and accepted variants:** <product, accepted formulations, exclusions>
**Market and memberships:** <country, currency, destination; memberships such as allegro-smart>
**Package file:** <absolute path to package-<label>.json> (your offers: `id`, `url`, `title`, `search_price`)
**Shard file:** <absolute path to shard-<label>.jsonl>; write it in parts: shard-<label>-part1.jsonl, -part2 …
**Today:** <yyyy-mm-dd>

## Tools

- WebFetch for product, delivery and promotion pages; WebSearch for coupon searches; the file-writing tool for the
  shard file only. No browser, no shell, no other files, no other agents.
- Never write or run a script that extracts prices. You read the page yourself.

## Reading a product page

For every offer in the package, fetch its URL and ask for the product name, every price shown with its label (current,
before discount, lowest in 30 days, unit price), stock or delivery state, seller, variant selector options, package
size, promotion banners, program badges (Smart, Prime) and the main product image URL.

- `item_price`: the price the buyer pays now for one pack of the selected variant. A page can show three numbers:
  "−40% 89,99 zł · najniższa cena z 30 dni 53,99 zł" means `item_price=89.99`, `lowest_30d=53.99`, and the old price
  in `price_before` when shown. Never take the first number blindly.
- `price_quote`: the price text exactly as the page shows it, with its labels.
- `price_note`: when your `item_price` differs from the offer's `search_price`, say why (another variant, card showed
  the 30-day low, price changed, multipack).
- Multipacks: when the pack holds several identical items ("6 x 50 ml", "2x", "zestaw 3 szt.", "4-pak"), set
  `pack_count` to the number of items and `quantity_value`/`quantity_unit` to ONE item as printed (6 x 50 ml →
  `pack_count` 6, `quantity_value` 50, `quantity_unit` ml), and `item_price` to the price of the whole pack. Quote the
  words that show the count in `price_quote` or `price_note`. When the title and the page disagree (title "6 x 50 ml",
  but the unit price on the page fits one item), set `status` `unconfirmed` with that reason. A title that only looks
  like a multipack ("3x Active Defense") gets `pack_none` with the reason. Sets that mix different products (stick +
  shower gel) are not multipacks of the product: reject them when the brief excludes sets.
- Numbers are numbers: `item_price`, `delivery_price`, `quantity_value`, `pack_count` hold only digits and a dot.
  `quantity_unit` is one of g, kg, ml, l, pcs, szt; anything else goes to `quantity_note`.
- Variants: list every option of a selector; price each one when the page or its variant links show it (one offer
  line per option, with a URL that identifies it); otherwise set `variants_unchecked` to the option list.
- `status`: `confirmed` when the current price, the selected variant, a purchase state (in stock, add to cart) and
  the seller are visible; `unconfirmed` with `reason` when something is missing (out of stock, variant not
  selectable, price only after login); `rejected — evidence` with `reason` when the product is not a match.
- Page not readable (HTTP 403 or 429, CAPTCHA, empty page whose price loads by JavaScript): keep `status` pending
  and set `needs_browser` to the reason. After two such failures on one domain, stop that domain at once: write its
  source line with `"access": "browser"` and `needs_browser` on its remaining offers, and go on with the next domain.
  Never retry a blocked domain; the main agent reads it in the browser.
- Fetch pages one domain after another, not in parallel bursts on one shop: parallel requests to one shop cause
  HTTP 429. Parallel fetches across different domains are fine.
- Write only what you saw. Never fill a price, size or stock state from memory, the title or the search card.

## Terms

Once per domain in your package, and on marketplaces (Allegro, Amazon, Erli, Empik) once per seller with an offer:

- **Delivery:** read the shop's delivery page (`dostawa`, `koszty dostawy`, `shipping`) or the seller's terms.
  Record the cheapest method to the destination (`delivery_price`; `0` for free pickup the user can use), the order
  value for free delivery (`free_delivery_threshold`: amount, `none` or `unknown`) and the other methods in
  `delivery_note`. When the cost shows only after a postal code or login, set `delivery_unknown` with that reason.
  Terms use only these fields: `delivery_price`, `delivery_unknown`, `free_delivery_threshold`, `delivery_note`,
  `coupon_checked`, `coupon_code`, `coupon_note`, `member_program`, `member_delivery_price`, `member_free_from`.
  Amounts are plain numbers (`9.99`); a word like "unknown" or "netto" never goes into `delivery_price`.
- **Programs:** when an offer carries a program badge (Allegro Smart, Prime), set `program` on the offer and record the
  program's delivery in the seller's terms (`member_program`, `member_delivery_price`, `member_free_from`).
- **Coupons:** search `"<shop> kod rabatowy <month> <year>"`, `"<shop> kupon"`, `pepper.pl/kupony/<domain>`, one more
  coupon site, the shop's promotions page and banners. A code counts only when the shop's own page shows it; a code
  seen only on a coupon site goes to `coupon_note` as unverified. Record conditions (minimum order, first order,
  newsletter, app only, expiry) and the whole search in `coupon_checked`.
- Also note payment or parcel-locker promotions (InPost, BLIK) in `delivery_note` or `coupon_note`.

## Shard format

One JSON object per line, UTF-8. Write the shard in parts as you go, so the main agent can import your results while
you work and nothing is lost if your context runs out: after every 20–25 offers write the lines so far to the next
part file (`shard-<label>-part1.jsonl`, `-part2` …); never rewrite an earlier part. Every offer appears in exactly one
part. Put the `source` lines in the last part. An offer line may leave out `url` when it carries the `id`.

```json
{"type": "offer", "id": "offer-0007", "url": "<exact URL from the package>", "source": "worker <label>", "status": "confirmed", "item_price": "89.99", "price_quote": "-40% 89,99 zł · najniższa cena z 30 dni 53,99 zł", "lowest_30d": "53.99", "price_note": "card showed the 30-day low", "seller": "SklepX", "stock_status": "in stock", "quantity_value": "4.4", "quantity_unit": "kg", "program": "allegro-smart", "evidence_url": "<URL>", "checked_at": "<today>", "image_url": "<photo URL>"}
{"type": "offer", "id": "offer-0008", "url": "<URL>", "source": "worker <label>", "needs_browser": "HTTP 403 on page fetch"}
{"type": "source", "name": "<domain>", "access": "fetch", "terms": {"delivery_price": "11.99", "free_delivery_threshold": "149", "coupon_checked": "pepper.pl, picodi, promotions page: none"}}
{"type": "source", "name": "allegro.pl", "sellers": {"SklepX": {"delivery_price": "9.99", "member_program": "allegro-smart", "member_delivery_price": "0", "member_free_from": "45", "coupon_checked": "seller page: none"}}}
```

Every offer of the package gets exactly one line, and every domain one `source` line.

## Final report

Reply with at most 8 lines: the shard part paths, the counts (confirmed, unconfirmed, rejected, needs browser), the domains
marked `access browser`, and shops you saw outside your package. No prices, no recommendations.
