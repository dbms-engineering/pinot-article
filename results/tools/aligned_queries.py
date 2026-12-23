#!/usr/bin/env python3
"""Supplemental query benchmark with the time windows anchored to the data.

Why: the dashboard queries use `now() - interval` / `ago('PT..')`, and demo/postgres/init.sql
stamps rows relative to the moment its INSERT starts. At tens of millions of rows the load takes
long enough that the newest row is already older than the 15-minute window by the time the
benchmark runs, so `payment-success` scans an empty window. This script runs the same three
queries on primary, replica and Pinot, with `now()` replaced by the newest `created_at` in the
table (a fixed anchor), so each window holds the same share of the data as on a fresh load.
Method otherwise identical to evaluate.queries(): 1 warm-up, 20 timed runs, server-side time,
then 8 clients back to back for 20 s. Run before the checkout load tests.

Run from the demo directory with ORDER_ROWS set (and COMPOSE_FILE if you use an override):
  ORDER_ROWS=10000000 python3 ../results/tools/aligned_queries.py
Writes ../results/<N>m/queries-aligned.json
"""
import json, pathlib, re, subprocess, sys, threading, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "demo" / "bench"))
import run
import evaluate
from evaluate import OUT, psql, panel_sql, time_query, create_matviews
from run import DASHBOARD_CLIENTS, ORDER_ROWS, PANELS, SECONDS, percentile, pinot_query_rows, sh

anchor = float(psql("SELECT extract(epoch from max(created_at)) FROM orders").strip())
now_epoch = time.time()


def pg_sql(panel):
	return panel_sql("primary", panel).replace("now()", f"to_timestamp({anchor})")


def pinot_sql(panel):
	def sub(m):
		secs = int(m.group(1)) * (60 if m.group(2) == "M" else 3600)
		return str(int((anchor - secs) * 1000))
	return re.sub(r"ago\('PT(\d+)([MH])'\)", sub, panel_sql("pinot", panel))


def window_counts():
	"""Rows inside each panel's window, on both systems, as a sanity check."""
	out = {}
	for label, secs in (("15m", 900), ("60m", 3600), ("24h", 86400)):
		pg = int(psql(f"SELECT count(*) FROM orders WHERE created_at > to_timestamp({anchor - secs})").strip())
		rows = pinot_query_rows(f"SELECT COUNT(*) FROM orders WHERE created_at > {int((anchor - secs) * 1000)}")
		out[label] = {"postgres": pg, "pinot": rows[0][0]}
	return out


def capacity(design):
	if design == "pinot":
		queries = [pinot_sql(p) for p in PANELS]
		count, end = [0] * DASHBOARD_CLIENTS, time.monotonic() + SECONDS
		def client(n):
			while time.monotonic() < end:
				pinot_query_rows(queries[(n + count[n]) % 3])
				count[n] += 1
		threads = [threading.Thread(target=client, args=(i,)) for i in range(DASHBOARD_CLIENTS)]
		[t.start() for t in threads]
		[t.join() for t in threads]
		return sum(count) / SECONDS
	host = "replica" if design == "replica" else "postgres"
	files = []
	for p in PANELS:
		sh(f"cat > /tmp/aligned-{p}.sql <<'EOF'\n{pg_sql(p)}\nEOF")
		files.append(f"-f /tmp/aligned-{p}.sql")
	out = sh(f"pgbench -h {host} -n {' '.join(files)} -c {DASHBOARD_CLIENTS} -j 2 -T {SECONDS}")
	return float(next(l for l in out.splitlines() if l.startswith("tps")).split()[2])


def main():
	run.reset()
	result = {"rows": ORDER_ROWS, "anchor_epoch": anchor, "anchor_age_seconds_at_start": now_epoch - anchor,
		"window_row_counts": window_counts(), "panels": {}, "capacity_qps": {}}
	print("anchor age at start (s):", round(now_epoch - anchor), "window counts:", result["window_row_counts"], flush=True)
	for panel in PANELS:
		for design in ("primary", "replica", "pinot"):
			sql = (pinot_sql(panel) if design == "pinot" else pg_sql(panel)).strip().rstrip(";")
			time_query(design, sql)
			runs = [time_query(design, sql) for _ in range(20)]
			times = [t for t, _ in runs]
			result["panels"].setdefault(panel, {})[design] = {"p50": percentile(times, .5), "p95": percentile(times, .95), "all_ms": times}
			print(f"{panel:18} {design:8} p50 {percentile(times, .5):7.1f} ms", flush=True)
	for design in ("primary", "replica", "pinot"):
		result["capacity_qps"][design] = capacity(design)
		print(f"capacity {design:8} {result['capacity_qps'][design]:7.1f} q/s", flush=True)
	(OUT / "queries-aligned.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
	main()
