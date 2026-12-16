import pandas as pd

import dashboard
import detector
import inject

CFG = dashboard.load_config(local=False)  # the committed config, not the app's local one
DF = dashboard.load_source(CFG)


def demo(inj_id="holdout-03", day="2026-09-25"):
    inj = {i["id"]: i for s in inject.splits().values() for i in s["injections"]}[inj_id]
    return dashboard.build(CFG, inject.apply(DF, inj), pd.Timestamp(day)), pd.Timestamp(day)


def test_board_red_means_exactly_what_the_detector_flags():
    (sc, flagged, alerts), day = demo()
    assert flagged.equals(detector.flag(sc))  # the board adds no rule of its own
    today = flagged[flagged.day == day]
    assert list(zip(today.dimension, today.segment, today.metric)) == [("country", "United States", "orders")]
    html = dashboard.page(CFG, sc, flagged, alerts, day, "holdout-03")
    assert html.count("Off 7 days</span>") == 1 and "Outside band</span>" not in html  # US row, 7-day check only


def test_chat_message_tags_only_the_owners_of_flagged_metrics():
    (_, _, alerts), day = demo()
    a = next(x for x in alerts if x["day"] == day)
    assert a["chat"].startswith("@jana we have an issue here")
    assert "@tomas" not in a["chat"]


def test_quiet_day_digest_says_all_normal():
    day = DF.day.max()
    sc, _, _ = dashboard.build(CFG, DF, day)
    assert "all normal" in dashboard.digest(CFG, sc, day)


def test_nothing_is_sent_without_a_webhook():
    assert dashboard.send(CFG, "hello") is False


def test_thresholds_from_config_reach_the_flags():
    (sc, flagged, _), _ = demo()
    try:
        detector.Z_DAY = 3.0
        assert len(detector.flag(sc)) > len(flagged)
    finally:
        detector.Z_DAY = CFG["detector"]["z_day"]
