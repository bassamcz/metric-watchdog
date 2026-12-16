"""Score the detector, the rule context and the LLM context against the injected truth.

Runs offline: LLM replies come from results/llm_cache.json (LIVE=1 fills gaps through the API).
Prints the numbers and writes results/summary.json.
"""
import json
import os
import statistics
import sys

import detector
import inject
import llm
import scoring

HERE = os.path.dirname(os.path.abspath(__file__))


def run_split(df, name, sp):
    start, end = sp["score_window"]
    days = (inject.pd.Timestamp(end) - inject.pd.Timestamp(start)).days + 1
    clean_sc = detector.scored(df, start, end)
    clean = detector.flag(clean_sc)
    rows = []
    for inj in sp["injections"]:
        dfi = inject.apply(df, inj)
        sc = detector.scored(dfi, start, end)
        al = detector.flag(sc)
        hit, first = scoring.judge(al, inj, clean)
        r = {"id": inj["id"], "cause": inj["cause"], "segment": inj["segment"], "found": first is not None,
             "tp_days": int(hit.sum()), "fp_days": int((~hit).sum())}
        if first is not None:
            truth = (inj["dimension"], inj["segment"], inj["cause"])
            r["days_to_detect"] = scoring.days_to_detect(first, inj)
            rule = detector.rule_context(dfi, sc[sc.day == first], al[al.day == first])
            r["rule_ok"] = scoring.context_ok(rule, truth)
            r["rule"] = rule
            ctx = llm.context(detector.alert_text(dfi, al[al.day == first], first))
            if ctx is not None:
                r["llm"] = ctx
                r["llm_ok"] = scoring.context_ok(ctx, truth)
        rows.append(r)
    false_days = []
    for d in sorted(clean.day.unique()):
        ctx = llm.context(detector.alert_text(df, clean[clean.day == d], d))
        rule = detector.rule_context(df, clean_sc[clean_sc.day == d], clean[clean.day == d])
        false_days.append({"day": str(d.date()), "rule": rule, "llm": ctx})
    return {"split": name, "days": days, "injections": rows, "clean_false_days": false_days}


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "n/a"


def report(s):
    rows, found = s["injections"], [r for r in s["injections"] if r["found"]]
    tp, fp = sum(r["tp_days"] for r in rows), sum(r["fp_days"] for r in rows)
    print(f"\n== {s['split']}: {len(rows)} injected anomalies, {s['days']} days each ==")
    print(f"recall            {pct(len(found), len(rows))}")
    for c in inject.CAUSES:
        sub = [r for r in rows if r["cause"] == c]
        ttd = [r["days_to_detect"] for r in sub if r["found"]]
        print(f"  {c:12}    {pct(sum(r['found'] for r in sub), len(sub)):12} median days to detect "
              f"{statistics.median(ttd) if ttd else '-'}")
    print(f"precision (days)  {pct(tp, tp + fp)}   one incident per {s['days']}-day period")
    n_false = len(s["clean_false_days"])
    print(f"false alarm days  {n_false} in {s['days']} clean days ({30 * n_false / s['days']:.1f} per 30 days)")
    print(f"context, detected anomalies: segment and cause both right")
    print(f"  rules           {pct(sum(r['rule_ok']['both'] for r in found), len(found))}"
          f"   segment {sum(r['rule_ok']['segment'] for r in found)}, cause {sum(r['rule_ok']['cause'] for r in found)}")
    rule_dis = sum(f["rule"]["real_issue"] is False for f in s["clean_false_days"])
    rule_kept = sum(r["rule_ok"]["kept"] for r in found)
    print(f"rules triage      keeps {pct(rule_kept, len(found))} of real incidents, dismisses {pct(rule_dis, n_false)} false alarm days")
    with_llm = [r for r in found if "llm" in r]
    if not with_llm:
        print(f"  LLM             not run ({llm.MODEL} replies not cached; LIVE=1 to call the API)")
        return
    print(f"  LLM {llm.MODEL:11} {pct(sum(r['llm_ok']['both'] for r in with_llm), len(with_llm))}"
          f"   segment {sum(r['llm_ok']['segment'] for r in with_llm)}, cause {sum(r['llm_ok']['cause'] for r in with_llm)}")
    kept = sum(r["llm"].get("real_issue") is not False for r in with_llm)
    judged = [f for f in s["clean_false_days"] if f["llm"]]
    dismissed = sum(f["llm"].get("real_issue") is False for f in judged)
    print(f"LLM triage        keeps {pct(kept, len(with_llm))} of real incidents, dismisses {pct(dismissed, len(judged))} false alarm days")


def main():
    df, splits = inject.load(), inject.splits()
    names = sys.argv[1:] or ["tune", "holdout"]
    out = [run_split(df, n, splits[n]) for n in names]
    for s in out:
        report(s)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    json.dump({"model": llm.MODEL, "splits": out}, open(os.path.join(HERE, "results", f"summary-{llm.MODEL}.json"), "w"),
              indent=1, default=str)


if __name__ == "__main__":
    main()
