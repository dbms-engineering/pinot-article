# Raw records

- `1m/load-round*-*.json`: checkout, dashboard, CPU and memory for each design and round.
- `1m/queries.json`, `5m/queries.json`: query time, capacity and storage on new data.
- `1m/queries-after-load.json`: query run on a stack that had already done the load tests. Pinot held about 4.1 million documents against PostgreSQL's 1 million, so the article does not use its query times. It is the source of the 111 MB storage figure.
- `*/plan-*.json`: PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` output and Pinot scan statistics.
- `logs/`: freshness, correctness and stopped-connector tests.
- `10m/`, `25m/`: the same records for 10 and 25 million orders, plus `queries-aligned.json` (windows anchored to the data), `correctness.log`, `setup-timing.log`, `docker-stats-load.csv`, `run-*.log`. `25m/capacity-pinot-tolerant.json` is a Pinot capacity run that counts errors.
- `1m-control/`: the 1 million run repeated on the machine used for 10M and 25M. Compare the 10M and 25M checkout numbers with this, not with `1m/`.
- `scale-summary.md`, `scale-notes.md`: tables, commands, timings and everything that failed. `scale-logs/` holds the logs of failed attempts. `tools/` holds the scripts and override files.
