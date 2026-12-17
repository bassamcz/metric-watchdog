"""Write docs/triage.html (the morning triage screen, holdout incidents and false alarms) and
docs/results.svg (the headline numbers) from results/summary-<model>.json. No API calls."""
import html
import json
import os
import sys

import pandas as pd

import detector
import inject

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = ["deepseek-flash", "claude-sonnet-5-5"]
NAMES = {"deepseek-flash": "DeepSeek V4 Flash", "claude-sonnet-5-5": "Claude Sonnet 5.5"}
CSS = """:root{--bg:#f6f4ee;--card:#fff;--ink:#1f2733;--muted:#6b7585;--line:#e3e0d6;--navy:#1f3a5f;--gold:#d4a017;--bad:#b3412f;--ok:#2e7d32}
@media (prefers-color-scheme:dark){:root{--bg:#12161d;--card:#1a2029;--ink:#e8ebf0;--muted:#97a1b0;--line:#2a313c;--navy:#8fb0d8;--gold:#e0b43a;--bad:#e0705c;--ok:#6cbf70}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 -apple-system,system-ui,sans-serif}
main{max-width:880px;margin:0 auto;padding:28px 16px}h1{font-size:22px;margin:0}h2{font-size:17px;margin:28px 0 10px}
.sub{color:var(--muted);margin:4px 0 18px}.alert{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 18px;margin-bottom:10px;display:grid;grid-template-columns:1fr 220px;gap:14px}
.top{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.day{font-weight:600}.tag{font-size:12px;padding:2px 8px;border-radius:99px;border:1px solid var(--line);color:var(--muted)}
.ctx{margin:6px 0 0;font-size:14px}.why{color:var(--muted);font-size:13px;margin-top:4px}.ok{color:var(--ok)}.no{color:var(--bad)}
svg.spark{width:100%;height:60px}@media (max-width:600px){.alert{grid-template-columns:1fr}}"""


def spark(values):
    v = list(values)
    lo, hi = min(v), max(v) or 1
    pts = " ".join(f"{i * 210 / (len(v) - 1):.0f},{52 - 44 * (x - lo) / ((hi - lo) or 1):.0f}" for i, x in enumerate(v))
    last = pts.split()[-1].split(",")
    return (f'<svg class="spark" viewBox="0 0 220 60"><polyline fill="none" stroke="var(--navy)" stroke-width="2" points="{pts}"/>'
            f'<circle cx="{last[0]}" cy="{last[1]}" r="4" fill="var(--bad)"/></svg>')


def esc(x):
    return html.escape(str(x)).replace("\u2014", ",").replace("\u2013", "-")  # model text: no em or en dashes on a public page


def mark(ok):
    return '<span class="ok">right</span>' if ok else '<span class="no">wrong</span>'


def card(df, day, rule, llm_ctx, truth=None, ok=None):
    seg_dim, seg = (llm_ctx or rule)["dimension"], (llm_ctx or rule)["segment"]
    col = df[df[seg_dim] == seg] if seg_dim in ("traffic_source", "country") else df
    col = col if len(col) else df  # the LLM named no segment (noise): show the total
    s = col.groupby("day")["orders"].sum().loc[:day].iloc[-28:]
    rows = [f'<p class="ctx"><b>Rules:</b> {rule["dimension"]} = {esc((rule["segment"]))}, {rule["cause"]}'
            + (f' ({mark(ok["rule"])})' if ok else "") + "</p>"]
    if llm_ctx:
        rows.append(f'<p class="ctx"><b>LLM:</b> {esc((llm_ctx.get("dimension")))} = {esc((llm_ctx.get("segment")))}, '
                    f'{esc((llm_ctx.get("cause")))}' + (f' ({mark(ok["llm"])})' if ok else "") + "</p>"
                    f'<p class="why">{esc((llm_ctx.get("explanation", "")))}</p>')
    truth_txt = f"Injected: {truth}" if truth else "Nothing injected: a false alarm"
    return (f'<div class="alert"><div><div class="top"><span class="day">{day.date()}</span><span class="tag">{truth_txt}</span></div>'
            f'{"".join(rows)}</div>{spark(s)}</div>')


def results_svg(summaries):
    summary = summaries[0]
    s = next(x for x in summary["splits"] if x["split"] == "holdout")
    rows = s["injections"]
    found = [r for r in rows if r["found"]]
    bars = [(c, sum(r["found"] for r in rows if r["cause"] == c) / sum(r["cause"] == c for r in rows)) for c in inject.CAUSES]
    ctx = [("rules (no LLM)", sum(r["rule_ok"]["both"] for r in found) / len(found))]
    for other in summaries:
        o = [r for r in next(x for x in other["splits"] if x["split"] == "holdout")["injections"] if "llm" in r]
        if o:
            ctx.append((f"LLM, {NAMES.get(other['model'], other['model'])}", sum(r["llm_ok"]["both"] for r in o) / len(o)))
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 300" font-family="-apple-system,system-ui,sans-serif" font-size="13">',
           '<rect width="1100" height="300" rx="18" fill="#FFFFFF" stroke="rgba(20,33,22,.10)"/>',
           '<text x="20" y="28" font-size="15" font-weight="600" fill="#15201A">Detected, by kind of anomaly (holdout)</text>',
           '<text x="380" y="28" font-size="15" font-weight="600" fill="#15201A">Context right: segment and cause</text>']
    bars.sort(key=lambda b: -b[1])  # biggest on top
    ctx.sort(key=lambda b: -b[1])
    for i, (name, v) in enumerate(bars):
        y = 50 + i * 52
        out += [f'<text x="20" y="{y + 16}" fill="#15201A">{name.replace("_", " ")}</text>',
                f'<rect x="120" y="{y}" width="200" height="24" fill="#E9F5DD"/><rect x="120" y="{y}" width="{200 * v:.0f}" height="24" fill="#5DB021"/>',
                f'<text x="{126 + 200 * v:.0f}" y="{y + 17}" fill="#15201A">{100 * v:.0f}%</text>']
    for i, (name, v) in enumerate(ctx):
        y = 50 + i * 52
        out += [f'<text x="380" y="{y + 16}" fill="#15201A">{html.escape(name)}</text>',
                f'<rect x="380" y="{y + 22}" width="300" height="24" fill="#E9F5DD"/><rect x="380" y="{y + 22}" width="{300 * v:.0f}" height="24" fill="{"#9AA39A" if name.startswith("rules") else "#3C7712"}"/>',
                f'<text x="{386 + 300 * v:.0f}" y="{y + 39}" fill="#15201A">{100 * v:.0f}%</text>']
    med = lambda c: pd.Series([r["days_to_detect"] for r in found if r["cause"] == c]).median()
    nums = [("Caught", f"{len(found)} of {len(rows)}"),
            ("Days to catch, median", ", ".join(f"{c.replace('_', ' ')} {med(c):.0f}" for c in ("spike", "broken_data", "drop", "drift"))),
            ("False alarm days", f"{30 * len(s['clean_false_days']) / s['days']:.1f} per 30 days"),
            ("Holdout", f"{len(rows)} anomalies, {s['days']} days")]
    out += ['<line x1="740" y1="20" x2="740" y2="250" stroke="rgba(20,33,22,.10)"/>',
            '<text x="770" y="28" font-size="15" font-weight="600" fill="#15201A">The numbers</text>']
    for i, (k, v) in enumerate(nums):
        y = 66 + i * 50
        out += [f'<text x="770" y="{y}" fill="#717C70" font-size="12">{k}</text>',
                f'<text x="770" y="{y + 22}" fill="#15201A" font-size="{15 if len(v) > 20 else 19}" font-weight="700">{v}</text>']
    out.append(f'<text x="20" y="290" fill="#717C70">{len(rows)} injected anomalies, {len(found)} detected; context scored on the detected ones by exact match.</text></svg>')
    open(os.path.join(HERE, "docs", "results.svg"), "w").write("\n".join(out))


def main(model):
    summary = json.load(open(os.path.join(HERE, "results", f"summary-{model}.json")))
    others = [json.load(open(os.path.join(HERE, "results", f"summary-{m}.json"))) for m in MODELS if m != model
              and os.path.exists(os.path.join(HERE, "results", f"summary-{m}.json"))]
    df, sp = inject.load(), inject.splits()["holdout"]
    s = next(x for x in summary["splits"] if x["split"] == "holdout")
    injs = {i["id"]: i for i in sp["injections"]}
    cards = []
    for r in s["injections"]:
        if not r["found"]:
            continue
        inj = injs[r["id"]]
        day = pd.Timestamp(inj["start"]) + pd.Timedelta(days=r["days_to_detect"])
        ok = {"rule": r["rule_ok"]["both"], "llm": r.get("llm_ok", {}).get("both")}
        cards.append(card(inject.apply(df, inj), day, r["rule"], r.get("llm"), f'{inj["cause"].replace("_", " ")}, {inj["segment"]}', ok))
    false = [card(df, pd.Timestamp(f["day"]), f["rule"], f["llm"]) for f in s["clean_false_days"]]
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Metric Watchdog triage</title><style>{CSS}</style></head><body><main><h1>Morning triage, holdout split</h1>'
            f'<p class="sub">LLM: {summary["model"]}. Each card is the first day the detector caught an injected anomaly, with the rule and LLM context scored '
            f'against what was injected. Line: the named segment\'s orders, last 28 days.</p>'
            f'<h2>Caught incidents ({len(cards)})</h2>{"".join(cards)}<h2>False alarms on clean data ({len(false)})</h2>{"".join(false)}'
            f'</main></body></html>')
    open(os.path.join(HERE, "docs", "triage.html"), "w").write(page)
    results_svg([summary] + others)
    print("wrote docs/triage.html and docs/results.svg")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "claude-sonnet-5-5")
