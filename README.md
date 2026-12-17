<p align="center">
  <img src="docs/banner.svg" alt="Metric Watchdog: a metric line inside its normal band, then a drop outside it, and the chat message that tags the owner" width="100%">
</p>

<p align="center">
  <b>It checks your business metrics every hour and messages the owner as soon as yesterday's numbers look wrong.</b><br>
  Connect your data once. Numbers inside their normal band stay quiet.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.12-1f3a5f">
  <img alt="Alerts to Slack, Microsoft Teams and Google Chat" src="https://img.shields.io/badge/alerts-Slack%20%7C%20Teams%20%7C%20Google%20Chat-5DB021">
  <img alt="AI summary tested on Claude Sonnet 5.5 and DeepSeek V4 Flash" src="https://img.shields.io/badge/AI%20summary-Claude%20Sonnet%205.5%20%7C%20DeepSeek%20V4%20Flash-d4a017">
  <img alt="Eval: 64 planted anomalies, frozen before tuning" src="https://img.shields.io/badge/eval-64%20planted%20anomalies-2e7d32">
</p>

## What it does

<p align="center"><img src="docs/app/board.png" alt="The board: each metric yesterday against its normal band, the alerts of the last two weeks, and breakdowns" width="100%"></p>
<p align="center"><i>The board: every metric yesterday against its normal band, with the alerts of the last two weeks.</i></p>

<p align="center"><img src="docs/app/alert-open.png" alt="An opened alert: the AI summary of what moved and where, the numbers, and a prompt to copy into your own AI" width="100%"></p>
<p align="center"><i>An alert: an AI summary of what moved and where, the numbers, and a prompt to copy into your own AI.</i></p>

<p align="center"><img src="docs/app/alert-pushed.png" alt="The message pushed to the team chat, tagging the owner of the metric" width="100%"></p>
<p align="center"><i>The team chat message: it tags the owner as soon as a check finds yesterday's numbers outside their band.</i></p>

<p align="center"><img src="docs/app/your-ai.png" alt="The agent hand-off: a local JSON endpoint with every open issue, its numbers and a ready prompt" width="100%"></p>
<p align="center"><i>Your AI: any agent reads open issues, their numbers and a ready prompt from a local endpoint.</i></p>

## Install it with your AI

Paste this into Claude Code, Cursor, Gemini or any coding agent:

```text
Set up Metric Watchdog for my data: https://github.com/bassamcz/metric-watchdog (follow INSTALL-WITH-AI.md)
```

It asks where your data lives, which numbers matter, who owns each one and where to reach them, then
writes the config, tests the connection and shows you the board. Works with CSV, DuckDB and Postgres;
the agent adds BigQuery or Snowflake in a few lines. Alerts go through webhooks you create in your own
workspace.

## How we know the alerts are right

We planted 64 anomalies in Google's public `thelook_ecommerce` shop data, froze them before tuning, and
scored the detector on a held-out half it never saw: what it caught, how fast, how many false alarms,
and whether the summary named the right segment and cause.

<p align="center"><img src="docs/results.svg" alt="Share of planted anomalies caught by kind, and share of summaries with the right segment and cause, for rules and two LLMs" width="100%"></p>

| Holdout: 40 anomalies, 183 days | |
|---|---|
| Caught | 27 of 40 (68%) |
| Days to catch (median) | spike 0, broken data 0, drop 3, slow drift 10 |
| False alarm days | 2.6 per 30 days |
| Right segment and cause: rules | 14 of 27 |
| Right segment and cause: DeepSeek V4 Flash | 19 of 27 |
| Right segment and cause: Claude Sonnet 5.5 | 21 of 27 |

- Sudden changes are caught on day one. A slow drift takes about ten days, because no single day looks wrong.
- The LLM gain is in the cause, not the segment: rules and both LLMs find the segment 23 of 27 times.
- The LLM explains alerts; it should not filter them. Asked "is this real?", Sonnet dismissed all 16 false alarms but also 8 of 27 real incidents.
- 13 misses, all in small segments (about 5 to 35 orders a day). That is the price of two or three false alarms a month.

How it was built, scored and what it cannot do: [METHODOLOGY.md](METHODOLOGY.md).

## Run it

You need [uv](https://docs.astral.sh/uv/). No API key: AI summaries are cached in the repo.

```bash
git clone https://github.com/bassamcz/metric-watchdog.git
cd metric-watchdog
./run.sh                    # tests and the eval, prints every number above
.venv/bin/python app.py     # the demo app on http://127.0.0.1:8765
```

Built by [Bassam](https://bassam.cz). MIT licensed, see [LICENSE](LICENSE).
