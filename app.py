"""Metric Watchdog app: connect your data once; it checks on its own and reaches out first.

  .venv/bin/python app.py            then open http://127.0.0.1:8765
  PORT=9000 .venv/bin/python app.py

Setup is done by your AI agent with INSTALL-WITH-AI.md: it writes watchdog.local.yaml.
Pages:  /  (the board)  /outbox (every message it pushed or would push)  /agents (hand-off to your own AI)
For agents (plain JSON, no SDK needed):
        GET /api/issues   open issues with the numbers behind them and a ready prompt
        GET /api/issues/<day>   one issue      GET /api/digest   the morning summary as text
        POST /api/check   check now (the app also checks every app.check_every_minutes)
Nothing leaves this machine until a webhook (or desktop) is set in watchdog.local.yaml.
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
    for name, label in dashboard.CHANNELS.items():
        url = cfg["chat"].get(name) or ""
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
    """Tick every 15 s and check when the interval has passed."""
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
)

APP_CSS = """<style>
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


def board_page():
    if NOW.get("error"):
        return frame("Board", "", f'<div class="note bad">Last check failed: {esc(NOW["error"])}. Ask your AI to fix watchdog.local.yaml (INSTALL-WITH-AI.md).</div>')
    html_ = dashboard.page(NOW["cfg"], NOW["sc"], NOW["flagged"], NOW["alerts"], NOW["day"], NOW["demo"], TABS)
    live = f'<div class="asof"><span class="live"><i></i>Watching. Last check {esc(NOW["checked"])}</span><br>source'
    foot = ("<footer><b>How this works.</b> The app re-reads your source on its schedule, scores every number with the detector "
            "measured in this repo's eval, and pushes new alerts to the channels set in watchdog.local.yaml. AI summaries come from cached replies. "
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
if($('checknow'))$('checknow').onclick=e=>{e.target.textContent='Checking...';post('/api/check').then(()=>location.reload())};
"""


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
        pages = {"/": board_page, "/outbox": outbox_page, "/agents": agents_page}
        return self.reply(pages[path]()) if path in pages else self.reply("not found", "text/plain", 404)

    def do_POST(self):
        if self.refused(post=True):
            return
        if self.path != "/api/check":
            return self.json({"error": "not found"}, 404)
        check()
        return self.json({"ok": not NOW.get("error"), "message": NOW.get("error") or f"Checked {NOW['checked']}"})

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
