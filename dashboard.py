"""Metric Watchdog board: one self-contained HTML page from watchdog.yaml.

  python dashboard.py                      board for the last day in the data -> docs/dashboard.html
  python dashboard.py --date 2026-09-25    board as of that morning ("yesterday" = that day)
  python dashboard.py --demo holdout-03    plant one anomaly from the frozen test set and show its first caught day
  python dashboard.py digest               print the morning digest (for a daily cron job)
  python dashboard.py --send               also post the chat messages to every chat webhook that is set

A tile, segment or alert is red exactly when detector.flag fires: the same rule the eval scores.
AI summaries are read from results/llm_cache.json; this script never calls an AI API.
"""
import argparse
import html
import json
import os
import urllib.request

import pandas as pd
import yaml

import detector
import inject
import llm

HERE = os.path.dirname(os.path.abspath(__file__))
LOOKBACK = 14  # days of alerts in the list


LOCAL = os.path.join(HERE, "watchdog.local.yaml")  # written by the app's setup screen; git-ignored, may hold webhooks


def load_config(path=os.path.join(HERE, "watchdog.yaml"), local=True):
    cfg = yaml.safe_load(open(path))
    if local and os.path.exists(LOCAL):
        cfg.update(yaml.safe_load(open(LOCAL)) or {})  # top-level sections in the local file win
    detector.METRICS = [m["column"] for m in cfg["metrics"]]
    detector.DIMS = list(cfg["dimensions"])
    detector.Z_DAY, detector.Z_WEEK = cfg["detector"]["z_day"], cfg["detector"]["z_week"]
    llm.MODEL = cfg["ai"]["model"]
    return cfg


def load_source(cfg):
    src = cfg["source"]
    if src["type"] == "csv":
        df = pd.read_csv(os.path.join(HERE, src["path"]))
    elif src["type"] == "duckdb":
        import duckdb
        df = duckdb.connect(os.path.expanduser(src["path"]), read_only=True).execute(src["sql"]).df()
    elif src["type"] == "postgres":  # shortcut: untested, no Postgres here; reads through DuckDB's postgres extension
        import duckdb
        con = duckdb.connect()
        con.execute("INSTALL postgres; LOAD postgres")
        con.execute(f"ATTACH '{src['path']}' AS pg (TYPE postgres, READ_ONLY)")
        df = con.execute(src["sql"]).df()
    else:
        raise ValueError(f"unknown source type {src['type']!r}: use csv, duckdb or postgres")
    df = df.rename(columns={src.get("day_column", "day"): "day"})
    missing = [c for c in ["day"] + list(cfg["dimensions"]) + detector.METRICS if c not in df.columns]
    if missing:
        raise ValueError(f"Connected, but these columns are missing: {', '.join(missing)}. Found: {', '.join(df.columns)}.")
    df["day"] = pd.to_datetime(df["day"]).astype("datetime64[ns]")  # duckdb gives microseconds
    for m in detector.METRICS:
        df[m] = df[m].astype(float)
    return df


def esc(x):
    return html.escape(str(x)).replace("\u2014", ",").replace("\u2013", "-")  # model text: no em or en dashes


def fmt(v, unit):
    return f"${v:,.0f}" if unit == "USD" else f"{v:,.0f}"


def pct(v):
    return "n/a" if pd.isna(v) else f"{v:+.0%}"


def where(r):
    return "in total" if r.dimension == "total" else f"for {r.dimension.replace('_', ' ')} {r.segment}"


# ---------- what happened ----------

def build(cfg, df, day):
    start = day - pd.Timedelta(days=27)
    sc = detector.scored(df, start, day)
    flagged = detector.flag(sc)
    metrics = {m["column"]: m for m in cfg["metrics"]}
    recent = flagged[flagged.day > day - pd.Timedelta(days=LOOKBACK)]
    alerts = []
    for d in sorted(recent.day.unique(), reverse=True):
        rows = flagged[flagged.day == d]
        rule = detector.rule_context(df, sc[sc.day == d], rows)
        body = detector.alert_text(df, rows, d)
        ai = llm.context(body, live=False)
        owners = [metrics[m]["owner"] for m in dict.fromkeys(rows.metric)]
        alerts.append({"id": str(pd.Timestamp(d).date()), "day": pd.Timestamp(d), "rows": rows, "rule": rule, "ai": ai,
                       "owners": owners, "prompt": ai_prompt(cfg, body), "chat": chat_message(cfg, d, rows, rule, ai, owners)})
    return sc, flagged, alerts


def move(r):
    """The change that fired: yesterday's if the day check fired, else the last 7 days'."""
    day = abs(r.z_day) > detector.Z_DAY
    return (r.change_day, "yesterday") if day else (r.change_week, "over the last 7 days")


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def headline(rows):
    """The flagged series with the biggest relative move, in words."""
    r = rows.loc[rows[["change_day", "change_week"]].abs().max(axis=1).idxmax()]
    change, span = move(r)
    return f"{r.metric.capitalize()} {where(r)} {pct(change)} {span}"


def chat_message(cfg, day, rows, rule, ai, owners):
    tags = " ".join(o["handle"] for o in owners)
    lines = [f"{tags} we have an issue here: {headline(rows)} ({pd.Timestamp(day).date()})."]
    for r in rows.itertuples():
        lines.append(f"- {r.metric} {where(r)}: {fmt(r.value, '')} vs usual {fmt(r.usual, '')} ({pct(r.change_day)})")
    summary = ai["explanation"] if ai else f"Rules point at {rule['dimension']} {rule['segment']}, looks like a {rule['cause'].replace('_', ' ')}."
    lines.append(f"What it looks like: {summary}")
    lines.append("Details and a ready prompt for your AI are on the Metric Watchdog board.")
    return "\n".join(lines)


def ai_prompt(cfg, body):
    defs = "\n".join(f"- {m['column']}: {m['definition']}" for m in cfg["metrics"])
    return (f"I run a daily metrics watchdog. It flagged the numbers below as outside their normal band.\n\n{body}\n\n"
            f"Where the data comes from: {cfg['source']['description']}.\nMetric definitions:\n{defs}\n"
            f"Breakdowns available: {', '.join(cfg['dimensions'])}.\n\n"
            "Help me find the cause and the fix. Tell me: which segment is driving this, whether it looks like a real "
            "change or a data problem (missing or duplicated load, tracking change), the first three queries or checks "
            "I should run to confirm it, and what to fix if your guess is right.")


def digest(cfg, sc, day):
    today = detector.flag(sc[sc.day == day])
    n = len(sc[sc.day == day])
    if today.empty:
        return f"Morning digest for {day.date()}: all normal. {n} numbers checked, every one inside its normal band."
    labels = {m["column"]: m for m in cfg["metrics"]}
    lines = [f"Morning digest for {day.date()}: {len(today)} of {n} numbers need{'s' if len(today) == 1 else ''} a look."]
    for r in today.itertuples():
        change, span = move(r)
        lines.append(f"- {labels[r.metric]['label']} {where(r)} is {'up' if change > 0 else 'down'} {abs(change):.0%} {span}. "
                     f"Yesterday {fmt(r.value, labels[r.metric]['unit'])} vs usual {fmt(r.usual, labels[r.metric]['unit'])}. "
                     f"Owner {labels[r.metric]['owner']['handle']}.")
    lines.append("Everything else is inside its normal band.")
    return "\n".join(lines)


CHANNELS = {"slack_webhook": "Slack", "teams_webhook": "Teams", "google_chat_webhook": "Google Chat"}


def payload(channel, text):
    if channel == "teams_webhook":  # Teams Workflows webhooks post Adaptive Cards from an attachments list
        card = {"type": "AdaptiveCard", "version": "1.4", "body": [{"type": "TextBlock", "text": text, "wrap": True}]}
        return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}
    return {"text": text}  # Slack and Google Chat incoming webhooks


def send(cfg, text):
    """Post to every chat webhook that is set. Returns whether any was set."""
    sent = False
    for name in CHANNELS:
        url = cfg["chat"].get(name) or ""
        if url:
            req = urllib.request.Request(url, json.dumps(payload(name, text)).encode(), {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10)
            sent = True
    return sent


# ---------- the page ----------

def spark(s, usual, spread, status, unit, weeks=8):
    """The metric's last 8 weeks inside its normal band, with axis, dates, the usual line and the last 7 days shaded."""
    s, usual, spread = s.tail(7 * weeks), usual.tail(7 * weeks), spread.tail(7 * weeks)
    v, mid = list(s), list(usual)
    lo, hi = [max(0, u - detector.Z_DAY * d) for u, d in zip(usual, spread)], [u + detector.Z_DAY * d for u, d in zip(usual, spread)]
    W, H, L, R, T, B = 560, 182, 52, 14, 26, 24
    top = max(v + [x for x in hi if pd.notna(x)]) * 1.05
    x = lambda i: L + (W - L - R) * i / (len(v) - 1)
    y = lambda val: T + (H - T - B) * (1 - val / (top or 1))
    col = {"ok": "#5DB021", "watch": "#E2A017", "alert": "#E3622A"}[status]
    idx = [i for i in range(len(v)) if pd.notna(hi[i])]
    band = " ".join(f"{x(i):.1f},{y(min(top, hi[i])):.1f}" for i in idx) + " " + " ".join(f"{x(i):.1f},{y(lo[i]):.1f}" for i in reversed(idx))
    line = " ".join(f"{'M' if i == 0 else 'L'}{x(i):.1f} {y(a):.1f}" for i, a in enumerate(v))
    usual_line = " ".join(f"{'M' if k == 0 else 'L'}{x(i):.1f} {y(mid[i]):.1f}" for k, i in enumerate(idx))
    grid = "".join(f'<line x1="{L}" y1="{y(g):.1f}" x2="{W - R}" y2="{y(g):.1f}" stroke="rgba(20,33,22,.07)"/>'
                   f'<text x="{L - 8}" y="{y(g) + 4:.1f}" text-anchor="end">{fmt(g, unit)}</text>' for g in (0, top / 2, top * .95))
    d = lambda i: s.index[i].strftime("%b %-d")
    dates = (f'<text x="{x(0):.1f}" y="{H - 6}">{d(0)}</text><text x="{x(len(v) // 2):.1f}" y="{H - 6}" text-anchor="middle">{d(len(v) // 2)}</text>'
             f'<text x="{x(len(v) - 1):.1f}" y="{H - 6}" text-anchor="end">{d(len(v) - 1)}</text>')
    wk = x(len(v) - 7)
    return (f'<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-label="Last {weeks} weeks against the normal band">'
            f'{grid}<polygon points="{band}" fill="#E9F5DD"/>'
            f'<rect x="{wk:.1f}" y="{T}" width="{x(len(v) - 1) - wk:.1f}" height="{H - T - B}" fill="#FCECDF" opacity=".55"/>'
            f'<text x="{(wk + x(len(v) - 1)) / 2:.1f}" y="{T - 8}" text-anchor="middle" fill="#B4481C">last 7 days</text><text x="{x(idx[0]) + 4:.1f}" y="{y(min(top, hi[idx[0]])) - 5:.1f}" fill="#3C7712">normal band</text>'
            f'<path d="{usual_line}" fill="none" stroke="#3C7712" stroke-dasharray="4 4" opacity=".55"/>'
            f'<text x="{x(1):.1f}" y="{y(min(lo[idx[0]:idx[0] + 6])) + 14:.1f}" fill="#3C7712">usual {fmt(mid[-1], unit)}, dashed</text>'
            f'<path d="{line}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<circle cx="{x(len(v) - 1):.1f}" cy="{y(v[-1]):.1f}" r="4.5" fill="{col}" stroke="#fff" stroke-width="2"/>{dates}</svg>')


def chip(status, word=None):
    word = word or {"ok": "Normal", "watch": "Look at segments", "alert": "Outside band"}[status]
    return f'<span class="stat {status}"><span class="dt"></span>{word}</span>'


def tiles(cfg, sc, flagged, day):
    out = []
    for m in cfg["metrics"]:
        col = m["column"]
        t = sc[(sc.dimension == "total") & (sc.metric == col)].set_index("day")
        r = t.loc[day]
        today = flagged[(flagged.day == day) & (flagged.metric == col)]
        status = "alert" if (today.dimension == "total").any() else "watch" if len(today) else "ok"
        lo, hi = max(0, r.usual - detector.Z_DAY * r.spread), r.usual + detector.Z_DAY * r.spread
        cls = "dn" if r.change_day < 0 else "up"
        out.append(f'''<div class="tile rise"><div class="th"><div><div class="tname">{esc(m["label"])}</div>
<div class="tmeta">{esc(m["definition"])} &middot; owner <b>{esc(m["owner"]["name"])}</b></div></div>{chip(status)}</div>
<div class="tval">{fmt(r.value, m["unit"])}<span class="u">yesterday</span></div>
<div class="tvs"><span class="chg {cls}">{pct(r.change_day)}</span> vs usual {fmt(r.usual, m["unit"])}</div>
{spark(t.value.loc[:day], t.usual.loc[:day], t.spread.loc[:day], status, m["unit"])}
<div class="tfoot"><span class="hchip"><span class="d"></span>normal band {fmt(lo, m["unit"])} to {fmt(hi, m["unit"])}</span>
<span class="hchip"><span class="d{' warn' if len(today) else ''}"></span>{len(today)} flagged</span></div></div>''')
    return "\n".join(out)


def breakdowns(cfg, sc, flagged, day):
    out = []
    first = cfg["metrics"][0]["column"]
    for dim, label in cfg["dimensions"].items():
        rows = []
        part = sc[(sc.day == day) & (sc.dimension == dim)]
        for seg in sorted(part.segment.unique(), key=lambda s: -part[(part.segment == s) & (part.metric == first)].value.sum()):
            cells, worst, word = [], "ok", None
            for m in cfg["metrics"]:
                r = part[(part.segment == seg) & (part.metric == m["column"])].iloc[0]
                hit = ((flagged.day == day) & (flagged.dimension == dim) & (flagged.segment == seg) & (flagged.metric == m["column"])).any()
                if hit:
                    worst = "alert"
                    word = word if word == "Outside band" else ("Outside band" if move(r)[1] == "yesterday" else "Off 7 days")
                cells.append(f'<td class="mono">{fmt(r.value, m["unit"])}</td><td class="mono muted">{fmt(r.usual, m["unit"])}</td>'
                             f'<td class="mono {"neg" if r.change_day < 0 else "pos"}">{pct(r.change_day)}</td>')
            rows.append(f'<tr><td>{esc(seg)}</td>{"".join(cells)}<td>{chip(worst, word)}</td></tr>')
        heads = "".join(f'<th>{esc(m["label"])}</th><th>usual</th><th>change</th>' for m in cfg["metrics"])
        out.append(f'<div class="tile bd"><h3>{esc(label)}</h3><div class="tablewrap"><table><thead><tr><th></th>{heads}<th></th></tr></thead>'
                   f'<tbody>{"".join(rows)}</tbody></table></div></div>')
    return "\n".join(out)


def alert_list(alerts):
    if not alerts:
        return '<div class="tile empty">No alerts in the last 14 days. Everything stayed inside its normal band.</div>'
    out = []
    for a in alerts:
        rule = a["rule"]
        cause = (a["ai"] or rule)["cause"].replace("_", " ")
        out.append(f'''<div class="tile arow rise" tabindex="0" role="button" data-alert="{a["id"]}" aria-label="Open alert from {a["id"]}">
<div class="th"><div><div class="tname">{esc(headline(a["rows"]))}</div>
<div class="tmeta">{a["id"]} &middot; {plural(len(a["rows"]), "number")} flagged &middot; owners <b>{esc(" ".join(o["handle"] for o in a["owners"]))}</b></div></div>
<span class="stat alert"><span class="dt"></span>{esc(cause)}?</span></div>
<div class="tfoot"><span class="hchip"><span class="d{' warn' if not a["ai"] else ''}"></span>{"AI summary ready" if a["ai"] else "rules only, no AI summary cached"}</span>
<span class="open">open<span class="arr"></span></span></div></div>''')
    return "\n".join(out)


def alert_panels(alerts):
    out = []
    for a in alerts:
        ai, rule = a["ai"], a["rule"]
        summary = (f'<p class="big">{esc(ai["explanation"])}</p><p class="cs">AI ({esc(llm.MODEL)}): {esc(ai.get("dimension"))} '
                   f'{esc(ai.get("segment"))}, {esc(ai.get("cause"))}. Rules: {esc(rule["dimension"])} {esc(rule["segment"])}, {esc(rule["cause"])}.</p>'
                   if ai else f'<p class="big">No AI summary cached for this day. The rules point at {esc(rule["dimension"].replace("_", " "))} '
                   f'{esc(rule["segment"])}, which looks like a {esc(rule["cause"].replace("_", " "))}.</p>'
                   f'<p class="cs">The board never calls an AI on its own. Use the prompt below with your own AI.</p>')
        rows = "".join(f'<tr><td>{esc(r.metric)} {esc(where(r))}</td><td class="mono">{fmt(r.value, "")}</td>'
                       f'<td class="mono muted">{fmt(r.usual, "")}</td><td class="mono {"neg" if r.change_day < 0 else "pos"}">{pct(r.change_day)}</td>'
                       f'<td class="mono">{pct(r.change_week)}</td></tr>' for r in a["rows"].itertuples())
        out.append(f'''<div class="panel" id="alert-{a["id"]}" hidden><div class="shell"><div class="summary col">
<div class="ptop"><div><span class="eyebrow coral">Alert &middot; {a["id"]}</span><h2>{esc(headline(a["rows"]))}</h2></div>
<a class="pill ghost" href="#">Back to the board</a></div>
<div class="sec-h"><span class="t">What happened</span><span class="ln"></span></div>{summary}
<div class="tablewrap"><table><thead><tr><th>Number</th><th>yesterday</th><th>usual</th><th>day</th><th>last 7 days</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="sec-h"><span class="t">Copy for your AI</span><span class="ln"></span></div>
<div class="copyrow"><button class="pill" type="button" data-copy="prompt-{a["id"]}">Copy for your AI</button>
<span class="cs">The issue, the numbers and where to look, ready to paste into your own AI.</span></div>
<details class="peek"><summary>See what gets copied</summary><pre class="box" id="prompt-{a["id"]}">{esc(a["prompt"])}</pre></details>
<div class="sec-h"><span class="t">Message for the team chat</span><span class="ln"></span></div>
<pre class="box chat" id="chat-{a["id"]}">{esc(a["chat"])}</pre>
<button class="pill ghost" type="button" data-copy="chat-{a["id"]}">Copy message</button>
<p class="cs">Sending is off: no chat webhook is set in watchdog.yaml, so this message is written but not posted.</p>
</div></div></div>''')
    return "\n".join(out)


EXTRA_CSS = """
h2{font-family:var(--disp);font-size:26px;font-weight:700;letter-spacing:-.02em;margin:10px 0 0}
h3{font-family:var(--disp);font-size:15.5px;font-weight:600;margin:0 0 10px}
.cs{color:var(--soft2);font-size:12.5px;margin:6px 0 12px}.big{font-size:16px;line-height:1.6;margin:4px 0 6px;max-width:75ch}
.summary.col{flex-direction:column;align-items:stretch;gap:6px}.ptop{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:flex-start;margin-bottom:18px}
.eyebrow.coral{color:var(--coral-ink);background:var(--coral-wash)}
.tablewrap{overflow-x:auto;margin-bottom:8px}table{border-collapse:collapse;width:100%;font-size:13px}
th{font-size:11px;font-weight:600;color:var(--soft2);text-align:left;padding:6px 7px;border-bottom:1px solid var(--line)}
td{padding:7px 7px;border-bottom:1px solid var(--line2);white-space:nowrap}.muted{color:var(--soft2)}.neg{color:var(--coral-ink)}.pos{color:var(--green-ink)}
.bd{cursor:default;flex:1 1 520px}.bd:hover{transform:none;box-shadow:var(--shadow);border-color:var(--line)}
.alist{display:flex;flex-direction:column;gap:12px}.empty{cursor:default;color:var(--soft2)}
.box{background:#FAFCF8;border:1px solid var(--line);border-radius:12px;padding:14px 16px;font-family:var(--mono);font-size:12px;
  white-space:pre-wrap;max-height:260px;overflow:auto;margin:0 0 10px}.chat{font-family:var(--body);font-size:13.5px;max-height:none}
.pill{align-self:flex-start;font:600 13px var(--body);color:#fff;background:var(--green-ink);border:0;border-radius:100px;padding:9px 18px;
  cursor:pointer;text-decoration:none;margin-bottom:14px;transition:transform .4s var(--ease)}.pill:hover{transform:translateY(-2px)}
.pill:focus-visible{outline:2px solid var(--green);outline-offset:3px}.pill.ghost{background:var(--green-wash);color:var(--green-ink)}
.digest{font-size:15px;line-height:1.75;white-space:pre-wrap;margin:0}.tabs{display:flex;gap:8px;margin-top:18px}
.spark{height:auto;margin:16px 0 8px}.spark text{font:11px var(--mono);fill:#717C70;paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round}.arow .tfoot{border-top:0;padding-top:4px}.bdgrid{align-items:flex-start}
.copyrow{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.copyrow .pill{margin:0}.copyrow .cs{margin:0}
.peek{margin:12px 0 14px}.peek summary{cursor:pointer;font-size:12.5px;color:var(--green-ink);font-weight:600}.peek .box{margin-top:10px}
.arow:focus-visible{outline:2px solid var(--green);outline-offset:2px}
footer{margin-top:44px;color:var(--soft2);font-size:12.5px;max-width:80ch}
@media (prefers-reduced-motion:reduce){*{transition:none!important}.rise{opacity:1!important;transform:none!important}}
"""

JS = """
const ARR='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h13M12 6l6 6-6 6"/></svg>';
document.querySelectorAll('.arr').forEach(a=>a.innerHTML=ARR);
function show(){if(!document.getElementById('board'))return;const h=location.hash.slice(1);const p=h.startsWith('alert=')?document.getElementById('alert-'+h.slice(6)):null;
  document.getElementById('board').hidden=!!p||h==='digest';document.getElementById('digest').hidden=h!=='digest';
  document.querySelectorAll('.panel').forEach(x=>x.hidden=x!==p);window.scrollTo(0,0);}
window.addEventListener('hashchange',show);show();
document.querySelectorAll('[data-alert]').forEach(t=>{const go=()=>location.hash='alert='+t.dataset.alert;
  t.addEventListener('click',go);t.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();go();}});});
document.querySelectorAll('[data-copy]').forEach(b=>b.addEventListener('click',async()=>{
  const text=document.getElementById(b.dataset.copy).textContent;
  try{await navigator.clipboard.writeText(text);}catch(e){const t=document.createElement('textarea');t.value=text;document.body.appendChild(t);t.select();document.execCommand('copy');t.remove();}
  const was=b.textContent;b.textContent='Copied';setTimeout(()=>b.textContent=was,1500);}));
const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){const el=e.target,all=document.querySelectorAll('.rise');
  el.style.transitionDelay=(Math.min(Array.prototype.indexOf.call(all,el),8)*45)+'ms';el.classList.add('in');io.unobserve(el);}}),{threshold:.12});
document.querySelectorAll('.rise').forEach(el=>io.observe(el));
"""


def head_html():
    css = open(os.path.join(HERE, "assets", "bricolage.css")).read() + open(os.path.join(HERE, "assets", "board.css")).read() + EXTRA_CSS
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Metric Watchdog</title>
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>{css}</style></head><body><div class="wrap">'''


TABS = '<a class="pill ghost" href="#">Board</a><a class="pill ghost" href="#digest">Morning digest</a>'


def page(cfg, sc, flagged, alerts, day, demo, tabs=TABS):
    today = flagged[flagged.day == day]
    n_total = len(sc[sc.day == day])
    n_flag = len(today)
    worst = headline(today) if n_flag else "Nothing outside its band"
    dg = digest(cfg, sc, day)
    ok_w = 100 * (n_total - n_flag) / n_total
    return f'''{head_html()}
<div class="head"><div><span class="eyebrow">Metric Watchdog</span><h1>Morning of {(day + pd.Timedelta(days=1)).date()}</h1>
<div class="sub">Yesterday ({day.date()}) against each number's normal band. Red means outside the band yesterday, or off over the last 7 days; the rest stays quiet.</div>
<div class="tabs">{tabs}</div></div>
<div class="asof">source <b>{esc(cfg["source"]["type"])}</b><br>yesterday <b>{day.date()}</b><br>numbers watched <b>{n_total}</b></div></div>
<div id="board">
<div class="shell"><div class="summary">
<div class="counts"><div class="count"><div class="n"><span class="d ok"></span>{n_total - n_flag}</div><div class="l">normal</div></div>
<div class="count"><div class="n"><span class="d alert"></span>{n_flag}</div><div class="l">need a look</div></div>
<div class="count"><div class="n"><span class="d watch"></span>{len(alerts)}</div><div class="l">alert days, last {LOOKBACK}</div></div></div>
<div class="segwrap"><div class="segl"><span>{n_total} numbers: totals and every segment</span><span>{n_total - n_flag} of {n_total} normal</span></div>
<div class="seg"><i class="s-ok" style="width:{ok_w:.1f}%"></i><i class="s-alert" style="width:{100 - ok_w:.1f}%"></i></div></div>
<div class="worst"><div class="l">Needs attention</div><div class="v">{esc(worst)}</div></div></div></div>
<div class="sec"><div class="sec-h"><span class="t">Metrics, yesterday vs the normal band</span><span class="ln"></span></div>
<div class="grid">{tiles(cfg, sc, flagged, day)}</div></div>
<div class="sec"><div class="sec-h"><span class="t">Alerts, last {LOOKBACK} days</span><span class="ln"></span></div>
<div class="alist">{alert_list(alerts)}</div></div>
<div class="sec"><div class="sec-h"><span class="t">Breakdowns, yesterday</span><span class="ln"></span></div>
<div class="grid bdgrid">{breakdowns(cfg, sc, flagged, day)}</div></div>
</div>
{alert_panels(alerts)}
<div id="digest" hidden><div class="shell"><div class="summary col"><div class="ptop"><div><span class="eyebrow">Morning digest</span>
<h2>{"All normal" if not n_flag else f"{plural(n_flag, 'number')} need{'s' if n_flag == 1 else ''} a look"}</h2></div><a class="pill ghost" href="#">Back to the board</a></div>
<p class="digest">{esc(dg)}</p><p class="cs">The same text is printed by <span class="mono">python dashboard.py digest</span>, for a daily job at 7:00.
Numbers inside their normal band are left out on purpose.</p></div></div></div>
<footer><b>How this page was made.</b> dashboard.py reads watchdog.yaml, scores every number with the same detector the eval in
this repo measures (README: how we know the alerts are right), and writes this one file. AI summaries are read from cached
replies; nothing here calls an AI or sends a message. Display font: Bricolage Grotesque, SIL Open Font License (assets/OFL-Bricolage-Grotesque.txt).</footer>
</div><script>{JS}</script></body></html>'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="board", choices=["board", "digest"])
    ap.add_argument("--date")
    ap.add_argument("--demo", help="id of a holdout injection to plant, e.g. holdout-03")
    ap.add_argument("--send", action="store_true", help="post chat messages if chat.slack_webhook is set")
    ap.add_argument("--out", default=os.path.join(HERE, "docs", "dashboard.html"))
    a = ap.parse_args()
    cfg = load_config()
    df = load_source(cfg)
    day = pd.Timestamp(a.date) if a.date else df.day.max()
    if not a.date and not a.demo:  # a half-loaded today would look like a crash: score complete days only
        day = min(day, pd.Timestamp.today().normalize() - pd.Timedelta(days=1))
    if a.demo:
        inj = {i["id"]: i for s in inject.splits().values() for i in s["injections"]}[a.demo]
        df = inject.apply(df, inj)
        if not a.date:  # the first day the detector caught it
            sc = detector.scored(df, inj["start"], pd.Timestamp(inj["end"]) + pd.Timedelta(days=3))
            day = detector.flag(sc).day.min()
    sc, flagged, alerts = build(cfg, df, day)
    if a.cmd == "digest":
        print(digest(cfg, sc, day))
        return
    open(a.out, "w").write(page(cfg, sc, flagged, alerts, day, a.demo))
    print(f"wrote {os.path.relpath(a.out, HERE)} for {day.date()}: {len(alerts)} alert days in the last {LOOKBACK}")
    if a.send:
        today = [x for x in alerts if x["day"] == day]
        for x in today:
            print("sent" if send(cfg, x["chat"]) else "not sent: no chat webhook is set")


if __name__ == "__main__":
    main()
