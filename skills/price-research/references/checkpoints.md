# Checkpoint flow

Use this checklist during every run. Mark a box only after completing the step. Do not start the next checkpoint while
an earlier box is unchecked.

## CP0 — Scope locked

- [ ] product or category and accepted formulations;
- [ ] explicit exclusions;
- [ ] country, currency, destination;
- [ ] ranking metrics: item price, normalized price, delivered price.

**Complete when:** the interview is answered; delegated choices are recorded as the user's delegated decision.

## CP1 — Discovery frozen

Collect every candidate URL from search results, category pages, brand stores, comparison sites, marketplaces, sale and
outlet pages, bundles and exact variant links.

- [ ] Ledger row per exact URL or product ID.
- [ ] Query parameters such as `selected_size`, flavor, seller and marketplace offer ID preserved.

- [ ] R1 ran on a search engine in the browser: Shopping and web results, at least two pages each.
- [ ] Rounds for the chosen `depth` done: every source `done` or `blocked`, every family `done` or `skipped`.
- [ ] The last saturation round found no new relevant rows.

**Complete when:** `audit` reports no coverage error.

## CP2 — Variant sweep complete

For every product family, ledger every exposed package size, flavor, bundle, seller or fulfillment offer, and
selectable variant.

- [ ] Every option of every variant selector priced (`Variant price sweep`), or listed in `variants_unchecked`.

- [ ] The largest package was not treated as the only candidate.
- [ ] No small package was rejected on size alone.

**Complete when:** every discovered product family has a completed size and variant sweep.

## CP3 — URL processing complete

- [ ] Every ledger URL opened, or given an access-barrier status.
- [ ] Every row is `confirmed`, `unconfirmed`, `inaccessible` or `rejected — evidence`.

**Complete when:** `pending = 0` and `discovered URLs = ledger rows = processed rows`.

## CP4 — Evidence captured

- [ ] exact product and variant, net quantity, ingredients or specifications;
- [ ] match classification and exclusion evidence;
- [ ] item price and currency; active-content percentage when relevant;
- [ ] seller and fulfillment; stock or purchase state;
- [ ] delivery cost, free delivery threshold, timing; coupon sweep result and conditions; product photo;
- [ ] exact URL and check date.

**Complete when:** no ranking field is missing without an explicit `unknown` in the ledger.

## CP5 — Purchaseability verified

- [ ] requested variant selectable;
- [ ] current price visible;
- [ ] stock or actionable purchase state visible;
- [ ] seller identified;
- [ ] no stale-only or snippet-only proof.

**Complete when:** every row has a final evidence status. Blocked, stale, unavailable and snippet-only rows stay
visible as unconfirmed, with a reason.

## CP6 — Calculations and ranking

- [ ] item price; price per kg, litre, unit or active ingredient; delivered and effective price where delivery or a
      coupon can change the ranking.
- [ ] Ranked only after CP0–CP5; separate rankings when the metric is unspecified.

**Complete when:** the cheapest claim is backed by a `confirmed` row and no unprocessed candidate remains.

## CP7 — Output audit

- [ ] every ledger row appears in the confirmed or unconfirmed table, or as rejected with evidence;
- [ ] no URL silently omitted; counts reported for broad searches;
- [ ] item-only versus delivery-inclusive basis stated;
- [ ] check date and barriers stated.

**Complete when:** the output tables reconcile with the ledger. Otherwise do not claim "cheapest"; state that the
research is incomplete and continue in batches.
