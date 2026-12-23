#!/usr/bin/env python3
"""Record the comparison behind the article. Raw results go to ../results/.

Run from the demo directory, after `./setup.sh` and `docker compose --profile compare up -d --wait replica`:
  python3 bench/evaluate.py load ROUND     checkout under each dashboard design
  python3 bench/evaluate.py queries        per-panel latency, query plans, capacity, storage
"""
import json, os, pathlib, subprocess, sys, threading, time, urllib.request
import run
from run import CHECKOUT_CLIENTS, DASHBOARD_CLIENTS, DASHBOARD_QPS, ORDER_ROWS, PANELS, ROOT, SECONDS
from run import percentile, pinot_query_rows, sh

OUT = ROOT.parent / "results" / f"{ORDER_ROWS // 1_000_000}m"
OUT.mkdir(parents=True, exist_ok=True)
MATVIEW_REFRESH_SECONDS = 5


def compose(*args):
	return subprocess.run(["docker", "compose", "--profile", "compare", *args],
		cwd=ROOT, check=True, capture_output=True, text=True).stdout


def psql(sql, host="postgres"):
	return compose("exec", "-T", "postgres", "env", "PGPASSWORD=postgres",
		"psql", "-h", host, "-U", "postgres", "-d", "shop", "-v", "ON_ERROR_STOP=1", "-Atc", sql)


def panel_sql(design, panel):
	if design == "pinot":
		return (ROOT / "pinot" / f"{panel}.sql").read_text()
	if design == "matview":
		return f"SELECT * FROM mv_{panel.replace('-', '_')};"
	return (ROOT / "bench" / f"pg-{panel}.sql").read_text()


def create_matviews():
	keys = {"sales-per-minute": "minute", "payment-success": "payment_provider", "top-categories": "country, category"}
	for panel in PANELS:
		name = f"mv_{panel.replace('-', '_')}"
		query = panel_sql("primary", panel).strip().rstrip(";")
		psql(f"CREATE MATERIALIZED VIEW IF NOT EXISTS {name} AS {query}")
		psql(f"CREATE UNIQUE INDEX IF NOT EXISTS {name}_key ON {name} ({keys[panel]})")


def refresh_matviews(stop, durations):
	while not stop.is_set():
		start = time.monotonic()
		for panel in PANELS:
			psql(f"REFRESH MATERIALIZED VIEW CONCURRENTLY mv_{panel.replace('-', '_')}")
		durations.append(time.monotonic() - start)
		stop.wait(max(0, MATVIEW_REFRESH_SECONDS - durations[-1]))


def sample_resources(stop, samples):
	while not stop.is_set():
		out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"],
			capture_output=True, text=True).stdout
		for line in out.splitlines():
			s = json.loads(line)
			samples.setdefault(s["Name"].removeprefix("peak-sales-").removesuffix("-1"), []).append(
				(float(s["CPUPerc"].rstrip("%")), s["MemUsage"].split("/")[0].strip()))


def pg_dashboard(design, latencies):
	host = "replica" if design == "replica" else "postgres"
	prefix = "mv" if design == "matview" else "pg"
	if design == "matview":
		files = []
		for panel in PANELS:
			sh(f"echo '{panel_sql(design, panel)}' > /tmp/mv-{panel}.sql")
			files.append(f"-f /tmp/mv-{panel}.sql")
	else:
		files = [f"-f /bench/pg-{p}.sql" for p in PANELS]
	out = sh(f"cd /tmp && rm -f dash.* && pgbench -h {host} -n {' '.join(files)} -c {DASHBOARD_CLIENTS} -j 2 "
		f"-R {DASHBOARD_QPS} -T {SECONDS} -l --log-prefix=dash >/dev/null && cat dash.*")
	for line in out.splitlines():
		f = line.split()
		latencies.append((int(f[2]) - int(f[6])) / 1000)


def load_scenario(design):
	run.reset()
	while design == "replica" and psql("SELECT count(*) FROM orders", "replica") != psql("SELECT count(*) FROM orders"):
		time.sleep(2)
	latencies, refreshes, resources, stop = [], [], {}, threading.Event()
	background = [threading.Thread(target=sample_resources, args=(stop, resources))]
	if design == "matview":
		background.append(threading.Thread(target=refresh_matviews, args=(stop, refreshes)))
	dashboard = None
	if design == "pinot":
		dashboard = threading.Thread(target=run.pinot_dashboard, args=(latencies,))
	elif design != "none":
		dashboard = threading.Thread(target=pg_dashboard, args=(design, latencies))
	for t in background:
		t.start()
	if dashboard:
		dashboard.start()
	log = sh(f"cd /tmp && rm -f tx.* && pgbench -n -f /bench/checkout.sql -c {CHECKOUT_CLIENTS} -j 2 "
		f"-T {SECONDS} -l --log-prefix=tx >/dev/null && cat tx.*")
	if dashboard:
		dashboard.join()
	stop.set()
	for t in background:
		t.join()
	rows = [line.split() for line in log.splitlines()]
	checkout = [int(r[2]) / 1000 for r in rows]
	per_second = {}
	for r in rows:
		per_second[int(r[4])] = per_second.get(int(r[4]), 0) + 1
	return {
		"design": design,
		"transactions_per_second": len(checkout) / SECONDS,
		"checkout_ms": {f"p{p}": percentile(checkout, p / 100) for p in (50, 95, 99)},
		"transactions_each_second": [per_second[k] for k in sorted(per_second)],
		"dashboard_ms": {f"p{p}": percentile(latencies, p / 100) for p in (50, 95, 99)} if latencies else None,
		"dashboard_queries": len(latencies),
		"matview_refresh_s": refreshes,
		"cpu_percent_mean": {k: sum(c for c, _ in v) / len(v) for k, v in resources.items()},
		"memory_last": {k: v[-1][1] for k, v in resources.items()},
	}


def load(round_number):
	create_matviews()
	sh(f"pgbench -n -f /bench/checkout.sql -c {CHECKOUT_CLIENTS} -j 2 -T 10 >/dev/null")  # warm up
	designs = ["none", "primary", "matview", "replica", "pinot"]
	designs = designs[round_number % 5:] + designs[:round_number % 5]  # rotate the order
	for design in designs:
		result = load_scenario(design)
		(OUT / f"load-round{round_number}-{design}.json").write_text(json.dumps(result, indent=1))
		d = result["dashboard_ms"] or {}
		print(f"{design:8} {result['transactions_per_second']:7.0f} tx/s  checkout p99 "
			f"{result['checkout_ms']['p99']:6.1f} ms  dashboard p50 {d.get('p50', 0):6.0f} p99 {d.get('p99', 0):6.0f} ms", flush=True)


def time_query(design, sql):
	"""Server-side execution time in ms, so that client start-up is not counted."""
	if design == "pinot":
		request = urllib.request.Request("http://localhost:8000/query/sql",
			json.dumps({"sql": sql}).encode(), {"Content-Type": "application/json"})
		body = json.load(urllib.request.urlopen(request, timeout=60))
		return body["timeUsedMs"], {k: body[k] for k in ("numDocsScanned", "totalDocs", "numEntriesScannedInFilter", "numSegmentsMatched")}
	plan = json.loads(psql(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}", "replica" if design == "replica" else "postgres"))[0]
	return plan["Execution Time"], plan


def capacity(design):
	"""Dashboard queries per second with 8 clients back to back and no checkout."""
	if design == "pinot":
		count, end = [0] * DASHBOARD_CLIENTS, time.monotonic() + SECONDS
		def client(n):
			while time.monotonic() < end:
				pinot_query_rows(panel_sql("pinot", PANELS[(n + count[n]) % 3]))
				count[n] += 1
		threads = [threading.Thread(target=client, args=(i,)) for i in range(DASHBOARD_CLIENTS)]
		for t in threads:
			t.start()
		for t in threads:
			t.join()
		return sum(count) / SECONDS
	host = "replica" if design == "replica" else "postgres"
	files = " ".join(f"-f /bench/pg-{p}.sql" for p in PANELS)
	out = sh(f"pgbench -h {host} -n {files} -c {DASHBOARD_CLIENTS} -j 2 -T {SECONDS}")
	return float(next(l for l in out.splitlines() if l.startswith("tps")).split()[2])


def queries():
	run.reset()
	create_matviews()
	result = {"rows": ORDER_ROWS, "panels": {}, "capacity_qps": {}}
	for panel in PANELS:
		for design in ("primary", "replica", "pinot"):
			sql = panel_sql(design, panel).strip().rstrip(";")
			time_query(design, sql)  # warm up
			runs = [time_query(design, sql) for _ in range(20)]
			times = [t for t, _ in runs]
			result["panels"].setdefault(panel, {})[design] = {"p50": percentile(times, .5), "p95": percentile(times, .95), "all_ms": times}
			(OUT / f"plan-{panel}-{design}.json").write_text(json.dumps(runs[-1][1], indent=1))
			print(f"{panel:18} {design:8} p50 {percentile(times, .5):7.1f} ms", flush=True)
	for design in ("primary", "replica", "pinot"):
		result["capacity_qps"][design] = capacity(design)
		print(f"capacity {design:8} {result['capacity_qps'][design]:7.1f} q/s", flush=True)
	result["postgres_bytes"] = {
		"table": int(psql("SELECT pg_table_size('orders')")),
		"indexes": int(psql("SELECT pg_indexes_size('orders')")),
	}
	size = json.load(urllib.request.urlopen("http://localhost:9000/tables/orders/size", timeout=60))
	result["pinot_size"] = size
	print("storage", result["postgres_bytes"], "pinot", size.get("reportedSizeInBytes"), flush=True)
	(OUT / "queries.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
	if sys.argv[1] == "load":
		load(int(sys.argv[2]))
	else:
		queries()
