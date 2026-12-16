"""Known anomalies, injected into data/daily.csv so detection can be scored against the truth.

`python inject.py freeze` writes injections.yaml once. It is committed before any detector code,
so the test set cannot be shaped around the detector (git log shows the order).
"""
import os
import random
import sys

import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
METRICS = ["orders", "revenue"]
DIMS = ["traffic_source", "country"]
BIG = {"traffic_source": ["Search", "Organic"], "country": ["China", "United States", "Brasil"]}  # >= 10% of orders
ANY = {"traffic_source": ["Search", "Organic", "Facebook", "Email"],
       "country": ["China", "United States", "Brasil", "South Korea", "France", "United Kingdom"]}  # >= 5%
# Each split is scored on its own days; injections start inside it with room for the longest one (drift, 21 days).
SPLITS = {"tune": dict(seed=1, per_type=6, first="2026-01-20", last="2026-05-05", score=("2026-01-15", "2026-05-31")),
          "holdout": dict(seed=2, per_type=10, first="2026-06-05", last="2026-11-05", score=("2026-06-01", "2026-11-30"))}
CAUSES = ["drop", "spike", "drift", "broken_data"]


def load():
    return pd.read_csv(os.path.join(HERE, "data", "daily.csv"), parse_dates=["day"], dtype={m: float for m in METRICS})


def sample(rng, cause, first, last):
    pool = BIG if cause in ("drop", "drift", "broken_data") else ANY
    dim = rng.choice(DIMS)
    seg = rng.choice(pool[dim])
    start = pd.Timestamp(first) + pd.Timedelta(days=rng.randrange((pd.Timestamp(last) - pd.Timestamp(first)).days + 1))
    days, factor = {"drop": (rng.randint(5, 10), round(rng.uniform(0.3, 0.7), 2)),
                    "spike": (1, round(rng.uniform(2.0, 4.0), 2)),
                    "drift": (21, round(rng.uniform(0.3, 0.6), 2)),  # linear slide to this factor, then back to normal
                    "broken_data": (rng.randint(1, 2), 0.0)}[cause]  # segment missing from the load
    return {"cause": cause, "dimension": dim, "segment": seg, "start": str(start.date()),
            "end": str((start + pd.Timedelta(days=days - 1)).date()), "factor": factor}


def freeze():
    out = {}
    for name, s in SPLITS.items():
        rng = random.Random(s["seed"])
        out[name] = {"score_window": list(s["score"]),
                     "injections": [dict(id=f"{name}-{i:02d}", **sample(rng, c, s["first"], s["last"]))
                                    for i, c in enumerate(c for c in CAUSES for _ in range(s["per_type"]))]}
    path = os.path.join(HERE, "injections.yaml")
    if os.path.exists(path):
        sys.exit("injections.yaml exists and is frozen; delete it by hand only if you mean to start over.")
    yaml.safe_dump(out, open(path, "w"), sort_keys=False)
    print(f"wrote {path}")


def splits():
    return yaml.safe_load(open(os.path.join(HERE, "injections.yaml")))


def apply(df, inj):
    """Copy of df with one injection applied to every metric of the segment's rows."""
    df = df.copy()
    start, end = pd.Timestamp(inj["start"]), pd.Timestamp(inj["end"])
    rows = (df[inj["dimension"]] == inj["segment"]) & df["day"].between(start, end)
    if inj["cause"] == "drift":
        n = (end - start).days
        mult = 1 - (1 - inj["factor"]) * (df.loc[rows, "day"] - start).dt.days / n
    else:
        mult = inj["factor"]
    for m in METRICS:
        df.loc[rows, m] = df.loc[rows, m] * mult
    return df


def totals(df):
    return df.groupby("day")[METRICS].sum()


if __name__ == "__main__" and sys.argv[1:] == ["freeze"]:
    freeze()
