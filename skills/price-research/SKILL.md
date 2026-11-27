---
name: price-research
description: Finds the cheapest current offers for any product in Polish online shops and chains' promotional flyers (gazetki) with a local agent farm, compares them per kg, litre, piece or item, and shows the run live on a claude.ai dashboard. Use when the user asks to find the cheapest offer for a product, compare prices or verify shopping deals.
version: 2.6.0
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
---

# Price Research

Search for a product with the local agent farm, show the run live on a claude.ai dashboard, and report the cheapest
offers. The farm does the browsing and the arithmetic itself; you only start it, relay its progress and report.

## Purpose and scope

- **Purpose:** the cheapest current offers for one product, compared per unit the user pays for.
- **In scope:** Google Shopping and Google's ordinary web results in the user's Chrome, shop product pages, the current
  promotional flyers of chains (Biedronka, Lidl, Netto, Kaufland and others, via blix.pl), pack sizes and multipacks, product form
  (stick or spray, capsules or powder), promotions and coupons the shop states, a live dashboard and a short report.
- **Out of scope:** placing orders, paying, signing in, solving CAPTCHA for the user, bypassing access controls.
- **Not yet in the farm:** delivery for shops that do not state it in their structured data (those offers say
  "dostawa nie wliczona"), switching variants on a page, the regular in-store price of a flyer promotion that
  prints none. When the user needs those, run the [thorough ledger procedure](references/ledger-procedure.md).

## How the farm works

The farm is [server.py](tools/farm/server.py) with its team in [agents.py](tools/farm/agents.py):

| Agent | Name | Does |
|---|---|---|
| Brain (orchestrator) | Rabacik | Reads the phrase, picks the unit, hands out shops |
| Scout | Zenek Lornetka | One Google Shopping search in Chrome ([browser.py](tools/farm/browser.py)); drops comparison sites, duplicates and shops over the limit |
| Web scout | Wiesia Wyszukiwarka | Two Google web searches ("<product> sklep", "<product> cena") for shops Google Shopping does not list; drops articles, forums, encyclopedias, comparison sites and listing pages, has the analyst judge the rest by title and snippet, keeps a price from the snippet as the card price; adds at most a third of the shop limit (at least 3) on top of it |
| Flyer scout | Gosia Gazetka | Searches the chains' current flyers on blix.pl ([flyers.py](tools/farm/flyers.py)) for the phrase, then for its first word when the phrase finds fewer than 6 pages; reads at most 10 pages (3 per chain) and has Claude Haiku read each page's picture: name, price, regular price, size, promotion mechanic, condition ("przy zakupie 2 szt.", "z kartą"), net or gross. An offer with a printed gross price and size goes to the analysts like a shop page, in store and without delivery, with the flyer's dates; a promotion without a printed price or size ("drugi 50% taniej" on a whole brand), or with a net price only, is a lead, never a guessed price. Runs alongside the shops; `--no-flyers` turns it off |
| Analyst | Ewa Liczydło, Marek Procent | One Claude Haiku call per search ([llm.py](tools/farm/llm.py)) judges every card (right product, pack count, size, unit) and sets the product profile: every metric the product comes in, best first (pouches: kg, then pieces); then prices each offer in all of them with [math_engine.py](tools/farm/math_engine.py) |
| Extractors | Ola Wiertło, Kuba Kilof, Iga Łopatka | Read shops in parallel: a plain download first ([http_page.py](tools/farm/http_page.py)), Chrome only when that is blocked or the page needs scripts; then the product's structured data and the shop's stated unit price ([live.py](tools/farm/live.py)); a page without a structured price or size goes to the reader |
| Reader | Zofia Szkiełko | On the brain's order finds facts in a page's text: the price and pack size a page lacks in its structured data and, with a confirmed brief, every priced offer's checks (only whey, no plant protein) and measure (protein per 100 g). An offer whose page contradicts a check is dropped; one whose page says nothing stays unconfirmed and cannot win. Claude Haiku reads short excerpts of a few pages per call and quotes each value ([reader.py](tools/farm/reader.py)); the code keeps a value only when its quote is on the page and the price matches the Google card within 2% |
| Reviewer | Piotr Lupa | Reads each product model's rating once: Google's (gathered from many sites) and the shop's own; in full mode also searches tests, forums and reviews of the five cheapest models and has Haiku sum them up |
| Judge | Anna Młotek | Keeps one ranking in the profile's first metric (switching to another only when fewer than half as many offers can be measured in it) and the leader; when the user asks for good reviews ("dobre opinie"), only offers rated 4.3+ with 10+ reviews can lead |

Every agent counts the tasks it was given and has done, and keeps its last orders with their details; the dashboard
shows the counter on each card, and a click opens the orders. The dashboard also shows a funnel of offers and, folded,
the full statistics: rejections by reason, pages, CAPTCHAs, the reader's results, model cost per agent and time per
phase.

Pages are cached for 12 hours in `~/.claude/price-research/dealhunter_local.db`, so a repeated search is fast.
Settings the user gives once (memberships such as `allegro-smart`, shop limit, team size, the dashboard URL) live in
`~/.claude/price-research/settings.json`.

## Inputs

| Input | Required | Description |
|---|---|---|
| `product` | yes | What to search for, as the user wrote it (typos are fine; Google and the farm correct them). |
| `shops` | no | How many shops to check; default 15. The user may give it in the prompt ("20 sklepów"); the farm reads it from the phrase and leaves it out of the search. |
| `requirements` | no | What the user wants beyond the product name: composition ("bez roślinnych", "tylko serwatka"), a content to compare by ("licz białko na 100 g"), exclusions. They become a brief, which the user confirms before the search. |

Ask only when the product is missing, plus the start questions below. Do not run any other interview: the farm picks
the unit and filters by itself.

**Requirements beyond the product (before the start questions).** When the user's message asks for more than the
product itself, split it in two:
- **The product phrase**: what Google should search, as the user wrote it, with features that belong in a shop's
  product name (brand, WPC, size). Keep instructions out of it ("licz…", "bez…" stay in the brief).
- **The brief**: write `$OUT/brief.json` in the format of [brief.py](tools/farm/brief.py): `text` (the user's words),
  `understood` (one sentence), `checks` (each a `name` and a `what` the reader can verify on a shop page), an optional
  `measure` (an amount of something in 100 g or 100 ml, e.g. protein per 100 g, which ranks offers per kg of it) and
  `keywords` (words near the evidence on a page: "skład", "wartość odżywcza", "białko").

Judge honestly what the farm can verify: only what a shop states in its page's text, such as the ingredients, the
nutrition table, stated parameters or certificates in the description. It cannot verify taste, real quality, lab
purity, delivery times, or anything shown only in pictures; leave such wishes out of the brief, say so, and offer the
nearest checkable requirement when there is one. A content per serving is not per 100 g: ask the reader for per
100 g. Then run `python3 $FARM/brief.py $OUT/brief.json`: `BRIEF=ok` prints the summary to confirm; `BRIEF=invalid`
names the problems, so fix the brief and run it again.

Give the summary in chat, then ask for confirmation as the first question of the start questions. Question header
"Wymagania"; the question itself must stand alone, since the user may see only the dialog: "Szukam „<phrase>”.
Rozumiem: <understood>. Sprawdzę na stronach: <checks>; ranking w <zł/kg …>. Nie sprawdzę: <what is out>. Czy tak
mam szukać?" Options, in this order:
- "Tak, szukaj tak (Recommended)": start with `--brief-file $OUT/brief.json`.
- "Bez dodatkowych wymagań": search the product only, without the brief.
An answer typed under "Other" corrects the brief: change it, run `brief.py` again and ask only this question again.

**Start questions (before step 1).** Ask with one AskUserQuestion call holding up to three questions (requirements,
shops, reviews); leave out a question the user's message already answers.

Shops question, header "Sklepy" (leave it out when the phrase names a number of shops, e.g. "20 sklepów"):
- "15 sklepów (Recommended)": the default; about 1 to 2 minutes.
- "8 sklepów": faster, fewer offers.
- "25 sklepów": wider; a few minutes and more CAPTCHAs.
Pass the answer as `--domain-limit`.

Reviews question, header "Opinie", these options in this order:
- "Oceny z portali (Recommended)": Google's ratings, gathered from many sites, and shop ratings such as Allegro's;
  adds no time. Runs `--reviews basic`.
- "Pełne: + testy i fora": also searches tests, forums and reviews of the five cheapest models and has the model
  sum them up; about 1 to 2 minutes longer. Runs `--reviews full`.
- "Bez opinii": price only. Runs `--reviews none`.
A phrase that asks for good reviews ("dobre opinie") keeps that wish in the phrase; the judge then crowns only
well-rated offers whatever the depth.

## Requirements

- **Google Chrome and Node.js** on the user's Mac; the farm drives Chrome through `playwright-core` (found in the npx
  cache of the Playwright MCP server, or `~/.claude/price-research/node`).
- **Claude Code CLI** (`claude`) for the analyst's Haiku call; without it the farm falls back to rule-based filters.
- **Python 3**, standard library only.
- **Artifact and ArtifactData tools** for the claude.ai dashboard. Without them, start the local dashboard instead
  (`server.py --source google-shopping --open`) and give the user `http://127.0.0.1:8765/`.

## Procedure

Run every step; the user is waiting for the link, so give it before the search starts.

1. **Build the dashboard page.** Run, with `$FARM` the skill's `tools/farm` directory and `$OUT` your scratchpad:
   `python3 $FARM/build_page.py --out $OUT/dealhunter-live.html`. It prints `URL=` and `PUBLISH=`.
2. **Publish only when needed.** `PUBLISH=no`: reuse `URL`. `PUBLISH=yes` with `URL=-`: publish the page with the
   Artifact tool (`capabilities: {"db": {}}`, icon `gauge`). `PUBLISH=yes` with a URL: read that artifact, then
   publish the page to it with `url`. Then store it: `python3 $FARM/build_page.py --remember <url> --hash <HASH>`.
3. **Give the link now**, as a clickable link, in one line: the dashboard is live and the search is starting.
4. **Start the farm in the background**, with `$EV` a new events file in your scratchpad:
   `nohup python3 $FARM/server.py --source google-shopping --pace 0.15 --captcha watch --reviews <basic|full|none> --once "<product>" --json --events-file $EV > $OUT/farm.out 2>&1 &`, with `--domain-limit <15|8|25>` from the
   shops answer (leave it out when the phrase names a number of shops: the phrase wins), and
   `--brief-file $OUT/brief.json` when the user confirmed a brief. Google's web results are searched too;
   `--no-web` limits the run to Google Shopping, for when the user asks for that.
   Pass the product phrase as the user wrote it. Chrome opens minimized in the Dock (the Google search, and shops a plain
   download cannot read) and its window comes up only for a CAPTCHA; `--show-browser` keeps it on screen. Headless
   Chrome is not an option: Google gives it a few cards only and shops show it CAPTCHAs.
5. **Relay until the run ends.** Repeat: `python3 $FARM/relay.py $EV $OUT/snap.json --after <last seq> --wait 25`,
   then, when it printed new events, write the snapshot with ArtifactData `set` on collection `runs`, document
   `current`, `file_path` `$OUT/snap.json`, pinned with `if_version` (the first write of a new artifact has none).
   Stop after the write that shows `state=done` (or `failed`, `unsupported`). Never read the snapshot into the chat.
6. **Report.** Read the final event's `best_deal`, `picks` and `ranking` from the events file with a short script.
   Give the cheapest offer (`best_deal`) and the agent's three recommendations (`picks`, best first: chosen by one
   Sonnet call that weighs price, ratings and their number, tests and delivery, or by the balanced rule without it),
   each with its label, price, rating, link and its one-line `short` reason; quote the first one's full `why`. Then a table of the
   five cheapest offers: shop, product, amount, price, unit price, rating, link. Mark offers that carry `from_text` as read from the page's text,
   with their quotes. Mark offers that carry `price_note` as "cena zmienna": the shop showed another price than
   Google's card (shops such as erli.pl show visitors different prices), so the card's price is used; quote the note. With a brief, the ranking is in the brief's unit (`unit_label`, e.g. zł/kg białka); each row's
   `brief` says whether the reader confirmed every check (`verified`), the measure and the quotes. Say how many offers
   the brief dropped (`metrics.brief_failed`) and which offers stay unconfirmed: they cannot win. Quote the evidence
   for the cheapest offer. Mention when the cheapest offer came from Google's web results (`source: web`), not
   Google Shopping. For an offer from a flyer (`source: flyer`), say it is in the chain's shop, not online, give the
   flyer's dates (`flyer.valid_from`–`flyer.valid_to`) and its condition (`flyer.condition`, `flyer.card`), and say
   that the price holds only while the flyer runs. List the flyer leads (`flyer_leads`) in a short separate list:
   chain, product, promotion, dates and why there is no unit price; never invent their price. Say plainly that delivery is not
   included yet and which offers tie, and mention what the farm dropped only if the user asks.

## CAPTCHA

The farm runs with `--captcha watch`. When Google or a shop asks for a CAPTCHA, the farm brings Chrome's window up
with the test, the dashboard turns red (a red bottom bar, the waiting agent shaking red) and asks the user to solve
it on the Mac, and the farm notices by itself when the page opens without the test and carries on. It waits up to 5
minutes per test; a shop still blocked after that is skipped for the rest of the run, and a blocked Google ends the
run `failed`. Tell the user in chat too, in one line, when the dashboard shows a CAPTCHA. Never solve or bypass a
CAPTCHA, and never disguise the browser to avoid one.

A ban page is not a CAPTCHA: "Zostałeś zablokowany" (DataDome, e.g. on Allegro), "you have been blocked" or "Access
Denied" has no test to solve. The farm skips that shop for the rest of the run without showing Chrome's window and
counts it under "sklep zablokował farmę". The ban sits on the IP, usually for some hours; tell the user in one line
which shop banned the farm, and do not retry it in the same session. To avoid bans, the farm opens at most one page
per shop at a time, 2.5 s apart.

## Output

- The dashboard link (step 3) and the report table (step 6), in the user's language.
- Every price is the shop's own page price; sizes come from the shop's page first (stated unit price, size field),
  then the shop's product name, then the Google card when its price matches the page.
- Mark the ranking as without delivery until the farm counts delivery.

## Error handling

| Situation | Action |
|---|---|
| `browser.py` cannot find `playwright-core` or Chrome | Tell the user the exact message; do not install anything without asking |
| The analyst's model is unavailable | The farm continues with rules; mention that filtering may be looser |
| `relay.py` prints no new events for two rounds | Check `$OUT/farm.out` for a traceback and report it |
| ArtifactData write rejected for a version | Read the document, then write again with the version it shows |
| The user needs delivery, coupons, leaflets or a full audit | Use the [thorough ledger procedure](references/ledger-procedure.md), with [discovery](references/discovery.md) and [verification](references/verify-worker.md) briefs |

## Quality checklist

- [ ] The dashboard link was given before the search finished.
- [ ] The run ended with `state=done` and the final snapshot was written.
- [ ] The report lists real shop links and says delivery is not included.
- [ ] No CAPTCHA was solved or bypassed by the agent.
- [ ] Requirements beyond the product were confirmed by the user as a brief before the search, and the
      report says which offers the brief dropped or left unconfirmed.
