#!/usr/bin/env python3
"""Time how long a committed order takes to show up in Pinot, idle and under load."""
import subprocess, threading, time
from run import CHECKOUT_CLIENTS, percentile, pinot_query_rows, sh


def probe(label):
	delays = []
	for _ in range(20):
		order_id = sh("psql -Atqc \"INSERT INTO orders (country, category, payment_provider, status, "
			"amount_cents) VALUES ('KE', 'home', 'card', 'PAID', 100) RETURNING order_id\"").strip()
		start = time.monotonic()
		while not pinot_query_rows(f"SELECT order_id FROM orders WHERE order_id = {order_id}"):
			if time.monotonic() - start > 60:
				raise SystemExit(f"order {order_id} never reached Pinot")
			time.sleep(0.02)
		delays.append(time.monotonic() - start)
		time.sleep(0.5)
	print(f"{label:12} p50 {percentile(delays, .5):6.2f} s   max {max(delays):6.2f} s")


probe("idle")
# Rate-limited load, about a third of the unloaded maximum measured by run.py.
load = threading.Thread(target=sh, args=(
	f"pgbench -n -f /bench/checkout.sql -c {CHECKOUT_CLIENTS} -j 2 -R 2000 -T 40 >/dev/null",))
load.start()
time.sleep(5)
probe("2000 ord/s")
load.join()
