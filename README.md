# Metric Watchdog

**A morning dashboard for business metrics: what moved yesterday, who owns it, and a ready prompt to find the fix.**

Point it at a data source, name the metrics and their owners in one file, and every morning it shows
each number against its normal band. Anything outside the band becomes an alert with an AI-written
summary, a prompt you can paste into your own AI, and a team-chat message that tags the owner.
Everything inside the band stays quiet.

<p align="center"><img src="docs/board.png" alt="The board: summary counts, metric tiles with yesterday against the normal band, the alerts list and breakdowns by traffic source and country" width="100%"></p>

| Open an alert | Morning digest |
|---|---|
| <img src="docs/alert.png" alt="An opened alert: the AI summary, the numbers, the copy-for-your-AI prompt and the team-chat message tagging the owner" width="100%"> | <img src="docs/digest.png" alt="The morning digest: one line per number that needs a look, everything else left out" width="100%"> |

## What each part does

- **Tiles**: each metric yesterday, against its usual level and normal band, with the last four weeks drawn behind it.
- **Breakdowns**: the same numbers split by traffic source and by country, so you see where a move comes from.
- **Alerts**: every day in the last two weeks with a number outside its band. Click one for the AI summary, the numbers, a **Copy for your AI** prompt (the issue, the data, where to look) and the message for the team chat.
- **Team chat**: each metric has an owner in `watchdog.yaml`. The message tags them. Sending is off until you put a Slack webhook in `chat.slack_webhook` and run with `--send`.
- **Morning digest**: "all normal", or one line per number that needs a look. `python dashboard.py digest` prints it, for a daily job such as `0 7 * * * cd /path/to/metric-watchdog && .venv/bin/python dashboard.py digest`.

The board never calls an AI on its own: summaries come from `results/llm_cache.json`. An alert with no
cached reply shows the rules' guess and the prompt to use with your own AI.

## Run it

```bash
./run.sh
```

Needs [uv](https://docs.astral.sh/uv/). Builds the environment, runs the tests and the eval below, and
writes `docs/dashboard.html`: open that file in a browser. No API key and no BigQuery.

```bash
.venv/bin/python dashboard.py                        # board for the last day in the data
.venv/bin/python dashboard.py --date 2026-09-25      # board as of a given morning
.venv/bin/python dashboard.py --demo holdout-03      # plant one test anomaly and show the day it was caught
.venv/bin/python dashboard.py digest                 # print the morning digest
```

The shipped page is the demo: one planted drop in United States orders from the frozen test set, so
there is something to look at. The real data on its last day is all normal, which is the point.

**Another data source** is a change to `watchdog.yaml`: `source` (a CSV, or a DuckDB file with a SQL
query that returns one row per day and segment), `dimensions`, and `metrics` with their owners.
DuckDB needs `uv pip install duckdb`; it was checked to give the same page as the CSV.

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
