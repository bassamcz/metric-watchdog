"""Plain statistical detector and the rule-based context it is compared with.

Watches each metric in total and per segment. Each day is compared with the 28 days before it (no look-ahead):
  day check:  robust z of today against the trailing median and MAD
  week check: the last 7 days' median against the 28 days before them (catches slow drift)
Thresholds were chosen on the tune split only (see METHODOLOGY).
"""
import numpy as np
import pandas as pd

WINDOW = 28
METRICS = ["orders", "revenue"]
DIMS = ["traffic_source", "country"]
Z_DAY = 6.0
Z_WEEK = 5.0


def _mad(w):
    return np.median(np.abs(w - np.median(w))) * 1.4826


def growth(total):
    """Daily growth rate of a metric's total, from the median of the last 28 days vs the 28 before."""
    m = total.shift(1).rolling(WINDOW).median()
    return (m / m.shift(WINDOW)) ** (1 / WINDOW)


def scores(s, rate=1.0):
    """Per-day z scores for one daily series (indexed by day). Only past days feed the baseline.

    The trailing median sits about 14 days in the past (18 for the week check), so it is moved
    forward by the total's growth rate; without that, a growing shop looks like a constant spike."""
    ref = s.shift(1).rolling(WINDOW)
    med, mad = ref.median() * rate ** 14.5, ref.apply(_mad, raw=True)
    ref7 = s.shift(7).rolling(WINDOW)  # the 28 days before the last 7
    med7, week_med = ref7.median() * rate ** 18.5, s.rolling(7).median()  # median: one huge order must not move it
    return pd.DataFrame({"z_day": (s - med) / mad, "z_week": (week_med - med7) / (ref7.apply(_mad, raw=True) * 1.2533 / np.sqrt(7)),
                         "change_day": s / med - 1, "change_week": week_med / med7 - 1})


def series(df):
    """Every watched series: each metric's total, and each metric per segment of each dimension."""
    out = {("total", "all", m): df.groupby("day")[m].sum() for m in METRICS}
    for dim in DIMS:
        wide = df.pivot_table(index="day", columns=dim, values=METRICS, aggfunc="sum")
        out.update({(dim, seg, m): wide[(m, seg)] for m, seg in wide.columns})
    return out


def scored(df, start, end):
    """Scores of every watched series for days in [start, end], one row per (day, series)."""
    all_series = series(df)
    rate = {m: growth(all_series[("total", "all", m)]) for m in METRICS}
    frames = [scores(s, rate[metric]).loc[start:end].assign(dimension=dim, segment=seg, metric=metric)
              for (dim, seg, metric), s in all_series.items()]
    return pd.concat(frames).rename_axis("day").reset_index()


def flag(sc, z_day=None, z_week=None):
    """Rows where either check crosses its threshold."""
    z_day, z_week = z_day or Z_DAY, z_week or Z_WEEK
    return sc[(sc.z_day.abs() > z_day) | (sc.z_week.abs() > z_week)].reset_index(drop=True)


def alerts(df, start, end):
    return flag(scored(df, start, end))


def breakdown(df, metric, day, dim):
    """Per segment of one dimension: today, the trailing 28-day median, and the last 10 days."""
    s = df.pivot_table(index="day", columns=dim, values=metric, aggfunc="sum").loc[:day]
    base = s.iloc[-WINDOW - 1:-1].median()
    return s.iloc[-1], base, s.iloc[-10:]


def rule_context(df, metric, day, dims=("traffic_source", "country")):
    """Deterministic drill-down: the segment with the largest move, and a cause from simple rules."""
    best = None
    for dim in dims:
        today, base, recent = breakdown(df, metric, day, dim)
        for seg in today.index:
            move = today[seg] - base[seg]
            if best is None or abs(move) > abs(best[2]):
                best = (dim, seg, move, today[seg], base[seg], recent[seg])
    dim, seg, move, now, base, recent = best
    if now == 0 and base > 0:
        cause = "broken_data"
    elif move > 0:
        cause = "spike"
    elif (recent.iloc[-8:-3] / base).mean() < 0.9:  # already sliding days ago: a drift, not a sudden drop
        cause = "drift"
    else:
        cause = "drop"
    return {"dimension": dim, "segment": seg, "cause": cause}


def alert_text(df, flagged, day):
    """What the LLM sees for one alert day: the flagged series and every segment's recent days. No labels."""
    lines = [f"Alert day: {day.date()}", "Flagged today:"]
    for r in flagged.itertuples():
        which = "total" if r.dimension == "total" else f"{r.dimension}={r.segment}"
        lines.append(f"- {which} {r.metric}: today {r.change_day:+.0%} vs usual, last 7 days {r.change_week:+.0%}")
    for metric in METRICS:
        lines.append(f"\n{metric} per day, last 10 days oldest first | usual")
        for dim in DIMS:
            today, base, recent = breakdown(df, metric, day, dim)
            for seg in today.index:
                lines.append(f"{dim}={seg}: {' '.join(f'{v:.0f}' for v in recent[seg])} | {base[seg]:.0f}")
    return "\n".join(lines)
