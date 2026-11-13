# PREREG: multi-day drift after news gaps (E21), 2026-11-13

**Written and committed on 2026-11-13, before any outcome was computed.** Only the cache's
structure was inspected (field names and types), not a single forward return.

## Question

Chan (2003) found that stocks which move on public news keep drifting in the same direction
over the following weeks, while big moves without news tend to reverse. ORB only ever looked
at the first hours of the gap day, and E14 found no drift there. This asks whether the
**days after** a news gap carry drift on the bot's own gapper universe.

It is the drift-first gate (E14 process rule), run on a multi-day horizon. No strategy code
is written unless this passes.

## Data (fixed, no new fetch)

- `.sweep_cache/prefetch_71c6b52f7be3c6f4.pkl`: the 278 sessions E14 used, 2025-07 to 2026-08.
- **Events:** every screener candidate on every cached day (`Candidate`: symbol, prev_close,
  gap_pct). Nothing else filters them.
- **News flag:** the cached `NewsSignal.n_articles` for that symbol and day, which counts
  articles in the 24 hours before the open (`news.lookback_hours: 24`). NEWS means
  n_articles ≥ 1, NO-NEWS means 0. Only whether articles existed is used, never what they
  said, so there is no lookahead from reading text.
- **Forward prices:** close-to-close returns rebuilt from the cached universe-wide `rets`
  dicts (each day carries 30 prior returns for every universe symbol). The gap-day close is
  `prev_close × (1 + r_D)`; later closes chain the returns.

## Trade being measured

- Enter at the **close of the gap day D** (a market-on-close order, so the news and the gap
  are both known). Exit at the close of D+h.
- **Signed return:** long for up gaps, short for down gaps.
- **Excess return:** minus the equal-weighted mean return of all universe symbols with data
  over the same window, so market moves in 2025–26 do not count as drift.
- **Cost:** 0.20% round trip, subtracted from every event. Short borrow cost is not modelled.
- **Primary horizon: h = 5 trading days.** Secondary, descriptive only: h = 1, 10, 20.

## Inference

Events cluster on busy days and 5-day windows overlap. So: average the events of each event
day into one number, then take the t-stat of that daily series with Newey-West, lags = h − 1.

Split: **H1 = 2025-07 to 2025-12, H2 = 2026-01 to the end** (E14's split).

## PASS needs all five, on the NEWS group at h = 5

1. Mean net signed excess return > 0 with t ≥ 2.0 on the full sample.
2. Mean > 0 in H1 **and** in H2.
3. NEWS minus NO-NEWS > 0 (the Chan contrast; if news adds nothing it is not this effect).
4. Still > 0 after removing the 10 best events.
5. At least 500 NEWS events with a full 5-day window.

Up gaps alone and down gaps alone are reported, not scored. A pass on one side only is not
a pass.

## Known biases, stated before the result

- **Survivorship:** the universe was built from equities still active when the cache was
  fetched. Names delisted since are missing, and so are events with no forward returns
  (halts, delistings). Both push long-side drift **up**. A FAIL is therefore solid; a PASS
  must be treated as an upper bound.
- Leveraged ETPs sit in the candidate list and almost never have news, so they land in
  NO-NEWS. That only affects criterion 3.
- One year of data, one regime.

## What follows

- **FAIL:** E21 closed. No re-runs with other horizons, thresholds, costs or news windows.
- **PASS:** a separate PREREG for a paper forward test, written before it starts. Nothing goes
  live off a backtest.

## Amendment, 2026-11-13, before any outcome was computed

The Data section names one file, but E14's 278 sessions are split across all three
`.sweep_cache` pickles (`71c6…` = 2025-07 to 2025-12, 128 days; `dc6f…` and `a84b…` = 2026).
Extracting the first file showed this (its calendar ends 2025-12-30). The intended data set
was always "the 278 sessions E14 used" and the H1/H2 split needs 2026, so all three files are
used. Events, horizons, costs and criteria are unchanged. No forward return had been computed
when this was written.
