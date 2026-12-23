#!/usr/bin/env python3
"""Pinot dashboard capacity that survives errors: same loop as evaluate.capacity("pinot")
(8 clients back to back, 20 s, panels rotated), but a failed query is counted and the client
carries on. evaluate.capacity() lets the first exception end the client thread, which at 25M
rows (Pinot heap exhausted, error 427) makes its q/s meaningless.
Run from demo/ with ORDER_ROWS set. Writes ../results/<N>m/capacity-pinot-tolerant.json
"""
import json, pathlib, sys, threading, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "demo" / "bench"))
import run, evaluate
from run import DASHBOARD_CLIENTS, PANELS, SECONDS, pinot_query_rows

ok, err, lat, errors = [0] * DASHBOARD_CLIENTS, [0] * DASHBOARD_CLIENTS, [], {}
end = time.monotonic() + SECONDS

def client(n):
	i = 0
	while time.monotonic() < end:
		sql = evaluate.panel_sql("pinot", PANELS[(n + i) % 3]); i += 1
		t = time.monotonic()
		try:
			pinot_query_rows(sql); ok[n] += 1; lat.append((time.monotonic() - t) * 1000)
		except Exception as e:
			err[n] += 1; errors[str(e)[:120]] = errors.get(str(e)[:120], 0) + 1

threads = [threading.Thread(target=client, args=(i,)) for i in range(DASHBOARD_CLIENTS)]
[t.start() for t in threads]; [t.join() for t in threads]
res = {"seconds": SECONDS, "ok": sum(ok), "errors": sum(err), "ok_qps": sum(ok) / SECONDS,
	"ok_latency_ms_p50": run.percentile(lat, .5), "ok_latency_ms_p99": run.percentile(lat, .99), "error_messages": errors}
print(json.dumps(res, indent=1))
(evaluate.OUT / "capacity-pinot-tolerant.json").write_text(json.dumps(res, indent=1))
