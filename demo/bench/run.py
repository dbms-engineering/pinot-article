#!/usr/bin/env python3
"""Measure checkout throughput alone, then with a dashboard on PostgreSQL or Pinot.

Run from the demo directory: python3 bench/run.py
"""
import json, os, pathlib, sys, subprocess, threading, time, urllib.request

SECONDS = 20
CHECKOUT_CLIENTS = 8
DASHBOARD_CLIENTS = 8
ORDER_ROWS = int(os.environ.get("ORDER_ROWS", 1_000_000))
DASHBOARD_QPS = float(os.environ.get("DASHBOARD_QPS", 8))  # same total rate for both databases
ROOT = pathlib.Path(__file__).resolve().parent.parent
PANELS = ["sales-per-minute", "payment-success", "top-categories"]


def sh(script):
	return subprocess.run(["docker", "compose", "exec", "-T", "bench", "sh", "-c", script],
		cwd=ROOT, check=True, capture_output=True, text=True).stdout


def percentile(values, p):
	values = sorted(values)
	return values[int(p * (len(values) - 1))] if values else float("nan")


def pinot_query_rows(sql):
	request = urllib.request.Request("http://localhost:8000/query/sql",
		json.dumps({"sql": sql}).encode(), {"Content-Type": "application/json"})
	body = json.load(urllib.request.urlopen(request, timeout=30))
	if body.get("exceptions"):
		raise RuntimeError(body["exceptions"])
	return body["resultTable"]["rows"]


def pinot_dashboard(latencies):
	queries = [(ROOT / "pinot" / f"{p}.sql").read_text() for p in PANELS]
	for query in queries:  # warm up, as the PostgreSQL buffers already are
		pinot_query_rows(query)
	end = time.monotonic() + SECONDS

	def client(n):
		due = time.monotonic()
		while due < end:
			time.sleep(max(0, due - time.monotonic()))
			if time.monotonic() >= end:
				break
			start = time.monotonic()
			pinot_query_rows(queries[n % len(queries)])
			latencies.append((time.monotonic() - start) * 1000)
			n += 1
			due += DASHBOARD_CLIENTS / DASHBOARD_QPS

	threads = [threading.Thread(target=client, args=(i,)) for i in range(DASHBOARD_CLIENTS)]
	for t in threads:
		t.start()
	for t in threads:
		t.join()


def pg_dashboard(latencies):
	files = " ".join(f"-f /bench/pg-{p}.sql" for p in PANELS)
	out = sh(f"cd /tmp && rm -f dash.* && pgbench -n {files} -c {DASHBOARD_CLIENTS} -j 2 "
		f"-R {DASHBOARD_QPS} -T {SECONDS} -l --log-prefix=dash >/dev/null && cat dash.*")
	# Log column 3 is the time from statement start to finish in microseconds, plus
	# schedule lag under -R. Column 7 is that lag; subtract it to get execution time.
	for line in out.splitlines():
		f = line.split()
		latencies.append((int(f[2]) - int(f[6])) / 1000)


def reset():
	"""Give every scenario the same table, with no replication backlog left over."""
	sh(f"psql -qc 'DELETE FROM orders WHERE order_id > {ORDER_ROWS}' -c 'VACUUM ANALYZE orders' -c 'CHECKPOINT'")
	lag = ("SELECT coalesce(max(pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn)), 0) "
		"FROM pg_replication_slots")
	deadline = time.monotonic() + 60
	while float(sh(f'psql -Atc "{lag}"')) > 16 * 1024 * 1024:
		if time.monotonic() > deadline:
			raise SystemExit("replication slot did not catch up; check the connector")
		time.sleep(2)
	time.sleep(5)


def run(dashboard):
	reset()
	latencies, worker = [], None
	if dashboard:
		worker = threading.Thread(target=dashboard, args=(latencies,))
		worker.start()
	out = sh(f"cd /tmp && rm -f tx.* && pgbench -n -f /bench/checkout.sql -c {CHECKOUT_CLIENTS} -j 2 "
		f"-T {SECONDS} -l --log-prefix=tx >/dev/null && cat tx.*")
	if worker:
		worker.join()
	checkout = [int(line.split()[2]) / 1000 for line in out.splitlines()]
	row = f"{len(checkout) / SECONDS:8.0f} {percentile(checkout, .5):8.1f} {percentile(checkout, .99):8.1f}"
	if latencies:
		row += f" {len(latencies) / SECONDS:8.1f} {percentile(latencies, .5):8.0f} {percentile(latencies, .99):8.0f}"
	return row


def main():
	sh(f"pgbench -n -f /bench/checkout.sql -c {CHECKOUT_CLIENTS} -j 2 -T 10 >/dev/null")  # warm up, not measured
	print(f"{'dashboard':10} {'orders/s':>8} {'p50 ms':>8} {'p99 ms':>8} {'q/s':>8} {'q p50':>8} {'q p99':>8}")
	scenarios = [("none", None), ("postgres", pg_dashboard), ("pinot", pinot_dashboard)]
	if "--reverse" in sys.argv:
		scenarios.reverse()
	for name, dashboard in scenarios:
		print(f"{name:10} {run(dashboard)}", flush=True)


if __name__ == "__main__":
	main()
