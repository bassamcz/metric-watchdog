"""Build data/daily.csv from a DuckDB copy of bigquery-public-data.thelook_ecommerce.

The copy is made by golden-mayor's load_data.py (github.com/bassamcz/golden-mayor).
daily.csv is committed, so nobody needs BigQuery to run the eval; this script only regenerates it.
Grain: UTC day x traffic_source x country. Metrics use golden-mayor's certified definitions:
  orders  = orders of every status, by order date
  revenue = sale_price of items not Cancelled and not Returned, by item date
"""
import os
import sys

import duckdb

DB = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/Projects/golden-mayor/data/thelook.duckdb")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "daily.csv")
START, END = "2025-12-01", "2026-12-01"  # 365 full days; the copy ends mid-day on 2026-12-14
COUNTRIES = ["China", "United States", "Brasil", "South Korea", "France", "United Kingdom"]
country = f"CASE WHEN u.country IN ({', '.join(repr(c) for c in COUNTRIES)}) THEN u.country ELSE 'Other' END"

con = duckdb.connect(DB, read_only=True)
con.execute("SET TimeZone = 'UTC'")
con.execute(f"""
COPY (
  WITH o AS (
    SELECT CAST(o.created_at AS DATE) AS day, u.traffic_source, {country} AS country, COUNT(*) AS orders
    FROM orders o JOIN users u ON u.id = o.user_id
    WHERE o.created_at >= '{START}' AND o.created_at < '{END}'
    GROUP BY ALL),
  r AS (
    SELECT CAST(oi.created_at AS DATE) AS day, u.traffic_source, {country} AS country, SUM(oi.sale_price) AS revenue
    FROM order_items oi JOIN users u ON u.id = oi.user_id
    WHERE oi.status NOT IN ('Cancelled', 'Returned') AND oi.created_at >= '{START}' AND oi.created_at < '{END}'
    GROUP BY ALL),
  grid AS (
    SELECT * FROM (SELECT DISTINCT day FROM o) CROSS JOIN (SELECT DISTINCT traffic_source FROM o)
      CROSS JOIN (SELECT DISTINCT country FROM o))
  SELECT g.day, g.traffic_source, g.country, COALESCE(o.orders, 0) AS orders, ROUND(COALESCE(r.revenue, 0), 2) AS revenue
  FROM grid g LEFT JOIN o USING (day, traffic_source, country) LEFT JOIN r USING (day, traffic_source, country)
  ORDER BY ALL
) TO '{OUT}' (HEADER)""")
print(con.execute(f"SELECT COUNT(*), COUNT(DISTINCT day), SUM(orders), ROUND(SUM(revenue)) FROM '{OUT}'").fetchone())
