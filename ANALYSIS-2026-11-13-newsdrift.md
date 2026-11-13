# ANALYSIS: E21, multi-day drift after news gaps, 2026-11-13

Pre-registered in `PREREG-NEWSDRIFT-2026-11-13.md` (commit `b4142c8`, amendment `d7d43fe`, both
before any outcome). Script `news_drift.py`, full output `news_drift_out.txt`.

## Verdict: FAIL on the half that can be tested. Recommend closing E21.

| NEWS gaps, h = 5 days, net of 0.20% | n | mean | t | median | win |
|---|---|---|---|---|---|
| as pre-registered | 1,660 | +0.59% | 1.06 | +0.35% | 51.6% |
| split artifacts removed, 1% winsorised | 1,658 | +0.50% | 0.65 | +0.35% | 51.6% |
| NO-NEWS, same cleaning | 1,485 | +0.55% | 0.88 | +0.01% | 50.2% |

Criteria: 1 FAIL (t 1.06, needs 2.0), 2 NOT TESTABLE (no 2026 forward data), 3 FAIL (news
does not beat no-news; equal once artifacts are removed), 4 PASS, 5 PASS.

- **No news effect.** Gaps with news and gaps without drift the same. Chan's contrast, the
  whole reason to try this, is not there on this universe.
- **What drift there is fades.** +0.5% at 5 days, ~0 at 10, −0.7% at 20. Up gaps alone: median
  +0.04% at 5 days. The day after the gap is negative for both groups (no-news −0.4%, t −1.7).
- It fails **despite** survivorship bias pushing the long side up.

## The data limit

Only `prefetch_71c6…` (2025-07 to 2025-12) stores universe-wide daily returns. The two 2026
pickles store candidates, news and minute bars but no `rets`, so H2 events (5,477 of them) have
no forward prices. Neither shell here can reach Alpaca, so they could not be fetched.

For the full-sample t to reach 2.0, H2 alone would need t ≈ 1.7 (H1 has 1.06), and NEWS would
also have to clearly beat NO-NEWS, which H1 shows no sign of. Possible, not likely. Finishing it
formally means fetching 2026 daily bars for the universe on the laptop (a few minutes for Claude
Code). Recommended instead: close it, because even a pass would be a small, fading drift with no
news effect, which is not the idea that was being tested.

## Data problem found (post-hoc, does not change the verdict)

The cached daily bars are unadjusted. Reverse splits show up as huge "returns" (ETHD −990%,
ETHD +809%, SQQQ +449%, UVXY +361%, LCID +789% on its 1:10), almost all in leveraged ETPs in
the NO-NEWS group. The pre-registered report includes them, which is why NO-NEWS looked better
(+1.75%). `news_drift.py robust` removes any window with a daily move ≥ +100% or ≤ −50% and
winsorises at 1%; NEWS and NO-NEWS then come out equal. Real 1-day moves that big also exist
(MLTX −90%, BMNR), so this is a sensitivity check, not a fix. **Any future test on this cache
must handle splits first.**

## Closed

No re-runs with other horizons, gap sizes, news windows, sentiment scores or costs.
Together with E14, the gapper universe now shows no drift intraday (E14) or over the next 1 to
20 days (E21), with or without news.
