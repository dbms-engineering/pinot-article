# Raw records

- `1m/load-round*-*.json`: checkout, dashboard, CPU and memory for each design and round.
- `1m/queries.json`, `5m/queries.json`: query time, capacity and storage on new data.
- `1m/queries-after-load.json`: query run on a stack that had already done the load tests. Pinot held about 4.1 million documents against PostgreSQL's 1 million, so the article does not use its query times. It is the source of the 111 MB storage figure.
- `*/plan-*.json`: PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` output and Pinot scan statistics.
- `logs/`: freshness, correctness and stopped-connector tests.
