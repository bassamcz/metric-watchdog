import numpy as np
import pandas as pd

import detector
import inject
import scoring


def flat_cells(days=90, level=50.0, seed=0):
    """A synthetic cell table: 2 sources x 2 countries, Poisson noise around a flat level."""
    rng = np.random.default_rng(seed)
    idx = pd.MultiIndex.from_product([pd.date_range("2026-01-01", periods=days), ["Search", "Email"], ["China", "France"]],
                                     names=["day", "traffic_source", "country"])
    df = idx.to_frame(index=False)
    df["orders"] = rng.poisson(level, len(df)).astype(float)
    df["revenue"] = df["orders"] * 60
    return df


def test_injection_lands_only_on_its_segment_and_days():
    df = flat_cells()
    inj = {"cause": "drop", "dimension": "country", "segment": "China", "start": "2026-02-10", "end": "2026-02-12", "factor": 0.5}
    out = inject.apply(df, inj)
    hit = (df.country == "China") & df.day.between("2026-02-10", "2026-02-12")
    assert np.allclose(out.loc[hit, "orders"], df.loc[hit, "orders"] * 0.5)
    assert out.loc[~hit].equals(df.loc[~hit])


def test_drift_slides_linearly_to_its_factor():
    df = flat_cells()
    inj = {"cause": "drift", "dimension": "country", "segment": "China", "start": "2026-02-01", "end": "2026-02-21", "factor": 0.4}
    ratio = (inject.apply(df, inj).orders / df.orders)[(df.country == "China") & df.day.between("2026-02-01", "2026-02-21")]
    assert np.isclose(ratio.max(), 1.0) and np.isclose(ratio.min(), 0.4)


def test_flat_series_stays_quiet_and_an_obvious_spike_fires():
    df = flat_cells()
    assert detector.alerts(df, "2026-02-15", "2026-03-31").empty
    inj = {"cause": "spike", "dimension": "traffic_source", "segment": "Search", "start": "2026-03-10", "end": "2026-03-10", "factor": 4.0}
    al = detector.alerts(inject.apply(df, inj), "2026-02-15", "2026-03-31")
    assert pd.Timestamp("2026-03-10") in set(al.day)


def test_broken_data_rule_names_the_zeroed_segment():
    df = flat_cells()
    inj = {"cause": "broken_data", "dimension": "country", "segment": "France", "start": "2026-03-10", "end": "2026-03-10", "factor": 0.0}
    dfi = inject.apply(df, inj)
    sc = detector.scored(dfi, "2026-03-10", "2026-03-10")
    ctx = detector.rule_context(dfi, sc, detector.flag(sc))
    assert (ctx["dimension"], ctx["segment"], ctx["cause"]) == ("country", "France", "broken_data")


def test_judge_ignores_alarms_that_also_fire_on_clean_data():
    inj = {"start": "2026-03-10", "end": "2026-03-12"}
    row = lambda d, seg: {"day": pd.Timestamp(d), "dimension": "country", "segment": seg, "metric": "orders"}
    clean = pd.DataFrame([row("2026-03-11", "France")])
    alerts = pd.DataFrame([row("2026-03-11", "France"), row("2026-03-13", "China"), row("2026-04-01", "China")])
    hit, first = scoring.judge(alerts, inj, clean)
    assert first == pd.Timestamp("2026-03-13")  # 03-11 is a clean-data alarm; 03-13 is inside the 3-day grace
    assert list(hit) == [False, True, False]


def test_context_scoring_is_exact_match():
    truth = ("country", "Brasil", "drop")
    assert scoring.context_ok({"dimension": "country", "segment": "brasil", "cause": "drop"}, truth)["both"]
    assert not scoring.context_ok({"dimension": "traffic_source", "segment": "Brasil", "cause": "drop"}, truth)["segment"]
    assert not scoring.context_ok({"dimension": "country", "segment": "Brasil", "cause": "drift"}, truth)["both"]
