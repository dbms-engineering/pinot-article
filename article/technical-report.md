# Real-time analytics for peak sales seasons: what African retailers can learn from Black Friday, using Apache Pinot

*By DBMSEG Editorial*

## Summary

A retailer needs live numbers most on the days when the checkout database is busiest. This article describes a design that gives dashboards their own database, Apache Pinot, fed from PostgreSQL by change data capture (CDC). We built the design and compared it with three alternatives on one laptop.

The main findings are:

- Dashboard queries on the primary database reduced checkout throughput by 42% and raised p99 checkout latency from 6.3 ms to 48 ms.
- Materialized views, a read replica, and Pinot all protected checkout. At 1 million orders, this test could not separate them.
- They differed in query capacity. At 5 million orders, Pinot answered 50 dashboard queries per second. A read replica with the same CPU limit answered 4.5.
- Pinot showed a new order about one third of a second after PostgreSQL committed it.
- The pipeline adds operational risk. If CDC stops, PostgreSQL keeps its log files on disk until CDC returns.

Our recommendation is to start with the simplest design that meets your needs. Choose Pinot when many people ask unplanned questions about a large, fast-changing set of orders.

## 1. The problem

It is 09:00 on Black Friday. Your trading team wants sales per minute. Your payments team wants to know which payment method is failing. Your managers refresh both screens every few seconds.

If those screens query the transactional database, they compete with customers for the same CPU.

### 1.1 What Black Friday showed in South Africa

We use South African figures because banks and payment providers there publish them. Test the conclusions against your own data if you trade in other markets.

| Observation | Evidence | Design consequence |
| --- | --- | --- |
| Volume is large | On 27 November 2026, [Capitec reported 39.2 million transactions and FNB reported 6.2 million](https://businessnewssouthafrica.co.za/retail-consumer/black-friday-2026-south-africa-card-spend-online-buy-now-pay-later/) | Plan for a high write rate |
| Transactions grew faster than spend | [Capitec's transaction count rose 14% and its spend rose 8%](https://businessnewssouthafrica.co.za/retail-consumer/black-friday-2026-south-africa-card-spend-online-buy-now-pay-later/) | Measure load in orders, not in rand |
| The peak lasts longer than one day | [For one agency's clients, the Black Friday weekend share of November online sales fell from 30.4% to 28.5%](https://businessnewssouthafrica.co.za/retail-consumer/black-friday-2026-south-africa-card-spend-online-buy-now-pay-later/) | Run the system for weeks, not for one day |
| Payments can fail outside your systems | In 2025, [FNB reported intermittent failures caused by very high transaction volumes](https://stuff.co.za/2025/11/28/fnb-faces-widespread-outage-on-black-friday/) | Show the success rate for each payment method |

### 1.2 Why analytical queries hurt a transactional database

A transactional database such as PostgreSQL stores all the columns of a row together. This layout suits a checkout, which inserts one order and then updates it.

A dashboard query reads a few columns from many rows. "Revenue by country and category for the last 24 hours" reads every order in that period. In our test, PostgreSQL ran this query with a sequential scan of the whole table. It did not use the index on the order time, because the query needed most of the rows.

### 1.3 Requirements

We designed for these requirements:

1. Dashboard load must not slow checkout.
2. A new or changed order must appear within a few seconds.
3. The numbers must match the transactional database.
4. Users must be able to filter and group in ways that you did not plan.
5. Query time must stay acceptable as the number of orders grows.
6. The checkout application must not need code changes.

## 2. What Apache Pinot is

[Apache Pinot](https://pinot.apache.org/) is a distributed database for analytical queries on data that arrives continuously. It stores data by column, so a query reads only the columns that it needs.

### 2.1 Components

A Pinot cluster has [these components](https://docs.pinot.apache.org/basics/concepts/architecture):

| Component | Function |
| --- | --- |
| Controller | Manages table definitions and decides which server holds which data |
| Broker | Receives a query, sends it to the correct servers, and merges the results |
| Server | Stores data and runs queries on it |
| Minion | Runs optional background tasks |
| ZooKeeper | Stores the state of the cluster |

The separation matters during a peak. You can add brokers for more concurrent viewers, or add servers for more data.

### 2.2 Segments

Pinot divides a table into *segments*. A real-time server reads events from Kafka into a *consuming segment* in memory. Queries can read an event as soon as it is in that segment. Later, the server writes the segment to disk as a completed segment, which does not change.

### 2.3 Upsert

An order changes. It starts as `PENDING` and becomes `PAID` or `FAILED`. Completed segments do not change, so Pinot cannot edit the old row. With [upsert](https://docs.pinot.apache.org/build-with-pinot/ingestion/upsert-dedup/upsert), Pinot keeps a map in memory from each primary key to the newest version of that row. Queries read only the newest version.

This feature has a cost. The map uses server memory, and old row versions stay on disk until they are removed.

### 2.4 Indexes

This design uses an inverted index on `country`, `status`, and `payment_provider`, and a range index on `created_at`. Pinot also offers a [star-tree index](https://docs.pinot.apache.org/basics/indexing/star-tree-index), which precomputes totals. The upsert documentation says that upsert tables cannot use it. All Pinot results in this article are without it.

## 3. Options and rationale

### 3.1 Options that we measured

| Option | How it works | Strength | Limit |
| --- | --- | --- | --- |
| Query the primary | Dashboards use the checkout database | No new parts | Takes CPU from checkout |
| Materialized views | PostgreSQL stores precomputed results and refreshes them | Very fast reads, small change | Answers only planned questions, and results are as old as the last refresh |
| Read replica | A second PostgreSQL server receives the changes | Same SQL, any question | Query time grows with the data |
| Pinot with CDC | Changes flow through Kafka to a column database | Fast queries on many rows, scales by adding servers | More systems to operate, and another SQL dialect |

### 3.2 Options that we did not measure

These notes come from the vendors' documentation, not from our tests.

- **ClickHouse** can handle changed rows with [ReplacingMergeTree](https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree). It removes old versions during background merges, so a query needs the `FINAL` modifier for a correct result before a merge.
- **Apache Druid** states that it [does not support single-record updates by primary key](https://druid.apache.org/docs/latest/data-management/update/). You change data by replacing a time range.

Both are serious analytical databases. We chose Pinot for this study because its upsert mode fits an order that changes status, and because it is designed for many concurrent queries. This choice is not a measured ranking.

## 4. The design

![Data flow from checkout to dashboards](figures/pipeline.png)

PostgreSQL records each change in its write-ahead log (WAL). [Debezium](https://debezium.io/) reads the log and sends one event to Kafka for each inserted or updated row. Pinot reads the events. Dashboards query only Pinot.

### 4.1 Design decisions

| Decision | Alternative | Reason | Consequence |
| --- | --- | --- | --- |
| Capture changes from the WAL | The application writes to both systems | No checkout code change, and a failed second write cannot lose an order | You must monitor the replication slot |
| Put Kafka between Debezium and Pinot | Load Pinot in batches | Events arrive in seconds, and Kafka holds them if Pinot is down | You operate Kafka and Kafka Connect |
| Send flat JSON without a schema wrapper | Debezium's full change event | Pinot reads the fields directly | Deleted rows need separate handling |
| Use `order_id` as the Kafka key | Random keys | All versions of one order reach one partition, which upsert requires | Choose the partition count before launch |
| Use upsert in `FULL` mode | Append every event | Each order is counted once | Server memory grows with the number of orders |
| Compare versions by `updated_at` | Order of arrival | A late event cannot replace a newer one | The application must set `updated_at` on every change |
| Route with `strictReplicaGroup` | Default routing | Upsert tables need it for correct results | Less freedom in replica selection |
| Store money as integer cents | Decimal or floating point | Events carry exact values | Dashboards divide by 100 |
| Send a heartbeat every 5 seconds | No heartbeat | PostgreSQL can release old log files when orders are quiet | One small write to the log every 5 seconds |

### 4.2 Implementation

The demo uses PostgreSQL 18, Kafka 4.1.1, Debezium 3.3, and Pinot 1.6.1. These are the important connector settings:

```json
"table.include.list": "public.orders",
"value.converter.schemas.enable": "false",
"transforms": "unwrap",
"transforms.unwrap.type": "io.debezium.transforms.ExtractNewRecordState",
"heartbeat.interval.ms": "5000",
"heartbeat.action.query": "SELECT pg_logical_emit_message(false, 'heartbeat', '')"
```

The schema names the primary key:

```json
"primaryKeyColumns": ["order_id"]
```

The table configuration enables upsert:

```json
"upsertConfig": {
	"mode": "FULL",
	"comparisonColumns": ["updated_at"]
},
"routing": {"instanceSelectorType": "strictReplicaGroup"}
```

The payment panel is the most urgent one during a peak:

```sql
SELECT payment_provider,
	AVG(CASE WHEN status = 'PAID' THEN 1 ELSE 0 END) AS success_rate
FROM orders
WHERE status IN ('PAID', 'FAILED') AND created_at > ago('PT15M')
GROUP BY payment_provider
```

Pinot returns only 10 rows unless you add a `LIMIT` clause. Add one to each query that returns many groups.

## 5. Test method

### 5.1 Environment

All services ran in Docker 28.5.1 on one Apple M2 Pro computer with macOS 27.0.1. Docker had 10 CPUs and 8 GB of memory.

| Service | CPU limit | Memory limit |
| --- | ---: | ---: |
| PostgreSQL primary | 2 | 1.5 GB |
| PostgreSQL replica | 4 | 1.5 GB |
| Pinot, all components in one process | 4 | 3.5 GB |
| Kafka | None | 1 GB |
| Kafka Connect | None | 1.5 GB |

The replica and Pinot had the same CPU limit. Pinot had more memory, which you must consider when you read the query results.

### 5.2 Data and workload

The test data is synthetic. It has five countries, five product categories, and four payment methods, spread over 24 hours.

- **Checkout:** eight clients insert an order and then update its status, as fast as they can. Each order is two transactions.
- **Dashboard:** eight clients send a total of eight queries per second. The queries are sales per minute, payment success, and top categories.
- **Materialized views:** one view for each query, refreshed every 5 seconds with `REFRESH MATERIALIZED VIEW CONCURRENTLY`.

We measured five designs for 20 seconds each, in three rounds. We changed the order of the designs in each round. Before each measurement, we removed the previous test orders from PostgreSQL and waited for CDC to catch up. The tables show medians.

We measured query time and query capacity on a new copy of the data, at 1 million and at 5 million orders. Query time is the server execution time of 20 serial runs.

## 6. Results

### 6.1 Effect on checkout

![Checkout throughput and latency for each design](figures/checkout.png)

| Design | Transactions per second | Change | Checkout p99 | Dashboard median | Dashboard p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| No dashboard | 5,402 | Baseline | 6.3 ms | None | None |
| Primary | 3,155 | 42% lower | 48 ms | 111 ms | 629 ms |
| Materialized views | 5,048 | 7% lower | 6.9 ms | 0.4 ms | 29 ms |
| Read replica | 4,737 | 12% lower | 8.8 ms | 67 ms | 233 ms |
| Pinot | 4,815 | 11% lower | 8.7 ms | 69 ms | 365 ms |

The clear result is the difference between the primary and the other three designs.

Do not rank the other three from this table. Their ranges overlap: 4,974 to 5,370 for materialized views, 4,637 to 5,048 for the replica, and 4,630 to 5,422 for Pinot. The baseline itself varied from 5,154 to 5,737.

### 6.2 Query time as data grows

![Median query time for each panel](figures/latency.png)

From 1 million to 5 million orders, the top categories query changed as follows:

| Design | 1 million orders | 5 million orders |
| --- | ---: | ---: |
| Primary | 121 ms | 831 ms |
| Read replica | 94 ms | 547 ms |
| Pinot | 14 ms | 66 ms |

Pinot's time also grew, but from a much lower value. At 5 million orders it scanned 4.2 million documents for this query. It was fast because it read few columns, not because it skipped rows.

The gap was small for some queries. At 1 million orders, the payment success query took 7 ms on Pinot and 10 ms on the replica. PostgreSQL used its time index well for that query. Pinot's p95 for sales per minute was 37 ms, which was no better than the replica's.

We did not measure materialized views here. A view returns a stored result, so its read time depends on the size of the result, not on the number of orders. Its cost moves to the refresh.

### 6.3 Query capacity

![Dashboard queries per second for each design](figures/capacity.png)

| Design | 1 million orders | 5 million orders |
| --- | ---: | ---: |
| Primary, 2 CPUs | 16.6 q/s | 2.5 q/s |
| Read replica, 4 CPUs | 37.1 q/s | 4.5 q/s |
| Pinot, 4 CPUs | 167.8 q/s | 50.0 q/s |

This is the strongest reason for Pinot in our results. At 5 million orders, one replica could not serve the eight queries per second of our own test workload. Pinot could serve about six times that rate.

### 6.4 CPU and memory

The values are the mean CPU use during the three rounds. A value of 100% is one CPU.

| Design | PostgreSQL primary | Replica | Pinot |
| --- | ---: | ---: | ---: |
| No dashboard | 181% | 33% | 62% |
| Primary | 194% | 23% | 55% |
| Materialized views | 190% | 33% | 58% |
| Read replica | 171% | 136% | 74% |
| Pinot | 176% | 30% | 123% |

The primary used most of its 2 CPU limit in every test, because checkout ran as fast as possible. The replica and Pinot also used CPU when no dashboard queried them, to apply changes. All services ran in every test.

The materialized view refresh took a median of 0.96 seconds in each 5-second cycle at 1 million orders. We did not measure the refresh at 5 million orders. Measure it before you rely on this design, because the refresh reads the base table again.

### 6.5 Storage

| Data | PostgreSQL table and indexes | Pinot |
| --- | ---: | ---: |
| 1 million orders | 135 MB | 43 MB |
| 5 million orders | 677 MB | 243 MB |
| 1 million orders, after the load tests | Not measured | 111 MB |

Pinot used less space for new data. After many updates, it held old row versions and orders that we had deleted from PostgreSQL. Plan for this growth.

### 6.6 Freshness and correctness

We inserted one order, then measured the time until a Pinot query found it. Over 20 samples in each condition, the median was 0.32 seconds with no load and 0.37 seconds at 2,000 orders per second. The maximum was 0.86 seconds.

After that test, we compared the new orders in both systems:

| Status | Orders in PostgreSQL | Orders in Pinot | Total in cents, both systems |
| --- | ---: | ---: | ---: |
| `FAILED` | 12,003 | 12,003 | 1,205,998,298 |
| `PAID` | 67,817 | 67,817 | 6,805,224,213 |

With materialized views, a result can be about 6 seconds old at 1 million orders: the 5-second interval plus the refresh. We did not measure replica delay.

## 6.7 Scale to 10 and 25 million orders

We repeated the tests on a Mac mini with 10 cores and 17 GB of memory. Absolute numbers differ from the laptop runs, so this section has its own 1 million control run. The full tables, logs, and a list of every failure are in [`results/scale-summary.md`](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/scale-summary.md) and [`results/scale-notes.md`](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/scale-notes.md).

| Orders | Primary: checkout (orders/s) | Replica: checkout (orders/s) | Pinot: checkout (orders/s) | Baseline (orders/s) |
| --- | ---: | ---: | ---: | ---: |
| 1 million | 1,218 | 1,244 | 1,089 | 1,180 |
| 10 million | 114 | 1,053 | 1,121 | 1,208 |
| 25 million | 58 | 48 | 562 | 1,050 |

At 25 million orders, the Pinot dashboard thread failed on its first query (error 427), so the Pinot row ran checkout without a dashboard. Do not use it as a measure of Pinot under dashboard load. The replica rows at 25 million orders also varied widely between rounds.

Query results at 10 million orders: top categories took 924 ms on the primary, 605 ms on the replica, and 86 ms on Pinot. Dashboard capacity was 0.97, 1.62, and 41.6 queries per second. Counts and totals matched between PostgreSQL and Pinot. At 25 million orders, single queries on Pinot took 22 to 123 ms, but its capacity measurement failed after the load.

Pinot memory limited the scale. With the demo's 2 GB heap, Pinot stopped with `OutOfMemoryError` at 12.7 million orders. The upsert key map needs roughly 126 bytes of heap per order. At 25 million orders, Pinot needed a 4 GB heap and a 5 GB container, and it spent 38 seconds in garbage collection. We did not run 50 million orders.

## 7. Operational records

These events happened while we built and tested the design. Each one can happen in production.

| Event | Evidence | Cause | Correction |
| --- | --- | --- | --- |
| Kafka Connect stopped | Exit code 137 | The process needed more memory than its 1 GB limit | A 1.5 GB limit and a 1 GB Java heap |
| Pinot refused to create the table | HTTP 400, "No instance found with tag" | The health check passed before the server registered | The setup script tries again |
| PostgreSQL kept 87 MB of log with CDC running | Replication slot query | Only maintenance wrote to the log, so Debezium had no new events to confirm | A heartbeat and a 5-second offset flush |

### 7.1 What happens when CDC stops

We stopped Debezium, ran checkout at full speed for 20 seconds, and started Debezium again:

```text
00:57:02Z before stop: retained=9725 kB active=true
00:57:04Z connector stopped: retained=9732 kB active=false
number of transactions actually processed: 164271
tps = 8218.986860 (without initial connection time)
00:57:24Z after 20 s of checkout: retained=86 MB active=false
00:58:05Z 40 s after restart: retained=1226 kB active=true
```

The log grew by about 76 MB in 20 seconds. A long stop during a peak can fill the database disk, and a full disk stops checkout.

Do these four things before you use CDC in production:

1. Set `max_slot_wal_keep_size`. It limits the log that a slot can keep. If a slot passes the limit, PostgreSQL can invalidate it, and you must take a new snapshot.
2. Create an alert for the size of the retained log.
3. Configure the Debezium heartbeat.
4. Take the first snapshot well before the peak, because it reads the full table.

Use this query for the alert:

```sql
SELECT slot_name, active,
	pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained
FROM pg_replication_slots;
```

## 8. Which design to choose

| Your situation | Start with |
| --- | --- |
| A few fixed reports, and a delay of some seconds or minutes is acceptable | Materialized views or summary tables |
| A small team that asks varied questions, and queries finish fast enough on your data | A read replica |
| Many concurrent viewers, such as merchants who each see their own sales | Pinot |
| Unplanned filters on many millions of fresh orders | Pinot |
| No person who can operate Kafka and Pinot | A simpler design, or a managed service |

### 8.1 Before production

- Run Pinot controllers, brokers, and servers separately, with more than one copy of each segment.
- Plan server memory for the upsert map, and review the [time-to-live settings](https://docs.pinot.apache.org/build-with-pinot/ingestion/upsert-dedup/upsert).
- Decide how to handle deleted rows. This demo does not delete orders from Pinot.
- Give Debezium a database role with only the permissions that it needs. The demo uses the superuser.
- Send personal data to Kafka and Pinot only if a dashboard needs it. POPIA in South Africa applies to these copies.
- Use a current release. Pinot 1.6.1, released on 16 December 2026, includes [security corrections](https://pinot.apache.org/download/).

### 8.2 A plan for the next peak

Black Friday 2027 is on 26 November.

1. **Now:** Record which queries ran on the transactional database this season, and which payment methods failed.
2. **By June:** Try materialized views or a replica. Measure checkout latency while the dashboards run.
3. **By August:** If you need Pinot, run it next to your current reports and compare the totals.
4. **By September:** Load test at several times your highest order rate. Stop CDC during the test and confirm that the alert operates.
5. **By October:** Stop major changes, and train the team that will watch the dashboards.

## 9. Limits of this study

- All services shared one laptop, so they could affect each other. A production test needs separate machines.
- Each load measurement lasted 20 seconds, with three rounds. Longer tests can show effects that we missed.
- The largest data set was 25 million orders, and Pinot's dashboard results at that size are not valid. A large retailer can have much more.
- The Pinot and replica designs use more hardware than the primary alone.
- Pinot had a higher memory limit than the replica.
- We did not tune either database beyond the settings in the demo code.
- Pinot held extra old rows during the load tests. This made its work harder, not easier.

## 10. Conclusion

Moving dashboards off the primary database protects checkout. You do not need Pinot for that step alone. In our test, materialized views and a read replica also did it.

Pinot's advantage appeared when the data grew and the number of queries rose. At 5 million orders it served about 11 times as many queries as a replica with the same CPU limit. The price is Kafka, Debezium, more memory, and a replication slot that you must watch.

## Appendix A: load test records

The raw files are in `results/1m` in the accompanying archive.

| Design | Round | Transactions per second | Checkout p50, p95, p99 (ms) | Dashboard p50, p99 (ms) |
| --- | ---: | ---: | ---: | ---: |
| No dashboard | 1 | 5,737 | 1.2, 2.5, 5.2 | None |
| No dashboard | 2 | 5,402 | 1.2, 2.9, 6.3 | None |
| No dashboard | 3 | 5,154 | 1.2, 3.2, 7.3 | None |
| Primary | 1 | 3,155 | 1.2, 4.3, 48.2 | 111.1, 629 |
| Primary | 2 | 2,779 | 1.2, 5.5, 62.0 | 134.0, 631 |
| Primary | 3 | 3,436 | 1.2, 4.0, 36.5 | 84.0, 450 |
| Matviews | 1 | 4,974 | 1.2, 3.2, 7.2 | 0.4, 50 |
| Matviews | 2 | 5,370 | 1.2, 2.7, 6.0 | 0.3, 21 |
| Matviews | 3 | 5,048 | 1.2, 3.2, 6.9 | 0.4, 29 |
| Replica | 1 | 4,637 | 1.2, 4.0, 9.0 | 59.0, 185 |
| Replica | 2 | 5,048 | 1.2, 3.2, 7.0 | 66.7, 233 |
| Replica | 3 | 4,737 | 1.2, 3.7, 8.8 | 67.1, 263 |
| Pinot | 1 | 4,815 | 1.2, 3.6, 8.7 | 68.6, 365 |
| Pinot | 2 | 5,422 | 1.1, 2.8, 6.6 | 63.2, 165 |
| Pinot | 3 | 4,630 | 1.2, 3.9, 9.8 | 75.2, 527 |

## Appendix B: query time records

| Rows | Query | Primary p50, p95 (ms) | Replica p50, p95 (ms) | Pinot p50, p95 (ms) |
| --- | --- | ---: | ---: | ---: |
| 1 million | Sales per minute | 33, 36 | 31, 37 | 11, 37 |
| 1 million | Payment success | 11, 12 | 10, 12 | 7, 10 |
| 1 million | Top categories | 121, 127 | 94, 99 | 14, 27 |
| 5 million | Sales per minute | 238, 255 | 245, 325 | 68, 104 |
| 5 million | Payment success | 54, 62 | 58, 67 | 12, 38 |
| 5 million | Top categories | 831, 916 | 547, 568 | 66, 80 |

## Appendix C: reproduce the results

Unzip `peak-sales-demo.zip`. You need Docker with 8 GB of memory, and Python 3. Run these commands from the `demo` directory:

```sh
./setup.sh
docker compose --profile compare up -d --wait replica
python3 bench/evaluate.py load 0
python3 bench/evaluate.py load 1
python3 bench/evaluate.py load 2
python3 bench/freshness.py
```

For the query measurements, start with new data. These commands measure 5 million orders:

```sh
docker compose --profile compare down -v
export ORDER_ROWS=5000000
./setup.sh
docker compose --profile compare up -d --wait replica
python3 bench/evaluate.py queries
```

The archive also holds the query plans and the logs from the freshness, correctness, and stopped-connector tests.
