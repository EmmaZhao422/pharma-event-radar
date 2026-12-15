# Data contract

The front-end reads only the files below from `site/dist/data/`. A redesign may
replace `index.html`, `style.css` and `app.js` freely as long as it reads these files.
All files are strict JSON (no `NaN`/`Infinity`; missing numbers are `null`), UTF-8,
and carry `"schema_version": "1.0"`. Additive changes keep the version; renames or
removals bump it. The Python source of truth is `event_radar/site/builder.py`; the
end-to-end test (`tests/test_e2e.py`) pins the essentials.

## `meta.json`

| Field | Type | Meaning |
|---|---|---|
| `generated_at` | ISO datetime | build time (UTC) |
| `demo` | bool | true for an offline fixture build |
| `synthetic_components` | string[] | parts of this build that are synthetic (e.g. `"prices"`); show a banner if non-empty |
| `disclaimer` | string | must be shown on every page |
| `market` | `{id, name, description}` | |
| `counts` | `{events, stories, multi_source_stories, signal_pairs}` | |
| `date_range` | `[date, date]` or null | |
| `taxonomy` | `{event_types: string[], polarity: {"-1","0","1"}, tiers: {"1".."6"}}` | controlled vocabularies |
| `entities` | array | companies `{id, type:"company", name, role, ticker}` and drugs `{id, type:"drug", name, brands, sponsor, stage, mechanism}` |

## `events.json` → `{events: Event[]}`

| Field | Type | Meaning |
|---|---|---|
| `id` | string | stable hash of (source, record id) |
| `date` | date | event date used for all analytics |
| `published_at` | ISO datetime or null | timestamp stated by the source |
| `title`, `summary`, `url`, `publisher` | string | display fields; treat as untrusted text (escape) |
| `source_id` | string | adapter id (see `sources.json`) |
| `tier`, `tier_label` | int 1–6, string | source authority (1 = regulator) |
| `type` | string | one of `taxonomy.event_types` |
| `type_confidence` | number 0–1 | |
| `type_method` | `structured` \| `rules` \| `model` \| `llm` \| `none` | how the type was decided |
| `rule_votes` | `{rule name: type}` | labeling functions that fired |
| `model_probs` | `{type: probability}` | top-3 text-model probabilities |
| `entities` | `{id, name, type, via}`[] | `via`: `text` \| `structured` \| `inferred_sponsor` |
| `polarity` | `{entity_id, role, polarity, basis}`[] | `polarity` ∈ −1/0/1 for that entity; `role`: `subject` \| `comparator` \| `mentioned`; `basis` is the rule in words |
| `cluster_id`, `is_canonical`, `cluster_size` | string, bool, int | story membership; exactly one canonical item per story |
| `importance` | number 0–100 | |
| `importance_components`, `importance_weights` | `{component: number}` | decomposition; `score = 100·Σ w·c` |
| `car` | `{symbol: {window: number}}` or null | subject-company cumulative abnormal returns (log return) |
| `synthetic` | bool | true only for labeled synthetic records |

## `clusters.json` → `{clusters: Cluster[]}`

Stories with more than one item: `{cluster_id, canonical_id, title, date, type, size,
importance, members: [{id, title, publisher, url, tier_label, date, is_canonical}]}`,
members sorted by authority.

## `signals.json`

* `meta`: `{available, reason?, faers_version, window_start, n_total_reports, n_pairs,
  n_signals, drugs: {drug_id: reports}, background, drug_match, prior: {alpha, beta,
  converged}, signal_rule, caveats: string[], synthetic}`. **`caveats` must be displayed.**
* `pairs[]`: `drug, drug_name, reaction` (MedDRA preferred term), `a, b, c, d, n_drug,
  n_reaction, n_total, expected`, `prr, prr_lo, prr_hi`, `ror, ror_lo, ror_hi`, `chi2,
  p_value, neg_log10_p, q_value`, `ic, ic025, ic975`, `ebgm, eb05, eb95`, `flag_evans,
  flag_ror, flag_ic, flag_eb05, n_flags, signal`, `on_watchlist`, `trend`
  (`newly_emerging` \| `established` \| `receded` \| `none` \| null), `cp_quarter,
  cp_p_value, cp_direction, cp_share_before, cp_share_after`.
* `quarterly`: `{"<drug>|<REACTION>": [{quarter, a, n_drug, ic, ic025, ic975, cum_ic,
  cum_ic025, cum_ic975}]}` for watch-list pairs.

## `eventstudy.json`

* `status`: `{available, reason?, note?, config: {estimation_window, windows, benchmark,
  sector, min_est_obs}, n_observations, n_subject, n_subject_unconfounded` (the primary
  sample), `n_rival, skipped, symbols_without_prices, synthetic_prices, factors,
  price_range, preregistration: {path, commit}, sample_sha256, prices: {providers,
  adjusted, symbols: {<symbol>: {resolved, rows, first, last}}, note}}`. `note` is set
  while withdrawn numbers are being recomputed.
* `events[]` (one row per event × symbol × window): `event_id, title, cluster_id,
  company_id, symbol, role` (`subject` \| `rival`), `event_type, polarity, event_date`
  (first public date of the story), `day0, shifted, window` (`"[-1,+1]"`, `"[+0,+5]"`),
  `car, se, t_stat, p_value, placebo_p, scar, alpha, beta_mkt, beta_sector, sigma, r2,
  n_est, thin_share, flags` (pipe-separated: `confounded`, `confounded_earnings`,
  `date_ambiguous`, `rival_contaminated`, `short_estimation_window`, `thin_trading`,
  `path_truncated`), `n_co_events, in_primary, car_m2, car_m3` (the CAR under the
  one-factor and the market-adjusted model), `subjects` (rival rows: subject company ids).
* `summary[]`: `sample` (`subject_unconfounded` = primary, `subject_all`,
  `subject_signed_by_polarity`, `subject_unconfounded_signed_by_polarity`,
  `rival_spillover`, `spillover_sets`, `placebo_minus30`, `placebo_minus60`), `model`
  (`M1` \| `M2` \| `M3`), `group` (event type, spillover set or `ALL`), `window, n,
  mean_car, median_car, share_positive, patell_z, patell_p, bmp_t, bmp_p, kp_t, kp_p,
  mean_resid_corr, sign_z, sign_p, rank_z, rank_p, boot_lo, boot_hi` (bootstrap over
  events), `ci_lo, ci_hi` (calendar-clustered bootstrap; the interval shown), `n_dates,
  inferential` (false below 5 events: test fields empty), `q_value`
  (Benjamini–Hochberg within `family`), `family`, `withheld` (null, or the string
  `"withheld (n<3)"` on a row of `M2` or `M3` with fewer than three events in builds on
  real prices: such a row keeps `sample, model, group, window, n, n_dates, inferential,
  family` and every statistic is null; added 2026-12-14, see `status.withheld.small_cells:
  {models, min_n, shown_as}`).
* `paths`: `{"<event_id>:<symbol>": {event_id, symbol, day0, days, car, ar, sigma}}`.
  **Empty (`{}`) in every build on real prices since 2026-12-14**: per-event paths
  withheld pending a licence check of the price provider's terms. For the same reason
  `events[]` in such builds has no `alpha, beta_mkt, beta_sector, sigma, r2, car_m2,
  car_m3`, and `results.sanity_checks[]` no `ar_day0`; `status.withheld: {since,
  fields[], paths, note}` says so in the data, and `note` must be shown where the chart
  used to be. Demo builds on synthetic prices carry all of these. The rule lives in
  `event_radar/eventstudy/publish.py` and is applied when results are written and
  again when the site is built.
* `results` (null when the study did not run): the pre-registered analysis as
  structured tables: `preregistration, design, sample_sha256, flow` (counts from
  observations to the primary sample), `by_type: {raw_primary, signed_primary,
  raw_secondary, signed_secondary}`, `top_events[]` (with `title`, `url`),
  `spillovers: {sets, rows, rows_secondary, by_type}`, `robustness: {M2, M3, M2_signed,
  M3_signed, including_confounded, including_confounded_signed, placebo}`,
  `sanity_checks[]`, `statements[]` (generated sentences), `disclaimer`. Rows have the
  fields of `summary[]` (the `robustness` tables follow the same `withheld` rule).

## `sources.json` → `{generated_at, sources: Source[]}`

`{id, name, kind` (`events` \| `dataset`), `tier, tier_label, status` (`live-tested`
\| `fixture-tested` \| `untested-live` \| `blocked`), `status_note, homepage, docs_url,
license_note, backfill_note, enabled, n_events, health}` where `health` is null or
`{run_at, ok, requests, records_seen, records_new, error, skipped_reason,
last_success_at, consecutive_failures}`.

## `quality.json`

`{classifier, gold, dedup}`: the classifier report (`by_type, by_method, lf_coverage,
lf_accuracy_est, n_train, model_fitted, model_calibrated, model_skipped_classes, cv`),
the gold-set evaluation (`n, accuracy, macro_f1, kappa, per_class, confusion,
polarity_agreement, notes, rows`), and the dedup summary (`n_events, n_clusters,
n_multi_member, largest, gold_pairs?`). Any of the three may be null.

## `brief.json`

`{market, week_start, week_end, generated_at, summary, summary_source` (`template`
\| `llm`), `items: [{event_id, date, title, type, importance, what_changed, so_what,
confidence, sources: [{publisher, url, title}]}], signals_note, eventstudy_note,
disclaimer}`. The same content is rendered to `brief/latest.md` and `brief/latest.html`.

## Feeds

`feed.xml` (RSS 2.0) and `feed.json` (JSON Feed 1.1): the 100 most recent canonical
events; `guid`/`id` is the event id, `category`/`tags` carry the event type.

## Derived tables in `data/derived/` (committed)

`events.jsonl.gz` (full `Event` objects), `signals.csv`, `signals_quarterly.csv`,
`signals_meta.json`, `eventstudy_events.csv`, `eventstudy_summary.csv`,
`eventstudy_paths.json` (demo builds only; never written or committed for real prices), `eventstudy_status.json`, `eventstudy_results.json`,
`eventstudy_report.md` (the tables of the latest run as Markdown), `classifier_report.json`,
`gold_eval.json`, `clusters.json`, `brief.json`, `brief/*.md`. `radar.sqlite`
(tables `events`, `event_entities`, `event_polarity`, `signals`, `eventstudy`) is
rebuilt on every run and git-ignored.

## Additions of 2026-12-12 (review round 1) — additive, `schema_version` unchanged

* `signals.json` → `meta` gains `table_note` (one sentence to show directly above the
  table), `negative_controls: {reactions[], method, selected_by, per_drug: {drug_id:
  {n_controls, n_screen_positive, mu, tau, median_ror, null_ror_lo, null_ror_hi,
  skipped[]}}}` and `class_background: {members[], n_class_reports,
  sum_of_member_reports, reports_naming_two_or_more_members, reactions[], definition}`
  (either may be `null`). `caveats` now ends with sentences generated from the run's
  own numbers; it must still be displayed in full.
* `signals.json` → `pairs[]` gains `ror_cal, ror_cal_lo, ror_cal_hi, p_cal`
  (negative-control calibration; null when the drug has fewer than five usable
  controls), `is_negative_control`, `a_class, ror_noclass, ror_noclass_lo,
  ror_noclass_hi, ic025_noclass` (class-excluded background; watch-list reactions
  only, otherwise null), `cp_q_value` (BH-adjusted change-point p-value) and `caveat`
  (a short row-specific warning, possibly empty; **show it next to the row's numbers**).
* `quality.json` gains `heldout` (null until a sheet exists): `{n_sheet, n_labeled,
  complete, status, summary, labelers[], classifier_fingerprint: {at_draw, now,
  unchanged}, manifest, overall?: {n, accuracy, macro_f1, kappa, *_ci95},
  by_stratum?, relevance?, inter_annotator?, disagreements?}`. `gold` gains
  `accuracy_ci95` and `evaluation_status`; `gold.notes[0]` states that the set is a
  development set.
* New committed table: `data/derived/signals_negative_controls.csv` (one row per drug
  and negative-control reaction: `a, n_drug, n_reaction, ror, ror_lo, ror_hi, ic025,
  screen_positive`), and `data/derived/heldout_eval.json`.

## Additions of 2026-12-14 (review round 2) — additive, `schema_version` unchanged

* New file **`rules.json`** (the front-end treats it as optional): `{decision_order:
  [{method, text}], thresholds: {rules, model, structured}, label_model,
  classifier_fingerprint, rules: [{name, votes_for, looks_at, pattern, also_requires,
  unless}]}`. `rules[].name` are the keys of `Event.rule_votes`. The patterns are read
  from the rule objects at build time, so the file cannot drift from the classifier.
* `events.json` → `Event` gains `raw_uid` (id of the raw record in
  `data/raw/<source_id>/`) and `fetched_at`.
* `meta.json` gains `repository`; `entities[]` gain `aliases[]` (every name the linker
  accepts), drugs also `route`, `in_faers`, companies also `pure_play`, `country`.
* `signals.json` → `meta` gains `reproduce: {endpoint, window, drug_clause: {drug_id:
  clause}, reaction_field, how, raw_records, table_csv}` (how to repeat a count against
  openFDA; never contains a key) and `prior` gains `n_pairs_fitted`, `scope`.
* `signals.json` → `pairs[]` gains `ror_cal_loo_min, ror_cal_loo_max` (calibrated ROR
  with any one negative control left out), `cal_stability` (share of random half-lists
  under which the calibrated lower bound is above 1) and `cal_robust` (boolean; null
  without a calibration); `meta.negative_controls` gains `sensitivity_method` and
  `per_drug[<drug>].sensitivity: {loo_median_ror: [lo, hi], half_list_median_ror_95,
  n_leave_one_out, n_half_lists, most_influential_control, mu_shift_without_it,
  watchlist_pairs, watchlist_above_null, watchlist_above_null_robust,
  all_pairs_above_null, all_pairs_above_null_robust}`. `caveat` may now end with a
  sentence saying that the calibrated verdict depends on the choice of controls.
* `quality.json` gains `diagnostics` (null when the classify stage has not run):
  `{n_events, n_rules, coverage_any, coverage_two_or_more, conflict_among_multi_vote,
  n_multi_vote, n_conflicted, rules: [{name, n_fired, coverage, overlap, conflict,
  votes_for, estimated_accuracy, reference: {n, correct, accuracy, ci95}}], pairs: [{a,
  b, n_both, agreement, lift, same_type}], rules_vs_structure: {n_structured,
  n_with_votes, accuracy, ci95, kappa, confusions[]}, label_model_vs_majority,
  overestimated_rules[], redundant_pairs[], text_events_decided_between_conflicting_rules,
  classifier_fingerprint, notes[]}`. Also committed as `data/derived/label_diagnostics.json`.
* `sources.json` → `health` gains `backoff_until`, `contact_configured` (a boolean; the
  contact itself is never stored). A source that is backing off has `ok: false`, its
  last `error`, and a `skipped_reason` that starts with "backing off until".
* `brief/latest.html` is now a page in the site's design system that links
  `../style.css` and `../#event/<id>`; `brief/latest.md` is unchanged.

Front-end addresses (stable; safe to link to): `#event/<event id>`,
`#entity/<drug or company id>[?window=6|12|all&type=<event type>]`, `#entity` (index),
`#signal/<drug id>/<REACTION>`, and `#stream?q=&type=&entity=&pol=&from=&to=&sort=importance&all=1`.
