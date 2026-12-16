# Metric Watchdog

**Connect your data once. It watches your metrics on its own and tells you the moment something breaks.**

A small local app. You point it at a data source, name the metrics and who owns each one, and say
where to reach you. From then on it checks on a schedule (hourly by default). When a number leaves
its normal band it pushes a message to Slack or Teams tagging the owner, with an AI-written summary,
and hands the issue to your own AI agent over a plain JSON endpoint. A morning summary goes out once a day.
Everything inside the band stays quiet.

| 1. Connect once | 2. The board |
|---|---|
| <img src="docs/app/1-setup.png" alt="Setup: data source, metrics and owners, and where to reach you" width="100%"> | <img src="docs/app/2-board.png" alt="The board: metric tiles against the normal band, alerts and breakdowns" width="100%"> |
| **3. It reaches out first** | **4. Your AI picks it up** |
| <img src="docs/app/3-alert-pushed.png" alt="Reach-outs: the alert pushed to the chat webhook, tagging the owner, and the morning digest" width="100%"> | <img src="docs/app/4-your-ai.png" alt="Agent hand-off: the JSON endpoint, an instruction for your agent and the live answer" width="100%"> |

## Run it

```bash
./run.sh                    # once: environment, tests, the eval below
.venv/bin/python app.py     # then open http://127.0.0.1:8765
```

Needs [uv](https://docs.astral.sh/uv/). No API key and no BigQuery. It ships in demo mode: the thelook
data with one planted drop in United States orders from the frozen test set, so there is something to
report. Set "Demo anomaly" to empty in Setup to watch the real data, which is all normal on its last day.

## What each part does

- **Setup**: a CSV, a DuckDB file, or Postgres (a connection string plus SQL), tested before it is saved. Metrics with owner name and chat handle. How often to check. Saved to `watchdog.local.yaml`, which git ignores.
- **Board**: each metric yesterday against its usual level and normal band, breakdowns by traffic source and country, and every alert of the last two weeks. Open an alert for the AI summary, the numbers, a **Copy for your AI** prompt and the chat message.
- **Reach-outs**: every message it pushed, or would have pushed, and to which channel. Slack and Teams incoming webhooks and a macOS notification are all off until you turn them on. An issue is pushed once, not on every check.
- **Your AI**: `GET /api/issues` returns the open issues with the numbers behind them, the owners and a ready prompt. `GET /api/digest` returns the morning summary, `POST /api/check` checks now. Any agent that can make a web request can use it, so no SDK or MCP server is needed. An MCP wrapper over the same endpoint is a later step.
- **Morning digest**: "all normal", or one line per number that needs a look, pushed once a day after the hour you set.

The app never calls an AI on its own: summaries come from `results/llm_cache.json`. An issue with no
cached reply shows the rules' guess and the prompt for your own AI.

How fast: it checks every hour, but the detector scores whole days, and that is what the eval measured.
An issue is pushed on the first check after a day's data is complete, not halfway through the day. A
half-loaded today is skipped so it cannot look like a crash. Same-hour alerts would need hourly data
and a detector measured on it.

The server only answers pages on this machine (`127.0.0.1` or `localhost`) and only JSON posts, so another
website open in your browser cannot change its settings.

Checked: the push was tested against a local webhook receiver standing in for Slack, the schedule was
seen to run on its own, and DuckDB gives the same board as the CSV. Not tested: a real Slack or Teams
workspace, Postgres, and the macOS notification.

Without the app, `dashboard.py` writes the same board as one static file (`docs/dashboard.html`) and
`dashboard.py digest` prints the summary, for a cron job.

## How we know the alerts are right

A dashboard that cries wolf gets ignored, so the detector under it was measured before the board was
built. We planted 64 known anomalies in a real public dataset (Google's `thelook_ecommerce`) and scored
every step against them: what was caught, how fast, how many false alarms, and whether the explanation
names the right segment and cause. The board's red is exactly the detector's flag; a test checks it.

<p align="center"><img src="docs/results.svg" alt="Detection rate by kind of anomaly, and context accuracy for rules and LLM, on the holdout split" width="100%"></p>

### Results (holdout: 40 anomalies, 183 days)

| | |
|---|---|
| Anomalies caught | 27 of 40 (68%) |
| Median days to catch | spike 0, broken data 0, drop 3, slow drift 10 |
| False alarm days on clean data | 2.6 per 30 days |
| Context right (segment and cause), rules | 14 of 27 (52%) |
| Context right, LLM: DeepSeek V4 Flash | 19 of 27 (70%) |
| Context right, LLM: Claude Sonnet 5.5 | 21 of 27 (78%) |

What the numbers say:
- When a sudden change is caught, it is caught on day one. A slow drift takes about ten days, because no single day looks wrong.
- On holdout, plain rules find the segment as well as the LLMs (23 of 27 for all three). The LLM gain is in the cause: rules 14, DeepSeek 22, Sonnet 21. Eight of the rules' 13 wrong causes swap a drop and a drift.
- Paired, incident by incident: Sonnet is right where the rules are wrong 7 times and never the reverse; DeepSeek 6 times, and once the reverse. The tune split, scored separately, points the same way (both LLMs 9 of 12, rules 6).
- Sonnet vs DeepSeek (21 vs 19) is one run each, within noise. This does not rank the two models.
- Do not let the LLM silence alerts. Asked "is this a real issue?", Sonnet dismissed all 16 false alarms, but also 8 of 27 real incidents (DeepSeek: 11 of 16 and 6 of 27). The LLM explains alerts well; it should not filter them.
- Cost: 64 LLM calls per model. $0.25 on Sonnet 5.5 (about 0.4 cents an alert, at list price). DeepSeek at most $0.09 for the cached replies ($0.13 counting two discarded test calls), figured at an assumed upper-bound price, not its checked list price.
- 13 of 40 were missed, all in segments with about 5 to 35 orders a day. There even a day at zero (3 missed missing loads) stays under the day threshold. That is the price of keeping false alarms to two or three a month; the tune grid in `results/tune-grid.txt` shows the other end of the trade.

### How the eval works

```mermaid
flowchart LR
    D[("thelook daily series<br/>orders, revenue<br/>by traffic source and country")] --> I["inject one known anomaly"]
    I --> W["watchdog<br/>day check + week check<br/>on totals and segments"]
    W --> A["alert day"]
    A --> R["rule context"]
    A --> L["LLM context<br/>strict JSON"]
    R --> S{"score against<br/>what was injected"}
    L --> S
    classDef gold fill:#f3e7c4,stroke:#a8862f,color:#3b2f1a
    classDef plain fill:#eef1f5,stroke:#7d8797,color:#1f2733
    class I,S gold
    class D,W,A,R,L plain
```

Each alert day of the eval is one card in `docs/triage.html`: the segment named by the rules and by the
LLM, marked right or wrong against what was planted. `./run.sh` prints every number above; `LIVE=1 ./run.sh`
calls the API for replies not in the cache (`PROVIDER=deepseek` or `PROVIDER=anthropic MODEL=claude-sonnet-5-5`).

### Why you can trust the numbers

- The 64 anomalies were written down and committed before any detector code existed (`git log`).
- Thresholds were picked on a separate tune split by a rule written down first, and committed before the holdout split was run once.
- A catch only counts if that day has a flag the clean data does not. A random alarm landing in the window is not a catch.
- Context is scored by exact match on segment and cause. No LLM grades another LLM.

How it was built and what was tried: [METHODOLOGY.md](METHODOLOGY.md).

## Limitations

- One synthetic shop (Google's `thelook_ecommerce`), one year, two metrics, two dimensions.
- Anomalies are planted, so they are cleaner than real incidents: one cause, one segment, both metrics move together.
- The LLM prompt lists the same causes the anomalies were planted with, so it is told what to look for. A real incident can fit none of them.
- The tune split covers January to May, when the shop had about 90 orders a day; the holdout covers June to November, rising from about 115 to 195 a day on monthly average. Detection is easier later in the year.

## Later

- Let the AI propose the fix itself (run the checks, open the ticket). Not built: today it explains and a person decides.
- An MCP server over `/api/issues`, email as a channel, a hosted version.
