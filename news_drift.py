"""E21: multi-day drift after news gaps. See PREREG-NEWSDRIFT-2026-11-13.md.

    python -u news_drift.py extract <pkl>   # stream the sweep cache -> news_drift_events.csv + news_drift_rets.pkl
    python -u news_drift.py report          # every table in the PREREG
    python -u news_drift.py robust          # post-hoc split-artifact sensitivity (not scored)

The 1 GB cache does not fit in memory as objects, so `extract` streams it with the
pure-Python unpickler: each day's tuple is processed as soon as it is built and then
dropped, and the memo keeps only small shared objects (symbol strings, classes, tz).
Run it from a directory OUTSIDE the repo with a copy of orb_bot/ and sweep.py on the
path, because importing orb_bot creates logs/orb_<today>.log next to the package.

Read-only research. Touches no config, bot, broker or network.
"""

from __future__ import annotations

import csv
import math
import pickle
import re
import sys
from datetime import date, datetime, tzinfo

EVENTS = "news_drift_events.csv"
RETS = "news_drift_rets.pkl"
COST = 0.0020                 # round trip, PREREG
HORIZONS = (1, 5, 10, 20)
PRIMARY = 5
H2_START = "2026-01-01"
DATE_STR = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ------------------------------------------------------------------ extract

class _Bar:                     # stand-in for sweep.py's __main__._Bar
    pass


_DROP = object()


class SparseMemo(dict):
    """Memo that remembers only objects that can be shared across days.

    Indices stay aligned with the pickler's (len() counts everything), but big
    per-day objects are never stored. A later GET on a dropped index raises,
    so a wrong guess fails loudly instead of corrupting data."""

    def __init__(self):
        super().__init__()
        self.n = 0
        self.dropped = 0

    def __len__(self):
        return self.n

    def __setitem__(self, k, v):
        self.n = max(self.n, k + 1)
        keep = (isinstance(v, (type, tzinfo)) or callable(v) and not isinstance(v, (dict, list))
                or (isinstance(v, str) and not DATE_STR.match(v)))
        if keep and not isinstance(v, (_Bar, datetime, date)):
            super().__setitem__(k, v)
        else:
            self.dropped += 1

    def __getitem__(self, k):
        try:
            return super().__getitem__(k)
        except KeyError:
            raise KeyError(f"memo index {k} was dropped but is referenced again") from None


class Streamer(pickle._Unpickler):
    def __init__(self, f, on_day):
        super().__init__(f)
        self.memo = SparseMemo()
        self.on_day = on_day
        self.dispatch = dict(self.dispatch)
        orig = self.dispatch[pickle.TUPLE[0]]

        def load_tuple(self_):
            orig(self_)
            t = self_.stack[-1]
            if (isinstance(t, tuple) and len(t) >= 5 and isinstance(t[0], date)
                    and isinstance(t[1], list)):
                self_.on_day(t)
                self_.stack[-1] = None
        self.dispatch[pickle.TUPLE[0]] = load_tuple

    def find_class(self, module, name):
        if name == "_Bar":
            return _Bar
        return super().find_class(module, name)


def _news_lookup(news):
    if isinstance(news, dict):
        return news
    out = {}
    for s in news or []:
        out[getattr(s, "symbol", None)] = s
    return out


class _Checkpoint(Exception):
    pass


STATE = "news_drift_state.pkl"
BUDGET_S = 150          # the shell this runs in kills anything past ~180 s, so work in slices


def extract(path: str) -> None:
    """Stream the cache in slices. Re-run the same command until it prints 'done'."""
    import io
    import os
    import time
    t0 = time.time()
    if os.path.exists(STATE):
        with open(STATE, "rb") as f:
            st = pickle.load(f)
        rows, rets = st["rows"], st["rets"]
    else:
        st, rows, rets = None, [], {}
    count = [st["days"] if st else 0]

    def on_day(t):
        day, cands, news, minute = t[:4]
        r = t[5] if len(t) > 5 else {}
        nl = _news_lookup(news)
        for c in cands:
            ns = nl.get(c.symbol)
            bars = (minute or {}).get(c.symbol) or []
            rows.append({
                "day": day.isoformat(), "symbol": c.symbol,
                "prev_close": c.prev_close, "price": c.price, "gap_pct": c.gap_pct,
                "rel_volume": c.rel_volume, "source": c.source,
                "n_articles": getattr(ns, "n_articles", "") if ns is not None else "",
                "news_score": getattr(ns, "score", "") if ns is not None else "",
                "iex_open": bars[0].open if bars else "",
                "iex_close": bars[-1].close if bars else "",
            })
        for sym, series in (r or {}).items():
            d = rets.get(sym)
            if d is None:
                rets[sym] = dict(series)
            else:
                d.update(series)
        count[0] += 1
        if time.time() - t0 > BUDGET_S:
            raise _Checkpoint

    f = open(path, "rb")
    u = Streamer(f, on_day)
    u._unframer = pickle._Unframer(u._file_read, u._file_readline)
    u.read, u.readinto, u.readline = u._unframer.read, u._unframer.readinto, u._unframer.readline
    if st:
        f.seek(st["pos"])
        u._unframer.current_frame = io.BytesIO(st["frame"]) if st["frame"] is not None else None
        u.stack, u.metastack, u.proto = st["stack"], st["metastack"], st["proto"]
        dict.update(u.memo, st["memo"])
        u.memo.n, u.memo.dropped = st["memo_n"], st["memo_dropped"]
    else:
        u.stack, u.metastack, u.proto = [], [], 0
    u.append = u.stack.append
    read, dispatch = u.read, u.dispatch
    try:
        while True:
            key = read(1)
            if not key:
                raise EOFError
            dispatch[key[0]](u)
    except _Checkpoint:
        cf = u._unframer.current_frame
        state = {"rows": rows, "rets": rets, "days": count[0], "pos": f.tell(),
                 "frame": cf.read() if cf is not None else None,
                 "stack": u.stack, "metastack": u.metastack, "proto": u.proto,
                 "memo": dict(u.memo.items()), "memo_n": u.memo.n,
                 "memo_dropped": u.memo.dropped}
        with open(STATE + ".tmp", "wb") as g:
            pickle.dump(state, g, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(STATE + ".tmp", STATE)
        print(f"checkpoint: {count[0]} days, {len(rows)} events, {len(rets)} symbols, "
              f"byte {f.tell():,}. Run again.")
        return
    except pickle._Stop:
        pass
    print(f"done: {count[0]} days, {len(rows)} events, {len(rets)} symbols, "
          f"memo dropped {u.memo.dropped}, kept {dict.__len__(u.memo)}")
    if not rows:
        sys.exit("no day tuples recognised")
    with open(EVENTS, "w", newline="") as g:
        w = csv.DictWriter(g, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(RETS, "wb") as g:
        pickle.dump(rets, g, protocol=pickle.HIGHEST_PROTOCOL)
    if os.path.exists(STATE):
        os.remove(STATE)


# ------------------------------------------------------------------ report

def _nw_t(xs: list[float], lags: int) -> float:
    n = len(xs)
    if n < 3:
        return float("nan")
    m = sum(xs) / n
    e = [x - m for x in xs]
    g0 = sum(v * v for v in e) / n
    var = g0
    for L in range(1, lags + 1):
        if L >= n:
            break
        gl = sum(e[i] * e[i - L] for i in range(L, n)) / n
        var += 2 * (1 - L / (lags + 1)) * gl
    se = math.sqrt(max(var, 1e-18) / n)
    return m / se


def _load():
    with open(RETS, "rb") as f:
        rets = pickle.load(f)
    events = list(csv.DictReader(open(EVENTS)))
    cal = sorted({d for s in rets.values() for d in s})
    return rets, events, cal


def _universe_mean(rets, cal):
    """Equal-weighted mean return of all symbols with data, per date."""
    tot = {d: 0.0 for d in cal}
    cnt = {d: 0 for d in cal}
    for s in rets.values():
        for d, r in s.items():
            if abs(r) < 1.0:            # ignore split/garbage prints in the benchmark
                tot[d] += r
                cnt[d] += 1
    return {d: tot[d] / cnt[d] for d in cal if cnt[d] >= 100}


def build(rets, events, cal):
    idx = {d: i for i, d in enumerate(cal)}
    um = _universe_mean(rets, cal)
    out = []
    missing = {h: 0 for h in HORIZONS}
    for e in events:
        sym, day = e["symbol"], e["day"]
        if e["n_articles"] == "":
            continue
        s = rets.get(sym)
        i = idx.get(day)
        if s is None or i is None or day not in s:
            for h in HORIZONS:
                missing[h] += 1
            continue
        g = float(e["gap_pct"])
        if g == 0:
            continue
        sign = 1.0 if g > 0 else -1.0
        rec = {"day": day, "symbol": sym, "gap": g, "news": int(float(e["n_articles"])) >= 1,
               "r_gapday": s[day]}
        for h in HORIZONS:
            if i + h >= len(cal):
                missing[h] += 1
                continue
            win = cal[i + 1:i + h + 1]
            if any(d not in s for d in win) or any(d not in um for d in win):
                missing[h] += 1
                continue
            raw = math.prod(1 + s[d] for d in win) - 1
            bench = math.prod(1 + um[d] for d in win) - 1
            rec[f"x{h}"] = sign * (raw - bench) - COST
            rec[f"raw{h}"] = sign * raw - COST
        out.append(rec)
    return out, missing


def _stats(recs, h, key="x"):
    k = f"{key}{h}"
    xs = [r for r in recs if k in r]
    if not xs:
        return None
    by_day: dict[str, list[float]] = {}
    for r in xs:
        by_day.setdefault(r["day"], []).append(r[k])
    series = [sum(v) / len(v) for _, v in sorted(by_day.items())]
    mean_ev = sum(r[k] for r in xs) / len(xs)
    mean_day = sum(series) / len(series)
    t = _nw_t(series, max(h - 1, 0))
    top = sorted((r[k] for r in xs), reverse=True)
    trimmed = top[10:]
    return {"n": len(xs), "days": len(series), "mean_ev": 100 * mean_ev,
            "mean_day": 100 * mean_day, "t": t,
            "ex_top10": 100 * (sum(trimmed) / len(trimmed) if trimmed else float("nan")),
            "win": 100 * sum(1 for r in xs if r[k] > 0) / len(xs)}


def _fmt(label, s):
    if s is None:
        return f"{label:<34} (no events)"
    return (f"{label:<34} n={s['n']:>5} days={s['days']:>3}  mean/event {s['mean_ev']:+7.3f}%  "
            f"mean/day {s['mean_day']:+7.3f}%  t={s['t']:+5.2f}  win {s['win']:4.1f}%  "
            f"ex-top10 {s['ex_top10']:+7.3f}%")


def report() -> None:
    rets, events, cal = _load()
    recs, missing = build(rets, events, cal)
    print(f"calendar {cal[0]} -> {cal[-1]} ({len(cal)} dates), {len(rets)} symbols")
    print(f"events in cache {len(events)}; with news field {sum(1 for e in events if e['n_articles'] != '')}; "
          f"usable {len(recs)}")
    print(f"dropped for missing forward data, by horizon: {missing}")
    news = [r for r in recs if r["news"]]
    nonews = [r for r in recs if not r["news"]]
    print(f"NEWS {len(news)}  NO-NEWS {len(nonews)}\n")
    print("All numbers: signed (long up-gaps, short down-gaps), excess over the equal-weighted "
          "universe, net of 0.20% round trip. t = Newey-West on the per-day series.\n")

    P = PRIMARY
    s_news = _stats(news, P)
    s_nonews = _stats(nonews, P)
    h1 = _stats([r for r in news if r["day"] < H2_START], P)
    h2 = _stats([r for r in news if r["day"] >= H2_START], P)
    print(f"== PRIMARY: NEWS, h = {P} ==")
    print(_fmt("NEWS full", s_news))
    print(_fmt("NEWS H1 (2025-07..12)", h1))
    print(_fmt("NEWS H2 (2026-01..)", h2))
    print(_fmt("NO-NEWS full", s_nonews))
    diff = s_news["mean_ev"] - s_nonews["mean_ev"] if s_news and s_nonews else float("nan")
    print(f"NEWS minus NO-NEWS (per event): {diff:+.3f}%\n")

    c1 = s_news is not None and s_news["mean_ev"] > 0 and s_news["t"] >= 2.0
    c2 = h1 is not None and h2 is not None and h1["mean_ev"] > 0 and h2["mean_ev"] > 0
    c3 = diff > 0
    c4 = s_news is not None and s_news["ex_top10"] > 0
    c5 = s_news is not None and s_news["n"] >= 500
    for i, (ok, txt) in enumerate([(c1, "mean > 0 and t >= 2.0"), (c2, "> 0 in H1 and H2"),
                                   (c3, "NEWS > NO-NEWS"), (c4, "> 0 without top 10 events"),
                                   (c5, ">= 500 NEWS events")], 1):
        print(f"  criterion {i}: {'PASS' if ok else 'FAIL'}  {txt}")
    verdict = all([c1, c2, c3, c4, c5])
    print(f"\nVERDICT: {'PASS' if verdict else 'FAIL'}\n")

    print("== Descriptive (not scored) ==")
    for h in HORIZONS:
        print(_fmt(f"NEWS h={h}", _stats(news, h)))
        print(_fmt(f"NO-NEWS h={h}", _stats(nonews, h)))
    print()
    for lab, grp in (("NEWS", news), ("NO-NEWS", nonews)):
        print(_fmt(f"{lab} up gaps h={P}", _stats([r for r in grp if r["gap"] > 0], P)))
        print(_fmt(f"{lab} down gaps h={P}", _stats([r for r in grp if r["gap"] < 0], P)))
    print()
    print(_fmt(f"NEWS h={P}, raw (no market adj.)", _stats(news, P, "raw")))
    print(_fmt(f"NO-NEWS h={P}, raw", _stats(nonews, P, "raw")))


def robust() -> None:
    """Post-hoc sensitivity, NOT scored. The cache's daily bars are unadjusted, so reverse
    splits in ETPs (ETHD, SQQQ, UVXY, LCID's 1:10) show up as +300% to +990% "returns".
    Shows the same groups with windows holding a daily move >= +100% or <= -50% removed,
    with 1% winsorising, and medians."""
    import statistics as st
    rets, events, cal = _load()
    recs, _ = build(rets, events, cal)
    idx = {d: i for i, d in enumerate(cal)}

    def clean(r, h):
        s, i = rets[r["symbol"]], idx[r["day"]]
        return all(-0.5 < s[d] < 1.0 for d in cal[i + 1:i + h + 1])

    def show(lab, grp, h, filt):
        k = f"x{h}"
        xs = [r for r in grp if k in r and (not filt or clean(r, h))]
        v = sorted(100 * r[k] for r in xs)
        n = len(v)
        lo, hi = v[int(.01 * n)], v[int(.99 * n) - 1]
        byd: dict[str, list[float]] = {}
        for r in xs:
            byd.setdefault(r["day"], []).append(min(max(100 * r[k], lo), hi))
        ser = [st.mean(a) for _, a in sorted(byd.items())]
        w = st.mean(min(max(x, lo), hi) for x in v)
        print(f"{lab:<28} n={n:>5} mean {st.mean(v):+6.2f}%  winsor1% {w:+6.2f}% "
              f"(t={_nw_t(ser, h - 1):+.2f})  median {st.median(v):+6.2f}%  "
              f"win {100 * sum(x > 0 for x in v) / n:4.1f}%")

    news = [r for r in recs if r["news"]]
    nn = [r for r in recs if not r["news"]]
    for filt in (False, True):
        print("== split-like windows removed ==" if filt else "== all usable events ==")
        for h in HORIZONS:
            show(f"NEWS h={h}", news, h, filt)
            show(f"NO-NEWS h={h}", nn, h, filt)
        for lab, grp in (("NEWS", news), ("NO-NEWS", nn)):
            show(f"{lab} up h={PRIMARY}", [r for r in grp if r["gap"] > 0], PRIMARY, filt)
            show(f"{lab} down h={PRIMARY}", [r for r in grp if r["gap"] < 0], PRIMARY, filt)


if __name__ == "__main__":
    if sys.argv[1:2] == ["extract"]:
        extract(sys.argv[2])
    elif sys.argv[1:2] == ["report"]:
        report()
    elif sys.argv[1:2] == ["robust"]:
        robust()
    else:
        print(__doc__)
