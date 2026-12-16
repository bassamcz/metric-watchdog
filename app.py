"""Metric Watchdog app: connect your data once; it checks on its own and reaches out first.

  .venv/bin/python app.py            then open http://127.0.0.1:8765
  PORT=9000 .venv/bin/python app.py

Pages:  /setup (connect a source, metrics, owners, where to reach you)  /  (the board)
        /outbox (every message it pushed or would push)  /agents (hand-off to your own AI)
For agents (plain JSON, no SDK needed):
        GET /api/issues   open issues with the numbers behind them and a ready prompt
        GET /api/issues/<day>   one issue      GET /api/digest   the morning summary as text
        POST /api/check   check now (the app also checks every app.check_every_minutes)
Nothing leaves this machine until you add a webhook (or turn on desktop) in /setup.
"""
import datetime as dt
import html
import json
import os
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pandas as pd
import yaml

import dashboard
import detector
import inject

HERE = dashboard.HERE
STATE = os.path.join(HERE, ".watchdog", "state.json")
LOCK = threading.Lock()
NOW = {}  # last check: cfg, sc, flagged, alerts, day, error


def esc(x):
    return dashboard.esc(x)


def load_state():
    return json.load(open(STATE)) if os.path.exists(STATE) else {"notified": [], "outbox": [], "last_digest": ""}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w"), indent=1)


def stamp():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------- checking and reaching out ----------

def reach_out(cfg, kind, title, text):
    """Push one message to every channel that is switched on; record what happened either way."""
    channels = []
    for name in ("slack_webhook", "teams_webhook"):
        url = cfg["chat"].get(name) or ""
        label = name.split("_")[0].capitalize()
        if not url:
            channels.append({"channel": label, "status": "off", "note": "no webhook set"})
            continue
        try:
            dashboard.send({"chat": {name: url}}, text)
            channels.append({"channel": label, "status": "sent", "note": ""})
        except Exception as e:  # a dead webhook must not stop the watch
            channels.append({"channel": label, "status": "failed", "note": str(e)[:120]})
    if cfg["chat"].get("desktop"):
        subprocess.run(["osascript", "-e", f"display notification {json.dumps(text[:180])} with title {json.dumps(title)}"], check=False)
        channels.append({"channel": "Desktop", "status": "sent", "note": ""})
    else:
        channels.append({"channel": "Desktop", "status": "off", "note": "turned off"})
    return {"at": stamp(), "kind": kind, "title": title, "text": text, "channels": channels}


def check():
    """Load the source, score the latest day, push anything new. Called by the scheduler and by 'Check now'."""
    with LOCK:
        try:
            cfg = dashboard.load_config()
            df = dashboard.load_source(cfg)
            demo = cfg.get("app", {}).get("demo_anomaly") or ""
            if demo:
                inj = {i["id"]: i for s in inject.splits().values() for i in s["injections"]}[demo]
                df = inject.apply(df, inj)
                caught = detector.flag(detector.scored(df, inj["start"], pd.Timestamp(inj["end"]) + pd.Timedelta(days=3))).day.min()
                df = df[df.day <= caught]  # replay the data up to the morning the detector caught it
            day = df.day.max()
            if not demo:  # a half-loaded today would look like a crash: score complete days only
                day = min(day, pd.Timestamp(dt.date.today()) - pd.Timedelta(days=1))
            sc, flagged, alerts = dashboard.build(cfg, df, day)
        except Exception as e:
            NOW.update(error=f"{type(e).__name__}: {e}", checked=stamp(), checked_ts=time.time())
            return
        NOW.update(cfg=cfg, df=df, sc=sc, flagged=flagged, alerts=alerts, day=day, demo=demo, error="", checked=stamp(), checked_ts=time.time())
        st = load_state()
        for a in alerts:
            if a["day"] == day and a["id"] not in st["notified"]:
                st["outbox"].insert(0, reach_out(cfg, "alert", dashboard.headline(a["rows"]), a["chat"]) | {"issue": a["id"]})
                st["notified"].append(a["id"])
        if dt.datetime.now().hour >= cfg["app"].get("digest_hour", 7) and st["last_digest"] != str(dt.date.today()):
            st["outbox"].insert(0, reach_out(cfg, "digest", "Morning digest", dashboard.digest(cfg, sc, day)))
            st["last_digest"] = str(dt.date.today())
        st["outbox"] = st["outbox"][:200]
        save_state(st)


def scheduler():
    """Tick every 15 s and check when the interval has passed, so a new interval from Setup applies at once."""
    while True:
        time.sleep(15)
        minutes = (NOW.get("cfg") or dashboard.load_config()).get("app", {}).get("check_every_minutes", 60)
        if time.time() - NOW.get("checked_ts", 0) >= max(1, minutes) * 60:
            check()


def issue_json(a):
    return {"id": a["id"], "day": a["id"], "headline": dashboard.headline(a["rows"]),
            "owners": a["owners"], "cause_guess": (a["ai"] or a["rule"])["cause"],
            "ai_summary": a["ai"]["explanation"] if a["ai"] else None,
            "numbers": [{"metric": r.metric, "dimension": r.dimension, "segment": r.segment, "yesterday": r.value,
                         "usual": round(r.usual, 2), "change_day": round(r.change_day, 3), "change_7_days": round(r.change_week, 3)}
                        for r in a["rows"].itertuples()],
            "prompt": a["prompt"], "chat_message": a["chat"]}


# ---------- pages ----------

TABS = ('<a class="pill ghost" href="/">Board</a><a class="pill ghost" href="/#digest">Morning digest</a>'
        '<a class="pill ghost" href="/outbox">Reach-outs</a><a class="pill ghost" href="/agents">Your AI</a>'
        '<a class="pill ghost" href="/setup">Setup</a>')

APP_CSS = """<style>
.form{display:grid;grid-template-columns:180px 1fr;gap:12px 18px;align-items:center;margin:8px 0 18px;max-width:860px}
.form label{font-size:13px;color:var(--soft)}
input,select,textarea{font:14px var(--body);color:var(--ink);background:#FAFCF8;border:1px solid var(--line);border-radius:10px;padding:9px 12px;width:100%;box-sizing:border-box}
textarea{font-family:var(--mono);font-size:12.5px;min-height:64px}
input:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid var(--green);outline-offset:1px}
.mrow{display:grid;grid-template-columns:1fr 1fr 1fr 1fr;gap:10px;margin-bottom:10px;max-width:860px}
.note{font-size:13px;margin:4px 0 14px;padding:10px 14px;border-radius:10px;background:var(--green-wash);color:var(--green-ink)}
.note.bad{background:var(--coral-wash);color:var(--coral-ink)}
.summary.col .eyebrow{align-self:flex-start}.ob{margin-bottom:14px}.chips{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0 10px}
.live{display:inline-flex;align-items:center;gap:8px;font-size:12.5px;color:var(--green-ink)}
.live i{width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 0 4px var(--green-wash)}
</style>"""


def frame(title, sub, body):
    st = NOW.get("cfg", {}).get("app", {})
    live = (f'<span class="live"><i></i>Watching. Last check {esc(NOW.get("checked", "never"))}, '
            f'checks every {st.get("check_every_minutes", 60)} min</span>')
    return (f'{dashboard.head_html()}{APP_CSS}<div class="head"><div><span class="eyebrow">Metric Watchdog</span>'
            f'<h1>{esc(title)}</h1><div class="sub">{sub}</div><div class="tabs">{TABS}</div></div>'
            f'<div class="asof">{live}</div></div>{body}<script>{dashboard.JS}{APP_JS}</script></body></html>')


def sec(title, inner):
    return f'<div class="sec"><div class="sec-h"><span class="t">{esc(title)}</span><span class="ln"></span></div>{inner}</div>'


def setup_page():
    cfg = dashboard.load_config()
    src, chat, app = cfg["source"], cfg["chat"], cfg.get("app", {})
    opts = "".join(f'<option{" selected" if src["type"] == t else ""}>{t}</option>' for t in ("csv", "duckdb", "postgres"))
    rows = "".join(f'<div class="mrow m"><input value="{esc(m["column"])}" aria-label="column"><input value="{esc(m["label"])}" aria-label="label">'
                   f'<input value="{esc(m["owner"]["name"])}" aria-label="owner name"><input value="{esc(m["owner"]["handle"])}" aria-label="owner handle"></div>'
                   for m in cfg["metrics"] + [{"column": "", "label": "", "owner": {"name": "", "handle": ""}}])
    body = f'''<div class="shell"><div class="summary col">
<span class="eyebrow">Step 1</span><h2>Connect your data</h2>
<p class="cs">Once. The app reads it on every check. One row per day and segment, with a day column and one column per metric.</p>
<div class="form"><label for="t">Source type</label><select id="t">{opts}</select>
<label for="p">File or connection</label><input id="p" value="{esc(src.get("path", ""))}" placeholder="data/daily.csv, a .duckdb file, or postgresql://user@host/db">
<label for="q">SQL (duckdb, postgres)</label><textarea id="q" placeholder="SELECT day, country, orders FROM pg.public.daily">{esc(src.get("sql", ""))}</textarea>
<label for="dc">Day column</label><input id="dc" value="{esc(src.get("day_column", "day"))}">
<label for="dims">Breakdowns</label><input id="dims" value="{esc(", ".join(cfg["dimensions"]))}"></div>
<button class="pill ghost" type="button" id="test">Test connection</button><div id="tres"></div>
<span class="eyebrow">Step 2</span><h2>Metrics and owners</h2>
<p class="cs">Column, label, owner name, owner handle (tagged in the chat message). Leave the last row empty or add one.</p>{rows}
<span class="eyebrow">Step 3</span><h2>How it reaches you</h2>
<p class="cs">It checks on its own and pushes a message the moment something leaves its band. Every channel is off until you fill it in.</p>
<div class="form"><label for="ev">Check every (minutes)</label><input id="ev" type="number" min="1" value="{app.get("check_every_minutes", 60)}">
<label for="dh">Morning summary after</label><input id="dh" type="number" min="0" max="23" value="{app.get("digest_hour", 7)}">
<label for="sw">Slack webhook</label><input id="sw" value="{esc(chat.get("slack_webhook", ""))}" placeholder="https://hooks.slack.com/services/...">
<label for="tw">Teams webhook</label><input id="tw" value="{esc(chat.get("teams_webhook", ""))}" placeholder="https://...webhook.office.com/...">
<label for="dk">Desktop notification</label><select id="dk"><option value="0">off</option><option value="1"{" selected" if chat.get("desktop") else ""}>on (macOS)</option></select>
<label for="dm">Demo anomaly</label><input id="dm" value="{esc(app.get("demo_anomaly", ""))}" placeholder="empty for real data"></div>
<button class="pill" type="button" id="save">Save and start watching</button><div id="sres"></div>
<p class="cs">Saved to watchdog.local.yaml on this machine (git-ignored). Postgres reads through DuckDB's postgres extension and has not been tested yet.</p>
</div></div>'''
    return frame("Setup", "Connect your data once. Then it watches for you.", body)


def board_page():
    if NOW.get("error"):
        return frame("Board", "", f'<div class="note bad">Last check failed: {esc(NOW["error"])}. Fix it in <a href="/setup">Setup</a>.</div>')
    html_ = dashboard.page(NOW["cfg"], NOW["sc"], NOW["flagged"], NOW["alerts"], NOW["day"], NOW["demo"], TABS)
    live = f'<div class="asof"><span class="live"><i></i>Watching. Last check {esc(NOW["checked"])}</span><br>source'
    foot = ("<footer><b>How this works.</b> The app re-reads your source on its schedule, scores every number with the detector "
            "measured in this repo's eval, and pushes new alerts to the channels set in Setup. AI summaries come from cached replies. "
            "Display font: Bricolage Grotesque, SIL Open Font License (assets/OFL-Bricolage-Grotesque.txt).</footer>")
    html_ = re.sub(r"<footer>.*?</footer>", foot, html_, count=1, flags=re.S).replace("</head>", APP_CSS + "</head>", 1)
    return html_.replace('<div class="asof">source', live, 1).replace("</body>", f"<script>{APP_JS}</script></body>")


def outbox_page():
    st = load_state()
    items = "".join(f'''<div class="tile ob"><div class="th"><div><div class="tname">{esc(o["title"])}</div>
<div class="tmeta">{esc(o["at"])} &middot; {"alert, pushed the moment it was found" if o["kind"] == "alert" else "morning summary"}</div></div>
<span class="stat {"alert" if o["kind"] == "alert" else "ok"}"><span class="dt"></span>{esc(o["kind"])}</span></div>
<div class="chips">{"".join(f'<span class="hchip"><span class="d{"" if c["status"] == "sent" else " warn"}"></span>{esc(c["channel"])}: {esc(c["status"])}{(", " + esc(c["note"])) if c["note"] else ""}</span>' for c in o["channels"])}</div>
<pre class="box chat">{esc(o["text"])}</pre></div>''' for o in st["outbox"]) or '<div class="tile empty">Nothing yet. Everything has stayed inside its band.</div>'
    body = ('<div class="ptop"><div></div><button class="pill" type="button" id="checknow">Check now</button></div>'
            + sec("Messages, newest first", items))
    return frame("Reach-outs", "What the watchdog pushed to you, or would have pushed: a channel marked off has no webhook yet.", body)


def agents_page():
    port = os.environ.get("PORT", "8765")
    issues = [issue_json(a) for a in NOW.get("alerts", [])]
    sample = json.dumps(issues[:1], indent=1)
    sample = sample if len(sample) < 3500 else sample[:3500] + "\n  ..."
    first = issues[0]["prompt"] if issues else "No open issues."
    body = f'''<div class="shell"><div class="summary col">
<span class="eyebrow">Hand-off</span><h2>Let your own AI pick up issues</h2>
<p class="cs">A plain JSON endpoint on this machine. Any agent that can make a web request can read it: Claude Code, a cron job, your own bot. No SDK.</p>
<pre class="box" id="cmd">curl -s http://127.0.0.1:{port}/api/issues          # open issues, numbers and a ready prompt
curl -s http://127.0.0.1:{port}/api/issues/2026-09-25   # one issue
curl -s http://127.0.0.1:{port}/api/digest          # the morning summary
curl -s -X POST http://127.0.0.1:{port}/api/check   # check now</pre>
<button class="pill ghost" type="button" data-copy="cmd">Copy commands</button>
<div class="sec-h"><span class="t">Tell your agent</span><span class="ln"></span></div>
<pre class="box chat" id="instr">Every hour, GET http://127.0.0.1:{port}/api/issues. For each issue you have not handled yet, read its "prompt",
investigate with the data and tools you have, and reply to its owners with the cause and the fix you propose.
Do not change data or code without asking.</pre>
<button class="pill" type="button" data-copy="instr">Copy for your agent</button>
<div class="sec-h"><span class="t">Live answer from /api/issues ({len(issues)} open)</span><span class="ln"></span></div>
<pre class="box">{esc(sample)}</pre>
<div class="sec-h"><span class="t">Or paste one issue by hand</span><span class="ln"></span></div>
<pre class="box" id="p1">{esc(first)}</pre><button class="pill ghost" type="button" data-copy="p1">Copy for your AI</button>
</div></div>'''
    return frame("Your AI", "Each issue, with the data behind it, ready for the agent you already use.", body)


APP_JS = """
const post=(u,b)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})}).then(r=>r.json());
const $=id=>document.getElementById(id);
function form(){return{source:{type:$('t').value,path:$('p').value,sql:$('q').value,day_column:$('dc').value},
  dimensions:$('dims').value,metrics:[...document.querySelectorAll('.m')].map(r=>[...r.querySelectorAll('input')].map(i=>i.value)),
  every:$('ev').value,digest_hour:$('dh').value,slack:$('sw').value,teams:$('tw').value,desktop:$('dk').value==='1',demo:$('dm').value}}
const say=(el,r)=>{el.innerHTML='';const d=document.createElement('div');d.className='note'+(r.ok?'':' bad');d.textContent=r.message;el.appendChild(d)};
if($('test'))$('test').onclick=()=>post('/api/test',form()).then(r=>say($('tres'),r));
if($('save'))$('save').onclick=()=>post('/api/setup',form()).then(r=>{say($('sres'),r);if(r.ok)setTimeout(()=>location='/',900)});
if($('checknow'))$('checknow').onclick=e=>{e.target.textContent='Checking...';post('/api/check').then(()=>location.reload())};
"""


# ---------- setup ----------

def form_to_cfg(f):
    """Turn the setup form into config sections; raise ValueError with a plain message on bad input."""
    known = {m["column"]: m for m in dashboard.load_config()["metrics"]}
    metrics = [known.get(c.strip(), {"unit": c.strip(), "definition": (l or c).strip()})
               | {"column": c.strip(), "label": (l or c).strip(), "owner": {"name": n.strip(), "handle": h.strip()}}
               for c, l, n, h in f["metrics"] if c.strip()]
    if not metrics:
        raise ValueError("Add at least one metric column.")
    dims = [d.strip() for d in f["dimensions"].split(",") if d.strip()]
    src = {k: v for k, v in f["source"].items() if v}
    src["description"] = f"{src['type']} source {src.get('path', '')}"
    return {"source": src, "dimensions": {d: d.replace("_", " ").capitalize() for d in dims}, "metrics": metrics,
            "chat": {"slack_webhook": f["slack"].strip(), "teams_webhook": f["teams"].strip(), "desktop": bool(f["desktop"])},
            "app": {"check_every_minutes": int(f["every"]), "digest_hour": int(f["digest_hour"]), "demo_anomaly": f["demo"].strip()}}


def try_source(part):
    cfg = dashboard.load_config() | part
    detector.METRICS = [m["column"] for m in cfg["metrics"]]
    try:
        df = dashboard.load_source(cfg)
    finally:
        dashboard.load_config()  # put the detector back on the saved config
    return f"Connected: {len(df):,} rows, {df.day.min().date()} to {df.day.max().date()}, columns {', '.join(df.columns)}."


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, ctype="text/html; charset=utf-8", code=200):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def json(self, obj, code=200):
        self.reply(json.dumps(obj, indent=1, default=str), "application/json", code)

    def refused(self, post=False):
        """Only this machine's pages: a foreign Host (DNS rebinding) or a non-JSON POST (another site's form) is refused."""
        if (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            self.reply("forbidden", "text/plain", 403)
            return True
        if post and (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
            self.reply("send application/json", "text/plain", 415)
            return True
        return False

    def do_GET(self):
        if self.refused():
            return
        path = self.path.split("?")[0]
        if path == "/api/issues":
            return self.json([issue_json(a) for a in NOW.get("alerts", [])])
        if path.startswith("/api/issues/"):
            hit = [issue_json(a) for a in NOW.get("alerts", []) if a["id"] == path.rsplit("/", 1)[1]]
            return self.json(hit[0]) if hit else self.json({"error": "no such issue"}, 404)
        if path == "/api/digest":
            return self.reply(dashboard.digest(NOW["cfg"], NOW["sc"], NOW["day"]), "text/plain; charset=utf-8")
        pages = {"/": board_page, "/setup": setup_page, "/outbox": outbox_page, "/agents": agents_page}
        return self.reply(pages[path]()) if path in pages else self.reply("not found", "text/plain", 404)

    def do_POST(self):
        if self.refused(post=True):
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/check":
            check()
            return self.json({"ok": not NOW.get("error"), "message": NOW.get("error") or f"Checked {NOW['checked']}"})
        try:
            part = form_to_cfg(body)
            msg = try_source(part)
        except Exception as e:  # shown to the user on the setup screen
            return self.json({"ok": False, "message": str(e)})
        if self.path == "/api/setup":
            yaml.safe_dump(part, open(dashboard.LOCAL, "w"), sort_keys=False)
            check()
            msg = "Saved. Watching now." if not NOW.get("error") else NOW["error"]
        return self.json({"ok": True, "message": msg})

    def log_message(self, *a):
        pass


def main():
    port = int(os.environ.get("PORT", "8765"))
    check()
    threading.Thread(target=scheduler, daemon=True).start()
    print(f"Metric Watchdog on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
