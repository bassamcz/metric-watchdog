# Methodology

## Data

`build_series.py` turns golden-mayor's DuckDB copy of `bigquery-public-data.thelook_ecommerce` into
`data/daily.csv`: one row per UTC day, traffic source (5) and country (6 largest, rest as Other),
for 2025-12-01 to 2026-11-30. Two metrics, with golden-mayor's certified definitions:
- orders: orders of every status, by order date
- revenue: sale price of items not Cancelled and not Returned, by item date

## Planted anomalies

`inject.py freeze` wrote `injections.yaml` once, with fixed seeds. Each anomaly hits one segment and
scales both metrics there:

| Kind | Segments | Shape |
|---|---|---|
| drop | Search, Organic, China, United States, Brasil | 30 to 70% lower for 5 to 10 days |
| spike | any segment with at least 5% of orders | 2 to 4 times higher for 1 day |
| drift | the same 5 large segments | slides linearly to 30 to 60% of normal over 21 days |
| broken data | the same 5 large segments | zero for 1 to 2 days, like a missing load |

Two splits, different seeds and different months: tune (24 anomalies, Jan to May) and holdout
(40 anomalies, Jun to Nov). Each anomaly is scored in its own copy of the year, so they never overlap.

## Detector

Every series (each metric in total and per segment) is compared with the 28 days before:
- day check: today against the trailing median, in robust z units (MAD)
- week check: the median of the last 7 days against the 28 days before them (catches drift)

The baseline is moved forward by the total's own growth rate, measured from past days only.
An alert day is any day where some series crosses a threshold. The growth correction was checked by
the median z on the clean series over all months, holdout months included (no anomalies in it):
before, totals sat at +0.9 week z (+2 by November); after, about 0. That is a look at the holdout
months during development, on clean data only; it fixed a bias, it did not pick a threshold.

## Scoring

- Caught: an alert day between the anomaly's start and 3 days after its end that has at least one flag the clean data does not have on that day.
- Days to detect: first such day minus the start.
- False alarm days: alert days on the clean series.
- Context: on the first caught day, `(dimension, segment)` and `cause` must exactly equal what was injected. The rules and the LLM see the same inputs: the flagged series and every segment's last 10 days with its usual level.

## How the detector got here (tune split only)

| Step | Thresholds (day, week) | Caught (of 24) | False alarm days per 30 | Why it changed |
|---|---|---|---|---|
| Totals only, mean-based week check | 4, 4 | 7 | 2 or fewer | Most anomalies move the total less than daily noise (about 9%) |
| + every segment watched | 4, 4 | 24 | 16.2 | Catches everything, but small segments alarm constantly |
| + week check on medians, not means | 5, 4 | 23 | 9.2 | One big basket no longer moves a week |
| + catch must be new vs clean data | 5, 4 | 18 | 9.2 | 5 earlier "catches" were chance alarms inside the window |
| + baseline moved forward by growth | 5, 4 | 18 | 8.8 | A growing shop had read as a constant small spike |
| Picked by the rule below | 6, 5 | 12 | 2.0 | Trades recall for about one false card every two weeks |

Only the last row is reproducible from git: the rows above it come from intermediate code that was
changed in place and not committed. The rule and its output were committed together, so "written
before it ran" rests on this account, not on git.

Selection rule, written in `tune.py` before it ran: the highest tune recall with at most 4 false alarm
days per 30 clean days, ties to fewer false alarms. Picked: day check 6, week check 5. The full grid
is in `results/tune-grid.txt`. A minimum relative-change filter was tried and removed: it changed nothing.

The rule context was also tuned on tune only: rank flagged segments by absolute move in orders (so a
tiny segment at zero cannot outrank a large one), then zero means broken data, up means spike, only
the week check firing means drift, otherwise drop. Revenue moving without orders means noise.

## LLM context

`llm.py` sends one prompt per alert day: the flagged series, then every segment's last 10 days of orders
and revenue with its usual level. No labels, no dates of injections. The model returns JSON:
dimension, segment, cause (drop, spike, drift, broken_data or noise), real_issue, one-sentence explanation.
The prompt was written once and not changed after seeing results.

- DeepSeek V4 Flash runs with thinking off: with thinking on, two test calls spent 2,000 and 8,000 tokens thinking and returned no answer.
- Claude Sonnet 5.5 runs with adaptive thinking at low effort.
- Spend, 2026-12-16: Sonnet $0.25 at list price. DeepSeek at most $0.13 at an assumed upper-bound price, counting two discarded test calls with thinking on. Total under $0.40.
- Every reply is cached in `results/llm_cache.json` (keyed by model and prompt) with its token usage, so the eval re-runs offline and anyone can read every answer.

| Holdout, 27 caught anomalies | Segment right | Cause right | Both right | Real incidents kept | False alarm days dismissed (of 16) |
|---|---|---|---|---|---|
| Rules | 23 | 14 | 14 | 25 | 7 |
| DeepSeek V4 Flash | 23 | 22 | 19 | 21 | 11 |
| Claude Sonnet 5.5 | 23 | 21 | 21 | 19 | 16 |

On tune (12 caught), both LLMs got 9 right against 6 for the rules. On holdout, Sonnet's wrong causes
are mostly "noise" for a real incident (4 of 6); DeepSeek's mostly swap drop and drift (4 of 5).

## Limits of the method

- Precision per alert day is reported but depends on the incident rate: here one incident per period, so clean-data alarms dominate it. False alarm days per 30 is the number to read.
- 40 holdout anomalies is small: one anomaly is 2.5 points of recall.
- The dataset is synthetic and grows fast, about 2.5 times in a year.
- The prompt's cause list mirrors the four planted shapes, the same "written with the answers in view" weakness as golden-mayor's metrics. Real incidents will not all fit.
