# Metric Watchdog

**Morning triage for business metrics, measured against anomalies we planted ourselves.**

A watchdog reads daily orders and revenue, flags unusual moves, and says which segment moved and why.
Most demos of this stop at a screenshot. This one plants 64 known anomalies in a real public dataset
and scores every step against them: what was caught, how fast, how many false alarms, and whether the
explanation names the right segment and cause.

<p align="center"><img src="docs/results.svg" alt="Detection rate by kind of anomaly, and context accuracy for rules and LLM, on the holdout split" width="100%"></p>

## Results (holdout: 40 anomalies, 183 days)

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

## How it works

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

Each alert day becomes one card on the triage screen (`docs/triage.html`): the date, the segment named
by the rules and by the LLM, and in eval mode what was actually injected.

<p align="center"><img src="docs/triage.png" alt="Triage screen: alert cards with the segment and cause named by the rules and by Claude Sonnet 5.5, marked right or wrong against the injected anomaly" width="100%"></p>

## Run it

```bash
./run.sh
```

Needs [uv](https://docs.astral.sh/uv/). Builds the environment, runs the tests, prints every number above
and writes the triage page. No API key and no BigQuery: the daily series is committed in `data/daily.csv`
and LLM replies are cached in `results/llm_cache.json`. `LIVE=1 ./run.sh` calls the API for replies not in
the cache (`PROVIDER=deepseek` or `PROVIDER=anthropic MODEL=claude-sonnet-5-5`).

## Why you can trust the numbers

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
