# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the toolkit as a whole uses
[Semantic Versioning](https://semver.org/).

## How to record changes

- Add each change under `## [Unreleased]`, in the section that fits: `Added`, `Changed`, `Deprecated`,
  `Removed`, `Fixed` or `Security`.
- Write one line per change, from the user's point of view. Name the component it affects.
- When releasing, rename `[Unreleased]` to `[x.y.z] - YYYY-MM-DD` and start a new empty `[Unreleased]` section.
- Skills carry their own `version` in `SKILL.md`. Mention the skill and its new version in the entry.

## [Unreleased]

### Added

- `rules-review` 0.1.0: a new skill, run only as `/rules-review`. It reviews a change against its own rule
  catalog (`.rule` files split by level, area and technology): a script selects the rules the diff triggers, each
  rule gets PASS, FAIL or N/A with evidence, full mode adds an architecture pass across all paths of the change,
  and every FAIL is verified before the Polish report. Each finding is a card with the code path before and the
  fix after, every claim pointing at a marked line of the quoted code. Starts with five rules: ARCH-INT-001,
  ARCH-LAY-002, ARCH-MSG-003, DES-ERR-004 and LOG-002.
- `bug-analysis` 0.1.0: a new skill. From a Jira or GitLab ticket link it finds the root cause of a bug and
  answers in short, plain Polish: summary, business impact, cause, evidence, related tickets from the same
  project and a proposed fix. It does not implement the fix or comment in the ticket.
- `price-research` 2.6.0: a new farm agent, Gosia Gazetka, checks the chains' current promotional flyers
  (Biedronka, Lidl, Netto, Kaufland and more, via blix.pl). Claude Haiku reads the price, size, promotion and its
  condition from each flyer page's picture. Offers with a printed price and size join the ranking as in-store offers
  without delivery and with the flyer's dates. Promotions without a printed price ("drugi 50% taniej") are shown as
  leads on the dashboard and in the report. `--no-flyers` turns the agent off.
- `drawer-organizer` 0.2.0: `gridfinity_plan.py render3d` writes an interactive 3D page of the plan: tool models in
  their bins, hover descriptions, hiding tools and bins, panning and zooming, and moving a tool to another bin or
  pile with the checks re-run live; the changed plan can be copied back as JSON.
- `drawer-organizer` 0.2.0: `check --layout` prints each bin's floor arrangement and piles, and bins the user
  keeps can be marked `existing` (drawn, not printed).

### Changed

- `price-research` 2.5.1: the brain is now called Rabacik. When `~/.claude/price-research/brain.jpg` exists, the
  dashboard shows that portrait framed under the name instead of the brain in a jar (inlined when the page is built,
  never stored in the repository), and every agent's synapse is a bundle of circuit traces from the frame to its card.
- `drawer-organizer` 0.2.0: the plan check now tests that floor tools really lie side by side (not only their
  total area), limits piles to 3 tools, rejects a tool resting on one with under half its footprint and warns on
  tall narrow piles; SKILL.md requires three verification passes before publishing.

### Fixed

- `price-research` 2.5.2: a shop's ban page ("Zostałeś zablokowany", DataDome's IP block) is no longer taken for
  a CAPTCHA or a page without a price: the farm skips that shop for the rest of the run without showing Chrome's
  window and reports it as "sklep zablokował farmę". To avoid such bans, the extractors now open at most one page per
  shop at a time, 2.5 s apart.
- `price-research` 2.5.1: Chrome's window no longer pops up during a search. Every new tab restored the minimized
  window, so the browser worker now opens a pool of six tabs once and reuses them (busy commands wait for a free
  tab); Chrome starts once per search instead of again for the web results and the shop pages.
- `price-research` 2.5.1: only a CAPTCHA the user can see on screen counts: invisible reCAPTCHA frames that shops
  embed for login and newsletter forms no longer open Chrome's window. A shown CAPTCHA tab is watched without
  reloading it, and once it is solved the tab closes and the window goes back to the Dock.
- `price-research`: a shop count of three digits in the phrase ("100 sklepów") is read as the limit (capped at
  40) instead of being searched on Google with the default of 15 shops.
- `price-research`: a shop page that sells one product in several sizes at several prices no longer gets the
  Google card's size pinned to its cheapest price (bulk.com showed 450 g for 119 zł as 119 zł/kg). Each offer's size
  is read from its name, address or SKU matched against the sizes the page lists, and every size becomes its own
  variant; when the offers do not say their size, the shop is skipped.
- `price-research`: the analyst first lists the features the user named in the phrase (type such as WPI, brand,
  model, colour, flavour, size, form, purpose), and every one must match. "WPI" is only an isolate, not WPC or a blend,
  and "biały" is only white. When a title does not show a named feature, the offer is rejected. Leniency for other
  flavours, colours and sizes applies only to features the user did not name. Before this, a WPI search ranked WPC
  first and a white JBL search ranked blue first.

### Added

- `price-research` (2.5.0): the farm also searches Google's ordinary web results, for shops that Google Shopping does
  not list. A new agent, the web scout (Wiesia Wyszukiwarka), runs two searches, drops articles, forums,
  encyclopedias, comparison sites and listing pages, and has the analyst judge the rest. These shops get their own
  allowance on top of the shop limit (a third of it, at least 3), and their prices are still read from the shop's
  page. The dashboard marks such offers "z wyników Google" and counts links, priced offers and the leader per source.
  `--no-web` turns it off.
- `price-research` (2.4.0): requirements beyond the product ("licz białko na 100 g, bez roślinnych") become a brief.
  The skill shows how it understood them, what the farm can and cannot verify on shop pages, and asks for
  confirmation before the search. `brief.py` checks the brief and prints that summary. The search phrase stays clean.
- `price-research` (2.4.0): with a confirmed brief (`--brief-file`), the analyst drops cards whose titles clearly
  contradict it. The reader checks every priced offer's page text against each requirement and reads the measure,
  each answer with a quote checked against the page. An offer whose page contradicts a requirement is dropped; one
  whose page says nothing stays "niepotwierdzone" and cannot win. With a measure, the ranking is per kg of it
  (zł/kg białka). The dashboard shows the requirements, a mark on every offer and their statistics.
- `price-research` (2.3.0): a new farm agent, the reader (Zofia Szkiełko), takes shop pages that give no price or
  pack size in their structured data. Before, those offers were dropped. The brain gives her an order (what to find
  and the rules), Claude Haiku looks in short excerpts of the page text, a few pages per call, and quotes what it
  finds. The code accepts a value only when its quote is really on the page, the value is in the quote and the price
  agrees with the Google card within 2%. Such offers are marked "z tekstu" in the ranking, with the quotes.
- `price-research` (2.3.0): full run statistics on the dashboard. A funnel (Google cards, after filters, pages read,
  offers priced, prices in the ranking) is always shown. "Pełna statystyka" adds rejections by reason, pages (plain
  download, Chrome, cache), CAPTCHAs shown, solved and skipped, the reader's results, model calls, tokens and cost
  per agent, and time per phase.
- `price-research` (2.3.0): every agent card shows tasks done out of tasks given. Clicking the counter (or
  "zlecenia" on the brain) opens a drawer with the orders the agent got and their details: the shop and card for an
  extractor, the variants for an analyst, the full task for the reader.
- `price-research`: the farm checks 15 shops by default instead of 8. The skill asks how many shops to check (8, 15
  or 25) together with the reviews question. A number in the phrase ("20 sklepów") sets it directly: the farm reads it
  and leaves it out of the search, on the local dashboard too.
- `price-research`: the cheapest offer and the three recommendations show a photo of the product. The photo is
  taken from the shop's structured data, never the shop's logo, and embedded as a small JPEG made with macOS `sips`,
  because claude.ai pages cannot load other sites' images. Every opened section has a "Zwiń" button at its bottom.
- `drawer-organizer` 0.1.0: new skill that plans a Gridfinity drawer from tool photos. It recognizes the tools,
  asks about unclear items, unsure sizes, stacking and tools too big for the drawer, groups the tools into bins of
  whole Gridfinity units, checks the plan with `tools/gridfinity_plan.py` (grid, overlap, drawer height, fit and
  stacking, with warnings for too little grab room or headroom) and publishes a claude.ai report with a top view of the drawer, the tool list and the bins to print.
- `price-research`: the agent gives three recommendations instead of one. Each has a label ("Najlepszy wybór",
  "Tańsza alternatywa", "Wyższa półka"), a one-line summary and a full justification, in one Sonnet call. The fallback
  rule picks the three best-balanced different models. On the dashboard each recommendation is folded to one line and
  opens to the full justification, price, delivery, ratings and link. The cheapest offer's card shows the price and
  the amount paid, with its other details under "Szczegóły oferty".
- `price-research`: a shop's CAPTCHA no longer drops the shop. With `--captcha watch` (the skill's default) the farm
  opens Chrome's window with the test, waits up to 5 minutes and carries on by itself once the user has solved it,
  as it already did for Google. The dashboard turns red while it waits, with no buttons to click, since the farm
  notices the solved test by itself. This matters when the only shop that sells a model blocks the farm, as Allegro
  did for Yartu SW608.
- `price-research`: the dashboard shows two offers side by side, the cheapest and the agent's pick. The pick comes
  from one Claude Sonnet call at the end of the run, which weighs price, rating, review count, tests and delivery
  across the cheapest and the best-rated offers and explains its choice in one or two sentences. Without the model, a
  balanced rule decides: quality minus a penalty for paying more than the cheapest rated offer. This replaces "best
  rating first", which recommended a tyre at 372 zł over well-rated ones at 204 zł.
- `price-research` (2.2.0): Chrome opens minimized and its window comes up only for a CAPTCHA (`--show-browser`
  keeps it on screen; headless Chrome was tried and dropped, as Google returned 4 cards instead of about 80); delivery is read from the shop's structured data (`shippingDetails`) and counted in the price, which
  exposes Allegro bait prices (41,92 zł + 49,99 zł delivery); the analyst judges every Google card in parallel batches
  instead of only the first 80, so later cards no longer skip the brand check; the paid price is taken from a sale price
  specification, never MSRP or list price (zooart stated 2,04 zł for a 108,99 zł pack); a 0 zł delivery with a
  free-shipping threshold counts as free only from it; trap words (`saszetk`, `próbk`) no
  longer drop an offer the analyst accepted or whose word the user searched for; the claude.ai dashboard hides the
  search bar, which could not start the farm.
- `price-research` (2.1.0): the analyst sets a product profile, every metric a product comes in, best first (cat food
  pouches: kg, then pieces), in the same Haiku call that judges the cards. Each offer is priced in all its metrics,
  sizes are completed from the shop page and the Google card when they agree ('52 szt.' + 4,42 kg -> 52 × 85 g), and
  the judge ranks in the profile's first metric unless fewer than half as many offers can be measured in it. Fixes
  multipacks such as '80x85g' being dropped as "w nazwie nie ma gramatury" when the run compared per piece.
- `price-research` (0.1.0): finds the cheapest current offers for a product and ranks only offers verified as
  purchasable, using a ledger tool (`tools/price_ledger.py`) that audits every discovered URL before ranking.
  Ported from the Factory skill; it now runs a preflight and a requirements interview first instead of assuming
  the market, `audit --json` exits non-zero on errors, and rankings show the currency from the ledger scope.
- `price-research` (0.2.0): searches far wider. New `depth` input (`quick`, `standard`, `deep`); discovery runs
  in rounds (web search, aggregators and categories, per-family seller sweep, per-shop search sweep, saturation)
  with rules for reading every listing page. The ledger tool tracks sources and product families (`source`,
  `family`, `saturation`) and `audit` fails while a shop domain, family or saturation round is unchecked. `deep`
  mode can split the shop sweep by domain between worker agents, using `references/shop-worker.md`; their JSONL
  shards are merged with the atomic `import` command.
- `price-research` (0.3.0): prices every option of a variant selector (flavor, color, size) on candidate pages,
  one ledger row per option, because the default variant often hides a cheaper one; options that cannot be read are
  listed in `variants_unchecked` and reported. Worker briefs ask for the same.
- `price-research` (0.4.0): finds better deals and presents them as a page. A new discovery round R6 checks the
  leading offers for public coupon codes, delivery costs and free-delivery thresholds, multipacks and the 30-day
  lowest price (EU Omnibus), and the top 3 are rechecked before the report. The ledger tool converts quantities
  with `quantity_unit` (g, kg, ml, l, pcs …) and blocks unit rankings that mix kg and l, adds the `effective`
  (coupon plus delivery) and `active` (per unit of active ingredient) metrics, and shows each offer's gap to the
  best. New `tools/render_report.py` renders the audited ledger as an HTML report page (headline offer, ranking
  tabs per metric, unconfirmed and rejected rows, method and counts; English or Polish) that is published on
  claude.ai with the Artifact tool, with a short summary in the chat.
- `price-research` (0.5.0): every confirmed offer now carries its checkout facts, and `audit` fails without them:
  delivery cost (or the reason it is not shown), the order value for free delivery (`none`/`unknown` allowed), a
  documented discount-code sweep (`coupon_checked`: shop and brand code searches, coupon aggregators, the shop's
  promotion, newsletter and app pages, banners) and a product photo (`image_url`, or `image_unavailable`). The
  report page shows the photo (embedded from a downloaded `image_file`, real JPEG/PNG/WebP/GIF up to 400 KB only),
  "free from" thresholds and the code search result. Deep-mode workers report delivery, free-delivery threshold and
  codes per shop, and a photo URL per offer.
- `price-research` (0.6.0): discovery now starts on the search engine shoppers use, read in the isolated browser:
  Google Shopping and Google web results (`google.pl` for Poland), with Bing or DuckDuckGo as fallback. The
  built-in web search tool only supplements it, because it can run from another country and has no shopping
  results (a run missed Amazon.pl this way). `audit` fails in every depth until a `--kind search` source is
  `done`. The isolated browser is now required. On a CAPTCHA the skill asks the user to solve it in the visible
  browser window and continues; it never solves or bypasses it itself. The report page no longer crashes when the
  ledger has unconfirmed or rejected rows.
- `price-research` (0.7.0): multi-buy and conditional promotions are priced by the ledger tool from their
  mechanic (`promo`: `2+1`, `second:-50%`, `second:2.00`, `each:3@9.89`, `price:X`) with the condition in
  `promo_requires` (app, card, coupon, membership); rankings use the total paid for the packs the deal needs,
  and app and loyalty-card prices count by default (`scope.conditions`). `audit` fails when a confirmed offer
  describes such a deal without `promo` or when an offer is set aside only because it needs an app or card (a
  run left a Lidl Plus deal out of the ranking this way). New `channel` input and discovery round R2b for
  in-store promotions: nearby chains' own leaflet lists, upcoming leaflets and app coupons. The report page is
  redesigned: compact headline card, runners-up as cards, one- or two-line ranking rows with a "you pay"
  column, promotion chips and a details row for long evidence, larger photos that enlarge on click, card layout
  on phones, and each photo embedded once (a 12 MB page dropped to 3.4 MB).
- `price-research` (0.7.1): states that the report design is fixed in `tools/render_report.py`; a run never
  edits the page's HTML or CSS or loads design guidance, it only fills the ledger and runs the renderer.
- `price-research` (0.8.0): `SKILL.md` is shorter (428 lines instead of 559). The discovery rounds and the
  checkpoint checklist moved to `references/discovery-rounds.md` and `references/checkpoints.md`, linked directly
  from `SKILL.md`; the content is unchanged.
- `knowledge/skill-authoring/anthropic-skill-best-practices.md`: Anthropic's skill authoring best practices
  (frontmatter limits, conciseness, progressive disclosure, workflows, evaluations, scripts), with the source,
  the date read and where this repository enforces each point.
- `skill-builder` (0.4.0): follows Anthropic's skill authoring best practices. A new skill starts with at least
  three evaluation scenarios in `tests/evals.json`, written before the skill text; a review step checks the
  best-practices list; a final step runs each scenario in a fresh sub-agent and fixes the misses.
- `scripts/validate_structure.py` checks the machine-checkable parts of Anthropic's guidance: `name` up to 64
  characters without `anthropic` or `claude`, `description` up to 1,024 characters in the third person, no XML
  tags, a `SKILL.md` body under 500 lines, every detail file linked directly from `SKILL.md` and not linking on to
  other Markdown files, a `Contents` heading in detail files over 100 lines, and at least three complete scenarios
  in `tests/evals.json` when the file exists.
- `design-review` (0.1.0): audits an existing interface or designs a new one (web pages, data reports,
  dashboards, mobile apps, tool landing pages). It measures web pages in the isolated browser at 390, 768 and
  1366 px in light and dark (`tools/measure_page.py` prepares the snippet, the browser saves `metrics.json` and
  screenshots), turns the measurements into findings with `tools/check_metrics.py` (thresholds from the principles
  catalogue, the same problem merged across widths, judged findings added from `judged.json`, one table in severity
  order, Polish or English), adds a fresh-eyes pass by a sub-agent and applies fixes only after the user accepts
  them. Checklists per type in `references/`; evaluation scenarios in `tests/evals.json`.
- `rules/ui-design-core.md`: eleven core rules every audited or designed screen must meet.
- `knowledge/ui-design/ui-design-principles.md`: catalogue of UI design principles with stable ids and the measured
  thresholds the audit uses.
- `rules/environment-preflight.md` (0.2.0): says how a skill checks agent tools that are not in the catalog (an MCP
  browser, a sub-agent): one harmless call each, reported in the same list.
- `skill-builder` (0.4.1): the scaffold is created before the evaluation scenarios are written, because the scaffold
  tool refuses an existing skill directory.
- `skill-builder` (0.1.0): guides creation of a new skill, from scaffold to validated, installable skill.
- `skill-builder/tools/scaffold_skill.py`: deterministic skeleton generator with validation and dry-run.
- Tests for the scaffold tool.
- `tools/preflight/preflight_check.py`: shared check of tools and capabilities (PDF reader and writer, screenshot,
  display, browser, Android and iOS emulators). Installs nothing; reports what is missing and how to set it up.
- `rules/environment-preflight.md` (0.1.0): skills check their requirements first and tell the user what is missing.
- Every skill must have a `## Requirements` section; the validator checks the listed capability ids against the
  preflight catalog and requires the preflight tool as a dependency when any are listed.
- `rules/requirements-interview.md` (0.1.0): skills must ask for required input before work and never write
  placeholders such as "brak" or "nie podano" in place of a value.
- `recipe-generator` (0.6.0): generates a printable recipe or process instruction in Markdown or PDF from
  a short or long-period template, using user text or internet sources; asks when the template is unclear.
  PDF defaults to A5 with a choice of A4, A6 or Letter; every template ends with a handwritten notes section.
- `commands/`: user-invoked prompts, one Markdown file each, run as `/<name>`. Commands are not skills: they are
  installed to `~/.claude/commands/` by `scripts/install_commands.py` and removed by `scripts/uninstall_commands.py`.
  The installer keeps a manifest, detects local edits and refuses to overwrite files it did not install.
- `commands/` files are validated as single files: `name` must equal the file name, and a command must not declare
  `dependencies` or link to other files.
- `commands/jira-comment.md` (0.1.2): formats session findings as a Jira Data Center comment in wiki markup, inside one
  `text` block; adds the GitLab variant on request. Replaces the Factory command `jira-comment`. Blank lines before
  lists and around headings and `{quote}` blocks, a pre-output checklist, and a run-every-step rule were added. Readability rules for code in `{{...}}`, Q/A pairs and labeled callouts were added.
- `commands/gitlab-comment.md` (0.1.0): formats session findings as a GitLab MR or issue comment in GitLab-flavored
  Markdown. Replaces the Factory command `gitlab-comment`.
- `skill-builder` (0.3.0): creates commands as well as skills; `tools/scaffold_command.py` writes a command skeleton,
  with tests for it.
- Tests for the command installer, the command uninstaller and command validation.
- `recipe-generator/templates/`: short one-page recipe template and long-period process template (Polish labels).
- `recipe-generator/tools/check_recipe.py`: deterministic check of a generated recipe (placeholders, status, date,
  sources, Notatki, PDF page count and size), with tests in
  `tests/test_recipe_check.py`.
- `recipe-generator`: step-writing rules (one action per step), status and date rules, and scaling rules.
- `recipe-generator` (0.22.0): new `binder` template (`templates/binder.html`, `--template binder`): centered letter-spaced title, servings and times between horizontal rules, ingredients and directions split by a vertical rule, a nutrition table ("Składniki odżywcze") bottom left, the photo bottom right, and two binder holes in a 22 mm left margin.
- `recipe-generator` (0.20.0): templates renamed to `card.html` and `notebook.html`; all HTML rendering logic moved from Python into JavaScript in each template (data injection pattern). `render_card.py` reduced to: validate JSON, inject `window.RECIPE = {...}` into template, Chrome CDP PDF conversion. Templates open directly in a browser with built-in mock data for live development preview without Python.
- `recipe-generator` (0.19.1): PDF conversion now uses Chrome DevTools Protocol (`Page.printToPDF` with `displayHeaderFooter: false, preferCSSPageSize: true`) instead of `--print-to-pdf` CLI flag, removing the unwanted default Chrome date header and file-path footer from generated PDFs.
- `recipe-generator` (0.19.0): renderer and templates switched from LaTeX/PDF to HTML+CSS. Output is a self-contained `.html` file opened in a browser and printed. Two templates: `card` (Baskerville/Didot serif, right-aligned ingredients, SVG icons) and `notebook` (American Typewriter body, Snell Roundhand script title, binder rings, prose steps). No xelatex dependency.
- `recipe-generator` (0.18.0): second `notebook` template (`recipe-card-notebook.tex`) — script title (Snell Roundhand), bullet lists, Avenir Next body, letter-spaced section headings, horizontal rules. `render_card.py` gains `--template card|notebook`; the skill asks which layout to use before rendering. Notebook PDF uses a `-notatnik` filename suffix. Notebook step-splitting uses a separate budget constant calibrated for 10pt font.
- `recipe-generator` (0.17.0): template and renderer rebuilt from scratch. `[t]` alignment for all minipages; `top=20mm` geometry so title lands at ~10mm from paper top. `render_card.py` estimates step heights and splits overflow steps to a continuation block. `<<CONT>>` marker in the template handles overflow; notes always appear after content on the last page. Previous margin-fix attempts (vspace*, headheight patches) removed.
- `recipe-generator` (0.16.12): fixed header clipping — title and icons no longer appear above the top margin; added a top spacer to the document body so the header sits inside the 10 mm margin.
- `recipe-generator` (0.16.11): recipe data example updated (preparation time 3–4 h).
- `recipe-generator` (0.16.10): the sources and the status line are a footer on every page, at the bottom.
- `recipe-generator` (0.16.9): tools are set like the ingredients; a blank line after the description.
- `recipe-generator` (0.16.8): more space between the steps than between the lines of a step.
- `recipe-generator` (0.16.7): recipe data example updated (sugar 2,5–3 kg).
- `recipe-generator` (0.16.5): the optional ingredient is part of the ingredient list, in the same font.
- `recipe-generator` (0.16.4): smaller header icons and a gap between the header and the two columns.
- `recipe-generator` (0.16.3): the title and the time row share one line, with smaller icons; a gap before the closing notes.
- `recipe-generator` (0.16.2): the title is left-aligned and the time row (icons, labels, values on one line) sits on the right; new icons; numbers stay with their units; hyphenation is off in the card text.
- `recipe-generator` (0.16.1): nutrition is never generated. The nutrition section is shown only when the source or the user gives a value; the checker warns when values are given without a source.
- `recipe-generator` (0.16.0): the card follows the reference layout: an uppercase title, a time row with icons, ingredients and tools aligned to the right, the nutrition table, and the photo with numbered steps on the right. Fonts are Baskerville and Didot. The two blocks have fixed widths (36% and 58%); a block cannot break across pages, so the left block and the right block must each fit on the page.
- `recipe-generator` (0.15.0): the recipe card is rendered by `tools/render_card.py` from JSON card data. The layout (`templates/recipe-card.tex`) follows the reference card: script headings and title, a meta row with dividers, two text columns, a nutrition section, sources and handwriting notes. The Markdown templates and the pandoc layout files are removed. `check_recipe.py` checks the JSON data and the PDF. The card has icons in the meta row, and its columns have equal width: unequal widths need the `paracol` package, which is not installed.
- `recipe-generator` (0.14.0): PDF is the only deliverable; Markdown is a working file in a temporary folder. The PDF layout files moved to `templates/`. The index tool lists the recipe PDFs (title, last change) instead of Markdown files.
- `recipe-generator` (0.13.0): the long template is removed; the recipe card is the only template, and the check and index tools no longer take a template type.
- `recipe-generator` (0.12.0): one recipe card template in two columns (tools and ingredients on the left, short description and steps on the right), up to two A5 pages. The cheat sheet is removed from both templates. The Markdown stays plain; `tools/pdf_layout.lua` sets the two columns in PDF output from the "Narzędzia" and "Krótki opis" labels.
- `recipe-generator` (0.10.0): the PDF step checks `pdf-write` and `pdf-read` with the shared preflight check (`tools/preflight`), and the skill lists them in a Requirements section.
- `recipe-generator` (0.9.0): PDF output keeps each table on one page and moves a heading with the table below it (`tools/pdf_layout.lua` and `tools/pdf_layout.tex`, used with pandoc and xelatex).
- `recipe-generator` (0.7.0): the long template is shorter: each stage is one compact block, and the okresy oczekiwania,
  lista kontrolna, dziennik, historia zmian and status weryfikacji sections are removed (their content is in the
  harmonogram, the stage blocks and the sources).
- `recipe-generator` (0.6.0): asks the user about every gap and conflict before writing, and never writes notes about
  the source or a missing value into the recipe; `check_recipe.py` flags such notes.
- `recipe-generator`: recipes are written to `~/przepisy-kuchenne/` by default, and `tools/update_index.py` rebuilds
  the folder's `README.md` index after each recipe, with tests in `tests/test_update_index.py`.
- `price-research`: agent farm, Stage 1 preview, in `tools/farm/`. It is not yet used by `SKILL.md`. `server.py`
  starts a local dashboard that takes a search phrase. An orchestrator and four agents (scout, extractor, analyst,
  judge) stream every step to it as Server-Sent Events. Steps include a deduplicated URL, a cache hit, a variant
  switch, a promotion read, a unit price, a new leader and a CAPTCHA wait for the user. Pages are cached in a local
  SQLite file (`~/.claude/price-research/dealhunter_local.db`) by normalized-URL hash, so a repeat search downloads
  nothing. Prices are computed per kg, per 100 ml or per wash, including promotions (2+1, 3 for 2, second −50 %),
  coupons, free-delivery thresholds and membership delivery. Searches are capped at a set number of shops. Stage 1
  runs on sample data (`sample_offers.json`). Open-web search and automatic CAPTCHA solving appear on the dashboard
  as NOT_SUPPORTED_YET nodes. `server.py --once` runs a search without the browser. Only the Python standard
  library is used. Tests are in `tests/test_farm.py`. The dashboard is kept to five parts: the search bar, a
  shop-by-shop progress bar, the agent network (each agent shows its role), the best offer with how much you get and what
  you pay, and the ranking. It also works at phone width. Memberships (`allegro-smart`) and the shop limit come from
  `~/.claude/price-research/settings.json` instead of the search bar, and the dashboard names a membership only where it
  makes delivery free. The team works in parallel: several named extractors open shops at the same time
  (3 by default, up to 6) and several analysts price them (2 by default, up to 3), while one scout and one judge keep a
  single list of shops and a single ranking. Team sizes come from `--extractors`, `--analysts` or the settings file. A
  CAPTCHA stops only the extractor that hit it. The dashboard asks about it in a bottom sheet, and every box keeps a
  fixed size so the page does not jump. The judge heads the best-offer card as the final filter, and on wide screens analysts
  pass prices to the judge along visible links. Stage 2 (live): `--source google-shopping` searches Google Shopping in the
  user's Chrome through `browser.py` and `browser_worker.mjs` (Node with `playwright-core`; images, media and ads
  blocked), and reads each shop page's structured data. It needs no model to read pages. One Claude Haiku call per
  search, made through the Claude Code CLI on the user's account, judges every Google card for any product: whether it
  is the product searched for, its pack count and size, and the unit to compare in (kg, l, pieces or whole item). The
  rule-based filters remain as a fallback. The shop's stated unit price and size outrank Google card titles, and a
  card size is used only when the card price matches the page. The farm also handles listing pages, product forms
  (stick against spray, with typos), Google's spelling fixes, flavours with different prices and blocked shops. Delivery
  is not yet included. `relay.py` lets Claude Code mirror a run to a dashboard published on claude.ai.
- `price-research` (2.0.0): the skill now runs the agent farm. `/price-research <product>` publishes the live
  dashboard on claude.ai once and reuses its link (stored in the settings file by `tools/farm/build_page.py`). It
  gives the link at once, runs the farm on the user's Mac and relays its progress to the page. It then reports the
  cheapest offers with links. The 1.1 ledger procedure moves to `references/ledger-procedure.md` as a thorough mode
  for delivery, coupons, leaflets and full audits. Chrome's window opens only while it is needed. It opens for the Google search and
  for shops a plain download cannot read. Other shop pages are read without a browser (`tools/farm/http_page.py`),
  which takes about half a second per shop. When Google asks for a CAPTCHA, the window shows it and the farm waits up
  to 5 minutes for the user to solve it. The farm reads the shop's customer rating (stars and review count) and shows it in
  the ranking. It reads a buying quantity in the phrase ("dwie sztuki", "4 szt.", "komplet") as how many the user
  buys, not as a pack size, and shows the price for that many. Larger sets are marked as sold only whole. A new reviewer agent (Piotr) reads each product model's rating once, in parallel with
  the extractors. The rating comes from Google Shopping, which gathers reviews from many sites, and from the shop's
  own page. When the phrase asks for good reviews ("dobre opinie"), the judge crowns only offers rated 4.3 or higher
  with at least 10 reviews. The dashboard has an (i) button on every agent that explains its role. The skill asks how widely to look for reviews before it starts. "Oceny z portali" uses
  Google and shop ratings. "Pełne" also searches tests, forums and reviews of the five cheapest models and has Haiku
  sum them up. "Bez opinii" skips ratings. The result gives two picks: the cheapest offer, and a price-quality pick,
  which is the cheapest offer within 0.2 of the best quality. Quality is the rating weighted by its number of reviews,
  averaged with the tests-and-forums score. The ranking on the dashboard sorts by price or by reviews, then price. Ranking rows open the offer in a new tab. Agents are animated robots wearing their
  role's headgear: an explorer's hat for the scout, miner's helmets with a lamp for the extractors, accountant's
  visors for the analysts, a critic's beret and magnifier for the reviewer and a judge's wig for the judge. The team
  has playful names (Zenek Lornetka, Ola Wiertło, Ewa Liczydło, Piotr Lupa, Anna Młotek), and the orchestrator is
  Profesor Rabat, a brain in a jar.

### Changed

- `price-research` (1.1.0): multipacks are compared per item. New row fields `pack_count` (identical items in the
  pack, with `quantity_value` as one item) and `pack_none`, and a new `piece` metric (what one item costs with
  delivery and coupon). The audit fails when a confirmed title reads like a multipack ("6x50 ml", "2x", "3 szt.",
  "4-pak") without `pack_count`; the report shows "6 × 50 ml" and the price per item. Unit rankings no longer stop
  on mixed units: each base unit (kg, l, pcs) is ranked as its own group and the others are listed apart
  (`rank --unit-group`). Discovery adds multipack queries, and the worker brief explains how to record them.
- `price-research` (1.1.0): runs are faster without reading less. New bundled `tools/read_pages.js` reads the
  browser queue in up to 6 parallel tabs (one page per shop at a time) and returns raw text windows for the model
  to read; `mode=terms` finds and reads shop delivery pages. `queue --out --limit` writes its list interleaved by
  shop and cheapest card first, and `queue --terms` lists shops still missing delivery terms. Domains that needed
  the browser are remembered across runs (`~/.claude/price-research/domains.json`, 120 days) and skip the page-fetch
  agents. One marketplace offer reached by several URLs (Amazon ASIN, Allegro offerId, Erli id) is kept as one row
  (`product_key`). New `rows` command and `set --id a,b,…` for bulk triage. `import` takes several shard parts and
  fills `url` from `id`; worker terms with words in amount fields or unknown keys are normalized instead of breaking
  later commands. `package` defaults to 30 offers per agent and up to 8 agents, cheapest first. The procedure now
  overlaps discovery and verification, imports agent shard parts while agents run, and asks for CAPTCHAs on Google
  and Allegro at the start, while the user is still present.
- `price-research` (1.0.2): stage B is several times faster. `query batch` hands the extractor up to 6 queries, which
  it runs in one call (about 10 s per query instead of about 50 s), resolving shop links eight at a time. Web results
  run only for the core product names. The import closes leads that repeat known offers, turns "… i inne ceny"
  product cards into families, skips videos and registers text-ad domains, so leads rarely need manual work.

- `price-research` (1.0.1): the dashboard no longer depends on the model remembering to push updates. Every ledger
  command that changes the run writes the snapshot when an update is due (stage or waiting state changed, rows
  imported, or 3 minutes passed) and prints the exact ArtifactData call to make next.

- `price-research` (1.0.0): one procedure in stages A–E, with no quick or deep modes. Discovery runs only in
  the main agent's browser: Google Shopping and web results through the bundled extractor, then Ceneo offer lists and,
  for in-store shopping, chain leaflets. The ledger turns the candidates into packages per domain for parallel
  verification agents, and keeps a browser queue for pages that need the browser or the user. Prices and promotions are
  read by a model and quoted (`price_quote`); the audit asks for `price_note` when a page differs from its Google card
  and keeps unresolved cards open as leads. Delivery, coupons and memberships (Allegro Smart, Prime) are recorded once
  per shop or marketplace seller and applied to all their offers; the interview asks for memberships. A CAPTCHA puts the
  run into a waiting state, with `wait_captcha.js` waiting up to 10 minutes for the user. A live dashboard on claude.ai
  (`tools/dashboard.html`) shows the stage, waiting state, counters, agents, browser queue, leaflets, leaders and log
  from `price_ledger.py status` snapshots. New ledger commands: `query`, `lead`, `package`, `queue`, `stage`, `event`,
  `status`, `source access` and `source terms`.

- `price-research` (0.12.0): Bing is no longer a fallback search engine; when Google is blocked, R1 runs on
  DuckDuckGo.

- `price-research` (0.11.0): R1 uses a bundled Google results extractor (`tools/google_shopping.js`) through
  Playwright's `browser_run_code_unsafe`, so a run no longer writes its own scraping script. It scrolls Shopping to the
  end, resolves every card to the shop URL, strips tracking parameters and turns organic web results into sources.
  The new `price_ledger.py import-console` reads its output from the Playwright console log, checks the count and
  imports it, so offers are never retyped.

- `price-research` (0.10.0): the agent may not shorten a run on its own. Time, round count or a guess that more checks
  will not change the decision are no longer reasons to stop; it never offers a preliminary result or lowers `depth`
  itself. Early stops are limited to a missing browser or page fetch, all search engines blocked, or the user's word.

- `price-research` (0.9.0): every step must run and be confirmed with evidence before the output; the run may not be
  closed early or described as complete while a step is open. Adds a fallback section for blocked or unreadable
  sources (other route, other search engine, then `source block`, then ask the user). The steps and the quality
  checklist are now checklists.

- `recipe-generator` (0.26.0): the card carries no status and no version. The footer prints only the sources, and
  `sources` holds only names or URLs. `status` and `version` are removed from the data template and the checks; `date`
  stays for the index and is not printed.
- `recipe-generator` (0.25.0): steps may be grouped under a heading (`{"heading", "steps"}`) for timelines such as days;
  the heading is not numbered and the numbering runs on. `render_card.py` and `check_recipe.py` check the groups.
- `recipe-generator` (0.25.0): the sources and status line is printed at 7.5 pt in dark grey (was 6 pt in light grey),
  so it stays sharp on paper; the bottom page margin is 22 mm to fit it.
- `recipe-generator` (0.24.0): `binder` is the only layout. The sources and the status line are printed at the bottom
  of every page, in the page margin, instead of after the notes.
- `recipe-generator` (0.23.0): `binder` is the default template, in the skill and in `render_card.py`. `card` and `notebook`
  are used only when the user asks for them.
- `recipe-generator` (0.23.0): the `binder` template no longer shows an empty "Składniki odżywcze" table when a recipe
  has no nutrition values; the section is left out, as the skill requires.
- Tests moved next to the skill they test: `recipe-generator` tests in `skills/recipe-generator/tests/`, and the
  `skill-builder` scaffold tests in `skills/skill-builder/tests/`. The root `tests/` keeps the toolkit tests only.
- `scripts/run_tests.py` runs the toolkit tests and every skill's tests; it replaces the `unittest discover` command.
- `scripts/install_skills.py` never copies a skill's `tests/` folder into the installed skill.

- `recipe-generator` (0.21.0): no longer asks about page size or layout. Always renders the `card` layout on A5;
  the `page_size` input is removed and `template` is always `card`.
- `example-skill` (0.2.0): writes its output to the current working directory, or to a path the user gives,
  instead of `outputs/`, so it works outside this repository.
- `example-skill` (0.3.0): starts with a requirements interview and no longer proceeds with missing input.
- `example-skill` (0.4.0): adds the Requirements section and the preflight step.
- `skill-builder` (0.2.0) and its scaffold: generated skills get a Requirements section and a preflight step before
  the interview.
- `skill-builder` scaffold: generated skills start with the interview step; the builder interviews its author first.
- `rules/uncertainty-handling` (0.2.0) and `rules/accuracy`: assumptions and "unknown" placeholders are no
  longer accepted for required input; ask instead.

### Removed

- `recipe-generator` (0.24.0): the `card` and `notebook` layouts and the LaTeX layout files. `binder` remains the
  only template; `render_card.py --template` accepts only `binder`.
- `inputs/` and `outputs/` working directories, and their ignore rules in `.gitignore`.

## [0.1.0] - 2026-10-18

### Added

- Repository structure for skills, rules, templates, knowledge, tools, config, tests and scripts.
- `example-skill` (0.1.0): neutral reference skill showing structure, dependencies and quality checks.
- Shared rules: accuracy, input validation, output quality, uncertainty handling, naming conventions.
- `document-template` (0.1.0): neutral template with placeholders and required/optional section markers.
- `scripts/install_skills.py`: installs skills and their dependencies into `~/.claude/skills/` with dry-run,
  manifest tracking, conflict detection, backups on `--force`, and confirmation.
- `scripts/uninstall_skills.py`: removes only skills that carry the toolkit's manifest, after confirmation.
- `scripts/validate_structure.py`: checks required paths, frontmatter, name uniqueness, dependencies and local links.
- `scripts/list_components.py`: lists components as a table or JSON.
- `tests/test_toolkit.py`: unittest suite for the validator and installer, using temporary target directories.
- Documentation: `README.md`, `CLAUDE.md`, per-directory README files.
