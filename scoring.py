"""Score alerts against the injected truth. Shared by eval.py and the tests."""
import pandas as pd

GRACE = 3  # an alert up to 3 days after an injection ends still counts as catching it


def judge(alerts, inj, clean):
    """Alert days (the unit an analyst triages), marked true when inside the injection plus grace AND
    carrying a flag the clean data does not have. A chance alarm that happens to land in the window
    is not a catch.

    Returns (Series day -> hit, first true day or None)."""
    lo, hi = pd.Timestamp(inj["start"]), pd.Timestamp(inj["end"]) + pd.Timedelta(days=GRACE)
    key = ["day", "dimension", "segment", "metric"]
    new = alerts.merge(clean[key], on=key, how="left", indicator=True)
    new = set(new.loc[new._merge == "left_only", "day"])
    days = sorted(alerts["day"].unique())
    hit = pd.Series([lo <= d <= hi and d in new for d in days], index=pd.DatetimeIndex(days), dtype=bool)
    return hit, (hit[hit].index[0] if hit.any() else None)


def days_to_detect(first, inj):
    return (first - pd.Timestamp(inj["start"])).days


def context_ok(ctx, truth):
    """Exact match on (dimension, segment) and on cause. No LLM judge."""
    dim, seg, cause = truth
    s = ctx.get("dimension") == dim and str(ctx.get("segment", "")).lower() == seg.lower()
    c = ctx.get("cause") == cause
    return {"segment": s, "cause": c, "both": s and c, "kept": ctx.get("real_issue") is not False}
