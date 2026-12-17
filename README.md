# Metric Watchdog

**It watches your business metrics every hour and messages the owner in your team chat the moment a number breaks.**

Connect your data once. Metric Watchdog learns each number's normal band, keeps quiet while things are
normal, and when something leaves the band it posts to Slack, Microsoft Teams or Google Chat, tagging
the owner, with an AI-written summary of what moved and where. Your own AI agent can pick the issue up
from a local endpoint and dig in.

<p align="center"><img src="docs/app/board.png" alt="The board: each metric yesterday against its normal band, the alerts of the last two weeks, and breakdowns by country and traffic source" width="100%"></p>

<p align="center"><img src="docs/app/alert-pushed.png" alt="An alert pushed to Slack the moment it was found, tagging the owner, with the AI summary" width="100%"></p>

## Install it with your AI

Clone this repo, open it in Claude Code, Cursor or Gemini, and paste:

```text
Set up Metric Watchdog for my data using INSTALL-WITH-AI.md
```

The agent asks a few short questions (where your data lives, which numbers, who owns each, where to
reach you), writes the config, tests the connection, runs the first check and shows you the board.
[INSTALL-WITH-AI.md](INSTALL-WITH-AI.md) is the file it follows. Alerts use incoming webhooks you create
in your own workspace in a minute; nothing runs in anyone's cloud. Works with a CSV, DuckDB or Postgres
out of the box, and the agent adds BigQuery, Snowflake or another source in a few lines.

To just see the demo (one planted drop in United States orders on a public dataset):

```bash
./run.sh && .venv/bin/python app.py     # then open http://127.0.0.1:8765
```

How fast: it checks every hour, but it judges whole days, which is what the eval below measured. An
issue goes out on the first check after a day's data is complete. Untested so far: a real Slack, Teams
or Google Chat workspace (pushes were tested against a local stand-in), Postgres, and the macOS notification.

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
- An MCP server over `/api/issues`, email as a built-in channel.
