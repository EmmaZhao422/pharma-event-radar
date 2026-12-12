# Design decisions: Pharma Event Radar front-end

Written by Claude (an AI model) on 2026-12-12 during the design pass, at Emma Zhao's
direction. This is the record of what was chosen and why, so a later edit can keep the
logic or break it on purpose. The pass changed presentation only: `index.html`,
`style.css`, `app.js` and the font files in `src/event_radar/site/static/`. It reads the
same `data/*.json` files (see `docs/data_contract.md`); no Python logic and no data
contract changed.

## Subject, audience, job

- Subject: a market-event stream for one drug market (obesity, GLP-1 and incretins),
  with a FAERS safety screen, an event study and a weekly brief.
- Audience: a competitive-intelligence analyst who opens the page to learn what changed
  this week and whether anything needs a closer look. A second reader is someone judging
  the work: they look for whether the caveats are real.
- Job of the front page: answer four questions in the first five seconds, in this order.
  1. What is the most important thing that happened this week? The lead story is the
     page's headline.
  2. What else happened? A ranked list with type and polarity marks.
  3. Is anything building in the safety data, and is the pipeline itself healthy?
     "Safety signals to watch" and "Source health", each one screen-height or less.
  4. Where do I dig? The full filterable stream, on the same page.

## Direction: a sibling of the personal site

Emma's personal site (emmazhao422.github.io) is "an analyst's annotated brief": a
reading column with a margin of annotations, condensed Archivo headings, STIX Two Text
for running text, green-grey paper, bottle-green ink, one accent. The Radar keeps that
language and adapts it to a dense tool:

1. **Three zones.** A gutter holds section names, the middle holds the work, the right
   margin holds notes. On this site the margin is where the caveats live, next to the
   thing they qualify. Below 84rem the notes fold under their section; below 60rem the
   section name sits on top.
2. **The headline is data.** The personal site's one bold element is a full sentence set
   large in a condensed grotesque. Here that sentence is the title of this week's
   highest-scored story, so the front page reads like a briefing and changes every week.
3. **Ruled rows, not cards.** The stream is a register, so it is set as ruled rows with
   the date in its own column (order is the information). Big tables take the full
   width with the section name above them.
4. **Evidence table.** The quality page reuses the personal site's three-column table:
   the figure, what it counts, how to read it. No figure appears without its scope.

## Tokens

Paper, sheet, ink, muted and rule are the personal site's values. Each product in the
family has its own accent; the personal site's is carmine, the Radar's is scope amber,
the Talent Atlas's is survey blue.

| Name | Light | Dark | Role |
|---|---|---|---|
| Paper | `#f1f4ee` | `#14211c` | page background |
| Sheet | `#fafbf7` | `#1b2b25` | tables, plots, detail panels |
| Wash | `#e7ece4` | `#22352d` | table header, row hover |
| Ink | `#14221c` | `#e8eee6` | text, heavy rules |
| Muted | `#4d5c55` | `#a6b5ac` | notes, scope lines |
| Rule | `#c7d0c6` | `#34483e` | hairlines |
| Accent, text-safe | `#875400` | `#f0b94e` | link underlines, hover |
| Accent, as a mark | `#b87400` | `#cf8f1c` | importance meter, this week's column, chart series, focus ring |
| Highlighter | `#f6e7c2` | `#4a3a12` | caveat callouts, selected row |
| Positive | `#2466d6` (text `#1d54c9`) | `#5b93f5` (text `#9fbcff`) | polarity mark, up triangle |
| Negative | `#c2185b` (text `#b3124c`) | `#f0668f` (text `#ff8fb4`) | polarity mark, down triangle; failed sources |
| De-emphasis | `#7f8f86` | `#6f8177` | context columns, neutral ring, form borders |

Type: **Archivo** (variable width and weight, set condensed at width 76 to 88) for
headlines, navigation, labels, figures, tables and notes; **STIX Two Text** for
summaries and other running text. Both are self-hosted WOFF2 under the SIL Open Font
License, copied flat into `site/static/` so the existing builder ships them without a
code change. No request leaves the site.

Motion: one moment. On the briefing the margin notes arrive in sequence after load,
like annotations being added. Everything else is a short colour transition. All of it is
off under `prefers-reduced-motion`.

## Colour does one job at a time

- **Accent** means "this is the thing": the active section, the importance meter, this
  week's column in the timeline, the series in a chart.
- **Polarity** is a diverging pair plus a shape: a blue up-triangle, a carmine
  down-triangle, a grey ring for neutral. The first idea was green and red; the palette
  validator measured a colour-blind (deutan) separation of 0.8 for that pair, so it was
  dropped. Shape and a screen-reader label carry the meaning without colour.
- **Event type** is an outlined tag with no colour. There are 17 types; colouring them
  would need more hues than can be told apart.
- **Status** uses the personal site's marks: a filled dot ran clean, a ring did not run,
  a carmine cross failed. Each has its word beside it.

Chart palette, checked with the dataviz palette validator (OKLab distances, Machado
2009 colour-vision simulation) against the surfaces the marks sit on, all pairs:

| Mode | Palette | Lightness band | Chroma | Worst CVD pair | Worst normal pair | Contrast |
|---|---|---|---|---|---|---|
| Light, paper and sheet | `#b87400, #2466d6, #c2185b` | pass | pass | 12.4 (target 8) | 20.5 (floor 15) | all at least 3:1 |
| Dark, paper and sheet | `#cf8f1c, #5b93f5, #f0668f` | pass | pass | 11.1 | 18.4 | all at least 3:1 |

## Charts

| Chart | Form and why |
|---|---|
| Timeline strip | One thin column per week for 52 weeks (26 on a phone). One series, so one grey; this week takes the accent (emphasis, not categories). A dot marks a week that holds a story scored 75 or more. Selecting a week filters the stream. Table twin under "View as table". |
| Signals to watch | A small forest plot per row: IC with its 95% interval on one shared scale, a dashed reference at 0. Rows are the watch-list pairs that meet the screening rule, newest and rising first. Counts and the per-pair caveat from the data sit beside each plot. |
| Volcano | Dots; pairs that meet the rule take the accent, the rest are grey, watch-list pairs get an ink ring. The vertical scale is log(1 + x): the first version used a square-root scale and crushed 400 dots into the bottom fifth. Hover finds the nearest dot within 26 px, so nobody has to land on a 9 px target. The table below holds every value. |
| Quarterly trend | One line with its credibility band, the last value labelled at the line end, a crosshair tooltip, and a table view. |
| Event study | Same line chart, with the no-event band and a dashed day-0 reference. |
| Importance | A figure and a 4 px meter. A single ratio against a limit does not need a chart. |

## Where each caveat lives

Nothing was removed. Each statement moved next to the thing it qualifies.

| Statement | Where |
|---|---|
| Research prototype; not medical or investment advice; labels can be wrong (`meta.disclaimer`) | First margin note on the briefing; footer of every page |
| Labels are assigned by rules and a model; polarity is a prior, not a surprise measure | Second margin note on the briefing, with the polarity key |
| Importance weights are judgments | Margin of the ranked list |
| Feeds cannot be backfilled, so older weeks undercount news | Margin of the timeline |
| FAERS: reports are not risk (`signals.meta.caveats`, all of them) | "Read this first" callout at the top of the signals page; the first caveat in the margin of the front-page watch list; `table_note` above the table; per-pair caveats in the rows |
| Negative controls and who selected them | Their own band on the signals page |
| A failed or blocked source is a coverage gap; no bypass | Margin of source health on the briefing; under the table on the sources page |
| Event study not run on real prices; synthetic prices in demo builds | Status block on the event-study page; banner and callout in demo builds |
| Quality numbers are development-set numbers (`quality.gold.notes`, `cv.notes`, dedup note) | "Read this first" callout on the quality page; the "how to read it" column of the evidence table; a held-out band that says no held-out sample has been scored |
| First version written by AI and not reviewed line by line | Footer of every page; margin of the quality page |

## What changed after checking the plan against the usual defaults

- The first palette idea for polarity was green and red. Measured, then replaced.
- The accent was going to be cobalt. Blue then meant both "positive" and "link", so the
  accent became amber and blue kept one meaning.
- Source health began as a row of 24 status dots. Dots say nothing about which source
  failed or why, so it became three ruled lines of names with the reason beside each.
- No cards, no uppercase labels, no monospace data labels, no arrows on links. Rank
  numbers appear only where the content is a ranking.

## Review rounds (screenshots in `screens/`)

1. **Round 1** (`r1-*`, and `before-*` for the starting point). The lead and margin
   worked. Problems: polarity chips stacked one per line in the ranked list (a grid
   placement bug); the headline broke inside "GLP-1"; "company pr" in lower case; the
   signals table overflowed with the trend column cut off and three-line rows; the
   volcano's square-root scale; a doubled, literal `*and*` in a caveat; the evidence
   table's middle column too narrow.
2. **Round 2** (`r2-*`). Fixed those; short hyphenated tokens no longer break; big
   tables went full width with stacked column heads. Found on phones: the theme button
   took a line of its own, the filter checkbox stretched to full width. Found in dark
   mode: the "Not run" label was missing because a status class named `skip` collided
   with the skip link's class. Found in the demo build: a 60 px horizontal overflow on
   the event-study page, caused by visually hidden labels inside a scrolling table.
3. **Round 3** (`final-*`). Fixed those. The reviewers' new fields arrived (calibrated
   ROR, negative controls, per-pair caveats, held-out status) and were given places.
   Audit found the footer separator below contrast and form borders below 3:1; both
   fixed.

## Checks run

- `docs/design/tools/shoot.py` (Playwright, installed Chrome): every page at 1440, 900
  and 390 px, light and dark; it reports console errors, failed requests, requests to
  other hosts and horizontal overflow. Final run: none of any.
- `docs/design/tools/audit.py`: computed text contrast against the effective background
  for every text node (lowest 5.75:1 in light, 6.08:1 in dark), SVG text contrast, one
  `h1` per view, no skipped heading levels, every control labelled, visible focus
  outline on the first twelve tab stops.
- Palette: table above.
- `pytest tests/test_e2e.py` and `ruff check .` pass.
- Served from a sub-path (`/pharma-event-radar/`) locally and live; all URLs are
  relative.

## Build and publish

The site still comes out of the repository's own command. `radar build-site` (or
`radar run-all --from-stage normalize`) copies every file in `site/static/` next to the
generated `data/`. The `site` workflow rebuilds from committed data and publishes to
`gh-pages` on pushes under `src/`; it never fetches a source.

## Known limits

- Screenshots were taken in Chrome only. Safari and Firefox were not tested.
- No screen-reader pass beyond semantic structure, labels and focus styles; no user
  testing.
- `brief/latest.html` (the standalone export written by the brief stage) keeps its plain
  styling: it is generated in Python, outside this pass.
- Timeline columns are pointer targets, not tab stops; keyboard users reach the same
  filter through the table view.
- The class-excluded ROR appears as a small line in the ROR cell when the data has it;
  it has no chart of its own.
- The front-page watch list repeats the same per-pair caveat on several rows. That is
  the data's wording; it was kept rather than shortened.
