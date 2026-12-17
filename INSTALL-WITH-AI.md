# Install Metric Watchdog (instructions for your AI agent)

You are a coding agent (Claude Code, Cursor, Gemini or similar) setting up Metric Watchdog for the
person you are working with. At the end they have a local app that checks their metrics every hour
and messages the owner in their team chat when a number leaves its normal band.

How to work:

- Ask one short question at a time. Offer a sensible default so they can just say yes.
- Do the technical work yourself. Never ask them to edit a file.
- Webhook URLs and passwords are secrets: write them only to `watchdog.local.yaml` (git ignores it),
  never print them back in full, never commit them.
- Ask before you install a background job or anything outside this folder.

## 1. Install

If you were given only the link, clone it first (ask where they keep projects):

```bash
git clone https://github.com/bassamcz/metric-watchdog.git && cd metric-watchdog
```

```bash
./run.sh
```

It needs [uv](https://docs.astral.sh/uv/) (install it if `uv` is missing). It builds `.venv`, runs the
tests and the eval. All tests must pass before you go on.

## 2. Ask these questions

1. **Where is the data?** A CSV file, a DuckDB file, Postgres, or a warehouse (BigQuery, Snowflake, other).
   Then: which table or file, and how they log in (you need read access only).
2. **Which numbers matter?** For example orders, revenue, sign-ups. Each becomes a metric.
3. **Split by what?** For example country, traffic source, plan. These are the breakdowns. Two or three is plenty.
4. **Who owns each number?** A name and their chat handle (`@jana`). The alert tags them.
5. **Where should alerts go?** Slack, Microsoft Teams, Google Chat, email, or nowhere yet. See step 5.
6. **How often to check?** Default every 60 minutes, morning summary after 07:00.

## 3. Shape the data

The watchdog reads one row per day and segment:

| day | country | traffic_source | orders | revenue |
|---|---|---|---|---|
| 2026-11-30 | China | Search | 12 | 815.40 |

- If their data is raw events or orders, write the SQL that groups it into this shape (`GROUP BY day, <breakdowns>`).
- It needs at least 8 weeks of daily history before it can judge a day.
- Days are whole calendar days. Today, while still loading, is skipped on purpose.

## 4. Write the config

Write `watchdog.local.yaml` in this folder. Each top-level section you write replaces the same section
of `watchdog.yaml`, so write each section in full. Template:

```yaml
source:
  type: duckdb                 # csv, duckdb or postgres (or one you add in step 7)
  path: /path/to/data.duckdb   # csv/duckdb: a file; postgres: postgresql://user@host:5432/db
  sql: SELECT day, country, traffic_source, orders, revenue FROM daily   # duckdb and postgres
  day_column: day
  description: Shop orders and revenue by country and traffic source   # shown to the AI summary
dimensions:
  country: Country
  traffic_source: Traffic source
metrics:
  - {column: orders, label: Orders, unit: orders, definition: all orders by order date,
     owner: {name: Jana Novak, handle: "@jana"}}
  - {column: revenue, label: Revenue, unit: USD, definition: paid revenue by order date,
     owner: {name: Tomas Dvorak, handle: "@tomas"}}
chat:
  slack_webhook: ""
  teams_webhook: ""
  google_chat_webhook: ""
  desktop: false               # true: also a macOS notification
app:
  check_every_minutes: 60
  digest_hour: 7
  demo_anomaly: ""             # must be empty for real data
```

Postgres reads through DuckDB: run `uv pip install -p .venv/bin/python duckdb` first. In its `sql`,
tables are under `pg`, for example `FROM pg.public.daily`. DuckDB files need the same install.

## 5. Get the webhook URLs

Each takes about a minute, in the user's own workspace. Nothing is hosted by us. Walk them through it,
then put the URL in `chat`.

- **Slack:** api.slack.com/apps, Create New App, From scratch, pick the workspace. Incoming Webhooks,
  turn on, Add New Webhook to Workspace, pick the channel, copy the `https://hooks.slack.com/...` URL.
- **Microsoft Teams:** in the channel, the three dots, Workflows, the template "Post to a channel when a
  webhook request is received". Finish it and copy the URL it shows. Watchdog sends it an Adaptive Card.
- **Google Chat** (Google Workspace accounts): open the space, Apps and integrations, Webhooks, Add
  webhook, name it Metric Watchdog, copy the URL. Google Meet has no chat webhook; use the Chat space.
- **Email:** not built in. If they want the morning summary by email and their machine can already
  send mail (`mail` or `msmtp` with their own SMTP), offer this cron line, and ask before adding it:
  `0 7 * * * cd /path/to/metric-watchdog && .venv/bin/python dashboard.py digest | mail -s "Metric Watchdog" them@example.com`

## 6. Test it and show them

```bash
.venv/bin/python dashboard.py digest
```

This connects, scores the latest complete day and prints the summary. An error names the missing
column or the connection problem: fix the config and run it again. Then:

```bash
.venv/bin/python dashboard.py --out docs/my-board.html
```

Open `docs/my-board.html` for them: the board with their own numbers. To check a webhook, send one
test message with Python's `dashboard.send(cfg, "Metric Watchdog is connected")` after `cfg = dashboard.load_config()`.

Last, the app that keeps watching. It runs until stopped, so tell them to start it in their own
terminal (do not leave it running in your session):

```bash
.venv/bin/python app.py        # then open http://127.0.0.1:8765
```

Board, Reach-outs (every message it sent) and Your AI (`GET http://127.0.0.1:8765/api/issues` returns
open issues with the numbers and a ready prompt, for any agent). If they want it to start on login,
offer a launchd job (macOS) or a systemd user service (Linux), and ask first.

## 7. A source that is not supported yet (BigQuery, Snowflake, other)

Add one branch to `load_source` in `dashboard.py`, next to `csv`, `duckdb` and `postgres`. It must
return a pandas DataFrame from `src["sql"]`. Use the vendor's own Python client and its usual login
(environment or the vendor's CLI login), never a key in the config. Install the client into `.venv`.

```python
    elif src["type"] == "bigquery":  # pip install google-cloud-bigquery db-dtypes; login: gcloud auth application-default login
        from google.cloud import bigquery
        df = bigquery.Client().query(src["sql"]).to_dataframe()
    elif src["type"] == "snowflake":  # pip install "snowflake-connector-python[pandas]"; login from SNOWFLAKE_* env vars
        import snowflake.connector
        con = snowflake.connector.connect(account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
                                          authenticator="externalbrowser", warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE"))
        df = con.cursor().execute(src["sql"]).fetch_pandas_all()
        df.columns = [c.lower() for c in df.columns]
```

Then `type: bigquery` (or `snowflake`) in `watchdog.local.yaml`, run `.venv/bin/python -m pytest -q tests`
and step 6 again. These two branches are examples and have not been run here.

## 8. Tell them what you set

In a few lines: the source, the metrics with their owners, where alerts go, how often it checks, and
the command to start the app. Mention that the detector was measured on planted anomalies (README,
"How we know the alerts are right") and that numbers inside their normal band stay quiet.
