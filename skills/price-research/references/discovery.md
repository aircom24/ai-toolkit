# Discovery guide

Stage B of `SKILL.md`. Only the main agent runs it, in the one visible browser. It fills the ledger with candidates;
it never confirms a price.

## Contents

- B1 Query map
- B2 Google Shopping and web results
- Leads
- B2b Ceneo offer lists
- B2b Leaflets and app promotions (in-store)
- B3 Saturation
- Reading listings completely

## B1 Query map

Build a terminology map from the user's wording, the category and the first results:

- canonical product attributes; synonyms, abbreviations, translations and spelling variants in the market's language;
- brand product names, formulations, bundles and blends; package sizes and counts;
- multipacks of countable items (sticks, cans, tubes, rolls): "zestaw", "2x/4x/6x <size>", "multipak", "<n> szt.";
  they are often cheaper per item than a single pack and rarely appear for single-item queries;
- near-matches and misleading labels to watch for.

Turn it into queries: the exact product name, the EAN when known, the brand line, the generic category with the key
attribute, each common package size, the multipack forms, and market words ("cena", "sklep", "promocja"). Add each with
`query add "$LEDGER" "<query>"`; it registers both the Shopping and the web search. At least 8 queries. Do not narrow
by price or size unless the user requires it; package-size queries widen discovery, they do not start it.

## B2 Google Shopping and web results

Run the queries in batches; one extractor call runs up to 6 queries itself.

1. `python3 <skill-dir>/tools/price_ledger.py query batch "$LEDGER"` prints `navigate: about:blank#pr=…` and the
   queries it holds. `browser_navigate` to that address.
2. Run `browser_run_code_unsafe` with `filename` = the absolute path of `<skill-dir>/tools/google_shopping.js`. For
   each query it opens the results page, declines the cookie banner, scrolls Shopping to the end, reads every card,
   resolves shop URLs (eight at a time; a click on the card for a few slow interstitials), strips tracking parameters
   and prints the lines to the browser console. It returns `batch`, one line per query and the import command.
3. Import: `python3 <skill-dir>/tools/price_ledger.py import-console "$LEDGER" --batch <batch> --expect <n>`. It reads
   Playwright MCP's console logs (`/tmp/playwright-mcp` by default; pass the folder named under `Events` when the tool
   result shows another), closes the queries, adds the offers and the web results' domains, and handles leads (below).
   Never retype offers from the summary.
4. Repeat from 1 until `query batch` prints "no pending queries".
5. `stopped: CAPTCHA`: import what the batch already read (the returned command), follow `CAPTCHA` in `SKILL.md`, then
   run `query batch` again; the unread queries are still pending.
6. After each import, triage the new rows: `rows "$LEDGER" --status pending` prints `id | card | domain | title`, one
   line each; `--match "spray|żel|roll-on|zestaw prezentowy"` narrows it. Read the titles and reject the clear
   non-matches in one call (`set --id a,b,c --status "rejected — evidence" --reason "<why> (title)"`); the filter only
   narrows the list, the decision is yours. Then package and start verification for the rows so far (SKILL.md C1–C2)
   and go on with the next batch: discovery and verification run side by side.
7. One marketplace offer often arrives under several URLs (an Amazon ASIN, an Allegro `offerId`, an Erli product id).
   The ledger keeps one row per offer (`product_key`) and counts the others as duplicates, so it is read once.

Web results add few offers beyond Shopping (in tests 4–8 new per query against 40–80), so they run only for the core
product names (`query add … --kind both`). The extractor's card price is stored as `search_price`, a hint for the
audit's comparison; the model reads the real price on the product page in stage C.

## Leads

A lead is a priced card the extractor could not turn into a shop address. The import closes most of them itself:
a card that matches an offer already in the ledger (same price, nearly the same words), a "… i inne ceny" product card
(it becomes a family for Ceneo), a video, and a text ad (its domain becomes a source). `lead list "$LEDGER" --pending`
shows the rest. For each: search the product on the named shop or open the card in the browser, `add` the offer URL
with `--source "lead N"`, then `lead done "$LEDGER" N --offer offer-NNNN`, or `lead done N --reason "<why>"` when the
offer is gone. The audit stays open while a lead is pending.

## B2b Ceneo offer lists

Ceneo lists every shop that sells one product, including shops Google does not show.

1. For each product family found so far (`family add "$LEDGER" "<brand> <line> <size>"`), open its Ceneo product page
   (search `ceneo.pl` for the name) and read the full offer list, every page. WebFetch often gets HTTP 403 there;
   use the browser.
2. Add each shop offer with `add --source "ceneo: <product>" --url <shop URL>` (the "Idź do sklepu" link resolves to
   the shop) and the price shown as `--title`; add `search_price` with `set --field search_price=<price>`.
3. `family done "$LEDGER" "<name>" --via "ceneo offers list, N shops"`; register Ceneo once with
   `source add ceneo.pl --kind aggregator` and `source done ceneo.pl --pages N`.

## B2b Leaflets and app promotions (in-store)

Only when `channel` is `in-store` or `both`. In-store promotions live in leaflets and apps, not in search results.

1. List the chains with a store within about 25 km of the user's town (the chains' store locators).
2. For each chain, register its leaflet page as a source: `source add "$LEDGER" <chain domain> --kind leaflet` (for
   example `lidl.pl`, `biedronka.pl`, `kaufland.pl`, `aldi.pl`, `netto.pl`, `marketdino.pl`). Read every current and
   upcoming leaflet, the catalogues and the app-only pages (Lidl Plus, Moja Biedronka, Kaufland Card). Leaflet
   aggregators (blix.pl, gazetki.pl, gazetkowo.pl) help find them; the chain's own leaflet is the evidence.
3. Search each leaflet for every term of the map. Each offer becomes a row: evidence is the leaflet page URL with the
   page number, the mechanic goes to `promo`, `promo_requires`, `promo_valid` and `promo_limit`, the photo is the
   product cropped from the leaflet page.
4. Close each chain with `source done <domain> --pages N --note "<dates>: <what was found>"`, or
   `--note "<dates>: none"` when no leaflet has the product. The dashboard shows the note.
5. A promotion behind an app or a free card is an offer like any other: confirm it with `promo_requires=app:<name>`.
   A "second pack −70%" without a base price in the leaflet stays `unconfirmed` with `promo_none`.
6. A leaflet that ends today on a Sunday without trading is over; one that starts tomorrow is current.

## B3 Saturation

After B2 and B2b, read the titles of the new rows (`import-console` prints them) and the Ceneo lists for terms, brands,
sizes and shops the map did not have. Add them as queries and run B2 for them. Record each round:
`saturation "$LEDGER" --new-rows N --note "<queries added>"`, where N counts new relevant rows. Stop when a round adds
none. Then mark B3 done.

## Reading listings completely

A missed page is a missed offer. On every listing (Ceneo offers, a shop category, a leaflet):

- Read every page to the last; record the count in `source done --pages`.
- Page fetch tools may summarize long pages. Ask for a complete list of every product with name, size, price and URL;
  when the answer looks cut (fewer items than the listing's count), fetch again with a narrower request, or use the
  browser, until the totals match.
- Sorting by price shows sachets and samples first; read past them so larger packages with a lower unit price are not
  hidden.
