<p align="center">
  <img src="docs/banner.svg" alt="Metric Watchdog: a metric line inside its normal band, then a drop outside it, and the chat message that tags the owner" width="100%">
</p>

<p align="center">
  <b>It checks your business metrics every hour and messages the owner as soon as yesterday's numbers look wrong.</b><br>
  Connect your data once. Numbers inside their normal band stay quiet.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.12-3C7712">
  <img alt="Alerts to Slack, Microsoft Teams and Google Chat" src="https://img.shields.io/badge/alerts-Slack%20%7C%20Teams%20%7C%20Google%20Chat-5DB021">
  <img alt="AI summary tested on Claude Sonnet 5.5 and DeepSeek V4 Flash" src="https://img.shields.io/badge/AI%20summary-Claude%20Sonnet%205.5%20%7C%20DeepSeek%20V4%20Flash-717C70">
  <img alt="Eval: 64 planted anomalies, frozen before tuning" src="https://img.shields.io/badge/eval-64%20planted%20anomalies-3C7712">
</p>

<h2 align="center">What it does</h2>

<p align="center"><img src="docs/app/board-top.png" alt="The board header: 25 numbers normal, 1 needs a look, and the alert that needs attention" width="100%"></p>
<p align="center"><b>The morning summary.</b> How many numbers are normal, how many need a look, and the one to read first.<br><sub>For your AI: <code>GET /api/digest</code> returns the same summary as text.</sub></p>

<p align="center"><img src="docs/app/board-metrics.png" alt="Orders and revenue cards: yesterday against the green normal band, with the owner" width="100%"></p>
<p align="center"><b>Each metric against its normal band.</b> The last 8 weeks against the green band, with the usual as a dashed line. A card with a flagged segment turns amber.<br><sub>For your AI: the band is the 28-day median, growth-corrected, plus or minus 6 robust spreads (<code>detector.py</code>).</sub></p>

<p align="center"><img src="docs/app/board-alerts.png" alt="The alerts of the last 14 days, each with its owner and the AI's guess at the cause" width="100%"></p>
<p align="center"><b>Alerts, last 14 days.</b> Every alert with its owner and the AI's guess at the cause.<br><sub>For your AI: <code>GET /api/issues</code> returns each one as JSON: owners, <code>cause_guess</code>, <code>ai_summary</code>, the numbers.</sub></p>

<p align="center"><img src="docs/app/board-breakdowns.png" alt="Traffic source and country tables: yesterday, usual and change, with United States marked off for 7 days" width="100%"></p>
<p align="center"><b>Where it moved.</b> Every traffic source and country, yesterday against usual. Here only the United States is off.<br><sub>For your AI: every segment is scored by the same detector, plus a 7-day check that catches slow drift.</sub></p>

<p align="center"><img src="docs/app/alert-open.png" alt="An opened alert: the AI summary, the flagged number, and a prompt to copy into your own AI" width="100%"></p>
<p align="center"><b>An alert, opened.</b> What happened in plain words, the number that broke, and one button that copies everything for your AI.<br><sub>For your AI: the prompt holds the last 10 days of every segment against its usual (<code>GET /api/issues/&lt;day&gt;</code>).</sub></p>

<p align="center"><img src="docs/app/alert-pushed.png" alt="The message pushed to the team chat, tagging the owner of the metric" width="100%"></p>
<p align="center"><b>The team chat message.</b> Tags the owner as soon as a check finds yesterday's numbers outside their band. Sent once per issue.<br><sub>For your AI: Slack and Google Chat get <code>{"text": ...}</code>, Teams gets an Adaptive Card.</sub></p>

<p align="center"><img src="docs/app/your-ai.png" alt="The agent hand-off: commands, an instruction to paste into your agent, and the live JSON" width="100%"></p>
<p align="center"><b>Hand it to your AI.</b> Copy one instruction into the agent you already use and it picks up new issues on its own.<br><sub>For your AI: plain JSON on <code>127.0.0.1:8765</code>, no SDK. <code>POST /api/check</code> runs a check now.</sub></p>

<h2 align="center">Install it with your AI</h2>

<p align="center">Paste this into Claude Code, Cursor, Gemini or any coding agent:</p>

```text
Set up Metric Watchdog for my data: https://github.com/bassamcz/metric-watchdog (follow INSTALL-WITH-AI.md)
```

<p align="center">It asks where your data lives, which numbers matter, who owns each one and where to reach them, then writes the config, tests the connection and shows you the board. Works with CSV, DuckDB and Postgres; the agent adds BigQuery or Snowflake in a few lines. Alerts go through webhooks you create in your own workspace.</p>

<h2 align="center">How we know the alerts are right</h2>

<p align="center">We planted 64 anomalies in Google's public <code>thelook_ecommerce</code> shop data, froze them before tuning, and scored the detector on a held-out half it never saw: what it caught, how fast, how many false alarms, and whether the summary named the right segment and cause.</p>

<p align="center"><img src="docs/results.svg" alt="Share of planted anomalies caught by kind, and share of summaries with the right segment and cause, for rules and two LLMs" width="100%"></p>

<div align="center" markdown="1">

| Holdout: 40 anomalies, 183 days | |
|---|---|
| Caught | 27 of 40 (68%) |
| Days to catch (median) | spike 0, broken data 0, drop 3, slow drift 10 |
| False alarm days | 2.6 per 30 days |
| Right segment and cause: rules | 14 of 27 |
| Right segment and cause: DeepSeek V4 Flash | 19 of 27 |
| Right segment and cause: Claude Sonnet 5.5 | 21 of 27 |

</div>

<p align="center">Sudden changes are caught on day one. A slow drift takes about ten days, because no single day looks wrong.<br>
The LLM gain is in the cause, not the segment: rules and both LLMs find the segment 23 of 27 times.<br>
The LLM explains alerts; it should not filter them. Asked "is this real?", Sonnet dismissed all 16 false alarms but also 8 of 27 real incidents.<br>
13 misses, all in small segments (about 5 to 35 orders a day). That is the price of two or three false alarms a month.</p>

<p align="center">How it was built, scored and what it cannot do: <a href="METHODOLOGY.md">METHODOLOGY.md</a>.</p>

<h2 align="center">Run it</h2>

<p align="center">You need <a href="https://docs.astral.sh/uv/">uv</a>. No API key: AI summaries are cached in the repo.</p>

```bash
git clone https://github.com/bassamcz/metric-watchdog.git
cd metric-watchdog
./run.sh                    # tests and the eval, prints every number above
.venv/bin/python app.py     # the demo app on http://127.0.0.1:8765
```

<p align="center">Built by <a href="https://bassam.cz">Bassam</a>. MIT licensed, see <a href="LICENSE">LICENSE</a>.</p>
