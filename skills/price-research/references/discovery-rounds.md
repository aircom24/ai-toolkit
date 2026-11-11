# Discovery rounds

Read this file at step 5 of `SKILL.md`. Sections named in backticks (`Promotions`, `Checkout facts`,
`Reading listings completely`, `Variant price sweep`) are in `SKILL.md`.

Run the rounds in order. Each round feeds the ledger; later rounds use what earlier rounds found.

- **R1 — Search engines first, in the browser.** Register the engine with `source add google.pl --kind search`.
  In the isolated browser, with the market's language and country (`hl=pl&gl=pl`):
  1. **Shopping results** (`https://www.google.pl/search?q=<query>&udm=28&hl=pl&gl=pl`) for the exact model or
     product name, its EAN or GTIN when known, and the main terminology-map terms. Read every offer card: title,
     price, shop, delivery cost. Add each offer's shop URL to the ledger (open the card when the shop link is not in
     the list). Every shop and marketplace in the cards becomes a source to sweep in R4.
  2. **Web results** (`https://www.google.pl/search?q=<query>&hl=pl&gl=pl`), including the sponsored product ads,
     for the same queries plus market words ("cena", "sklep", "kup").
  3. Read at least the first two pages of each result list; record them with `source done google.pl --pages N`.
  At least 8 queries in `standard`, 15 in `deep`, 3 in `quick`. The built-in web search tool may add extra query
  variants afterwards; it never replaces this round. Register aggregators and marketplaces met here with
  `source add <domain> --kind aggregator|marketplace`.
  **CAPTCHA on the search engine:** stop and ask the user to solve it in the visible browser window, then continue
  in the same session. Never solve, script or bypass it yourself. When the user cannot solve it, mark the engine
  `source block google.pl --reason "CAPTCHA, user away"` and run R1 on the next engine (`bing.com` with
  `cc=PL&setlang=pl`, then `duckduckgo.com`); the audit needs one `search` source `done`.
- **R2 — Aggregators and categories.** For each price-comparison site and specialist store category: read the
  category listing completely, once sorted by price ascending and once by popularity or default order, and once more
  per relevant size or weight filter when the listing offers one. Register every product family seen:
  `family add "<brand> <product line>"`.
- **R2b — Chain leaflets and app promotions** (`channel` `in-store` or `both`, every depth). In-store
  promotions live in leaflets and apps, not in shop search results:
  1. List the retail chains with a store near the user's town (the chains' store locators; within about 25 km).
     Chains without one are not swept; their offers stay `unconfirmed` with that reason.
  2. Read every leaflet aggregator's category for the product (for example blix.pl, gazetki.pl, gazetkowo.pl,
     tanszykoszyk.pl in Poland) to its last page, and pepper.pl or the local deal site for current threads.
  3. For each nearby chain, open the chain's own leaflet list (for example `lidl.pl/c/nasze-gazetki`,
     `biedronka.pl/pl/gazetki`, `kaufland.pl/oferta`, `aldi.pl`, `netto.pl`, `marketdino.pl`) and register it as a
     source. Read every current and upcoming leaflet (from today to the next leaflet start), including catalogues
     and the "app only" pages (Lidl Plus, Moja Biedronka, Kaufland Card, Mój Lewiatan, Moja Mrówka coupons). Lidl
     and other Schwarz leaflets expose page keywords and alt text in the flyer JSON the viewer loads; image-only
     leaflets are read from the page image. Search each leaflet for every terminology-map term, not only the
     product name.
  4. Every offer found becomes a row; its evidence is the chain's leaflet page (URL with page number), its photo is
     the product cropped from the leaflet page. Read the mechanic exactly ("drugi -50% z aplikacją", "2+1",
     "przy zakupie 3", limit, dates) into `promo`, `promo_requires`, `promo_valid`, `promo_limit`.
  5. A promotion behind an app or a free loyalty card is an offer like any other: confirm it with
     `promo_requires=app:<name>`; the ranking counts it when `scope.conditions` allows the kind and the report
     marks it. Never set it aside as "needs an app". A "second pack −70%" without a base price in the leaflet stays
     `unconfirmed` with `promo_none` saying the base price is missing.
  6. Today's date matters: a leaflet ending today on a public holiday or Sunday without trading is over; one starting
     tomorrow is current. Record both in `promo_valid`.
- **R3 — Family sweep.** For every family, find all its sellers: the aggregator product page with its full offers
  list, and one web search for the exact family name plus the market words. Add every seller URL, then
  `family done "<name>" --via "<where>"`. A family that is clearly not a match is `family skip` with a reason.
- **R4 — Shop sweep.** For every pending source (`source list "$LEDGER" --status pending`): use the shop's own search
  or category for the product and for each family it may stock, read every result page, add the URLs, then
  `source done <domain> --pages N`. Blocked shops get `source block <domain> --reason "<HTTP 403 …>"`. Shop names seen
  in aggregator offer lists without a URL are added with `source add <domain>` first.
- **R5 — Saturation.** Run new queries from terms, brands and shops found in R2–R4 (`deep`: also marketplace
  listings and outlet or sale sections). Record the round with `saturation --new-rows N`, where N counts new relevant
  rows. If N > 0, process them, sweep any new families and sources (R3–R4), and run R5 again. Stop when a round adds
  no new relevant rows.
- **R6 — Deal check on the leaders.** For the 5 best confirmed offers of every ranked metric (fewer when there are
  fewer), and in every depth:
  - **Coupons and delivery.** Already collected for every confirmed row in `Checkout facts`; for the leaders, also
    test the found public codes in the cart when safe, and note when a second item or a larger size crosses the free
    delivery threshold and changes the total, but rank only real offers.
  - **Multipacks and larger sizes.** Search the same product as a set or multipack (`"zestaw"`, `"2x"`, `"pakiet"`,
    `"bundle"`, `"multipack"`) in the leaders' shops. Add every hit to the ledger and process it like any row.
  - **Real price level.** Record `lowest_30d` from the shop's "lowest price in 30 days" note (EU Omnibus rule) or the
    aggregator's price history. A "sale" price above `lowest_30d` is flagged on the report.
  - New rows found here count for `saturation`; process them before the audit.
