# Black Friday broke the dashboard, not the checkout: real-time analytics with Apache Pinot

Your managers refresh the sales screen every few seconds on the busiest day of the year. Here is how those refreshes can slow your checkout, and how Apache Pinot takes them off your database.

*By DBMSEG Editorial · December 2026 · 7 min read*

It is 09:00 on Black Friday. Trading wants sales per minute. Payments wants to know which provider is failing. Both teams refresh their screens every few seconds.

If those screens query the database that takes your orders, they compete with customers for the same CPU. We measured how much, using [the checkout load test in our repository](https://github.com/dbms-engineering/using-apache-pinot/blob/main/demo/bench/run.py). Dashboard queries on the primary database cut checkout throughput by **42%** and made the slow end of checkout almost eight times worse: p99 latency, the time that 99 in 100 checkouts beat, rose from 6.3 ms to 48.2 ms.

Nobody notices an analytics query. They notice the checkout page that hangs.

![Checkout throughput under each design](figures/checkout.png)

## Why Apache Pinot?

The problem is not that dashboards are heavy. It is that they share a machine with the system that makes you money.

[Apache Pinot](https://pinot.apache.org/) is a database built for one job: fast analytical queries on data that keeps arriving. You keep PostgreSQL for orders. You copy each change to Pinot as it happens, and the dashboards query Pinot instead.

![The pipeline: checkout, PostgreSQL, Debezium, Kafka, Pinot, dashboards](figures/pipeline.png)

The copy does not touch your checkout queries. Debezium reads PostgreSQL's change log, which the database writes anyway, and sends each change to Kafka. Pinot reads from Kafka. Your application code does not change.

The African context makes this more urgent. On 27 November 2026, [Capitec reported 39.2 million transactions and FNB 6.2 million](https://businessnewssouthafrica.co.za/retail-consumer/black-friday-2026-south-africa-card-spend-online-buy-now-pay-later/). In 2025, [FNB reported intermittent failures caused by very high volumes](https://stuff.co.za/2025/11/28/fnb-faces-widespread-outage-on-black-friday/). Peaks are real, and so are the failures that come with them.

## Reasons to use Apache Pinot

We ran the same checkout load against four designs, three times each, with dashboards querying at the same time. The [raw results for every run](https://github.com/dbms-engineering/using-apache-pinot/tree/main/results/1m) are in the repository.

| Design | Checkout throughput (orders/s) | p99 checkout latency (ms) |
| --- | ---: | ---: |
| No dashboards (baseline) | 5,402 | 6.3 |
| Dashboards on the primary database | 3,155 | 48.2 |
| Materialized views | 5,048 | 6.9 |
| Read replica | 4,737 | 8.8 |
| Apache Pinot | 4,815 | 8.7 |

The p99 column is the time within which 99% of checkouts finished. Lower is better.

All three designs that move dashboards off the primary kept checkout within 13% of the baseline throughput. At 1 million orders, a read replica or a materialized view is a sound first step. Pinot's advantages show up in three other places.

**1. It keeps answering as data grows.** We repeated the dashboard queries at 5 million orders, with the same CPU limit on the replica and on Pinot ([results](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/5m/queries.json)).

![Dashboard queries answered per second, replica and Pinot](figures/capacity.png)

| Orders | Read replica (queries/s) | Apache Pinot (queries/s) |
| --- | ---: | ---: |
| 1 million | 37 | 168 |
| 5 million | 4.5 | 50 |

The heaviest query, top categories, took 547 ms on the replica and 66 ms on Pinot.

**2. It is fresh.** A new order appeared in Pinot a median of 0.37 seconds after PostgreSQL committed it, while we ran 2,000 orders per second. The slowest was 0.86 seconds. See [`freshness.py`](https://github.com/dbms-engineering/using-apache-pinot/blob/main/demo/bench/freshness.py) and its [log](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/logs/freshness.log).

**3. It is smaller.** The same 1 million orders took 135 MB in PostgreSQL and 43 MB in Pinot, because Pinot stores data by column and compresses it.

The numbers also matched. We compared order counts and totals for each payment status in both systems, and they were identical ([`correctness.log`](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/logs/correctness.log)).

## What happens at 10 and 25 million orders

Engineers often say that you do not need Pinot at 1 million orders. They are right, and the 1 million results above show it. So we ran the same tests at 10 and 25 million orders on a second machine, a Mac mini, with its own 1 million control run. [All records are in the repository](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/scale-summary.md).

| At 10 million orders | Primary | Read replica | Apache Pinot |
| --- | ---: | ---: | ---: |
| Top categories, median (ms) | 924 | 605 | 86 |
| Dashboard capacity (queries/s) | 1.0 | 1.6 | 41.6 |
| Checkout throughput with dashboards on (orders/s) | 114 | 1,053 | 1,121 |
| p99 checkout latency (ms) | 223 | 38 | 22 |
| Data size | 1.35 GB | 1.35 GB | 0.49 GB |

Checkout without any dashboards ran at 1,208 orders per second on this machine, so the primary lost 91% of its throughput and Pinot lost 7%. At 1 million orders on the same machine, dashboards on the primary cost nothing. The problem appears with scale, and it appears quickly.

Pinot also has a cost that grows with scale: **memory**. With upsert on, Pinot keeps a map of every order key on the heap, about 126 bytes per order in our test. A 2 GB heap ran out at 12.7 million orders. At 25 million orders we needed a 4 GB heap and a 5 GB container, and the server was still close to its limit. After the load, dashboard queries timed out. Size the Pinot heap from your order count before the peak, and test it at that count. The [25 million order notes](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/scale-notes.md) record every step.

## A guide to using Apache Pinot

This is the shortest path from an orders table to a live dashboard. The [demo repository](https://github.com/dbms-engineering/using-apache-pinot) runs all of it: `demo/compose.yaml` starts the stack and `demo/setup.sh` creates the connector and the Pinot table.

**Step 1. Let PostgreSQL publish its changes.** Set `wal_level = logical` and create a replication user.

**Step 2. Connect Debezium.** It reads the change log and writes to Kafka. Two settings matter more than the rest:

```json
"transforms.unwrap.type": "io.debezium.transforms.ExtractNewRecordState",
"heartbeat.interval.ms": "5000"
```

The first gives Pinot flat rows instead of nested change events. The second stops PostgreSQL from keeping log files for a slot that nobody reads. We tested this by stopping the connector: after 20 seconds of load, PostgreSQL held 86 MB of log, and it fell back to 1.2 MB after the restart ([log](https://github.com/dbms-engineering/using-apache-pinot/blob/main/results/logs/connector-stopped.log)).

**Step 3. Describe the table in Pinot.** Orders change status, from pending to paid to failed. Turn on upsert so Pinot keeps the newest version of each order:

```json
"upsertConfig": {
  "mode": "FULL",
  "comparisonColumns": ["updated_at"]
},
"routing": {"instanceSelectorType": "strictReplicaGroup"}
```

Upsert keeps every key in memory, so plan the heap: about 126 bytes per order in our test.

Add indexes for the columns that dashboards filter on, such as `country`, `status`, and `payment_provider`.

**Step 4. Write the dashboard query in SQL.** There is nothing new to learn.

```sql
SELECT country, category, SUM(amount_cents) AS revenue_cents
FROM orders
WHERE status = 'PAID' AND created_at > ago('PT24H')
GROUP BY country, category
ORDER BY revenue_cents DESC
LIMIT 25
```

**Step 5. Prove it before the peak.** Run a load test on checkout with and without the dashboards, as [`run.py`](https://github.com/dbms-engineering/using-apache-pinot/blob/main/demo/bench/run.py) does. Then compare Pinot's totals with PostgreSQL's, as [`evaluate.py`](https://github.com/dbms-engineering/using-apache-pinot/blob/main/demo/bench/evaluate.py) does. Do this in October, not on 26 November 2027.

## Use cases

Any screen that asks "what is happening now?" on data that never stops is a candidate.

- **Trading floor.** Sales per minute, by country, category, and channel. This is the dashboard that started this article.
- **Payment health.** The success rate for each payment provider. When a provider degrades on a peak day, you want to know in seconds so you can route customers elsewhere.
- **Stock and promotions.** Which promotion converts, and which product sells out first.
- **Customer-facing numbers.** Pinot handles many small queries at once. That suits "your order history" pages and seller dashboards with thousands of users, not just ten managers.
- **Fraud and operations.** Spikes in failed orders by region or device.

When not to use it: if you have a small database and a few analysts, a read replica is enough. Pinot adds Kafka, Debezium, and a new system to run. That is a real cost.

## Conclusion and further reading

Dashboards should not compete with customers. That part is not in doubt: on our test, the unprotected dashboards cost 42% of checkout throughput.

The harder question is which fix to choose. A replica or a materialized view is the cheaper first step. Pinot is the step you take when the data grows and the questions multiply, because it answered about 11 times more dashboard queries per second in our 5 million-order test.

Clone the [repository](https://github.com/dbms-engineering/using-apache-pinot), run the stack, and point the same tests at your own schema before the next peak.

**Further reading**

- [Apache Pinot documentation](https://docs.pinot.apache.org/)
- [Debezium](https://debezium.io/)
- [Pinot upsert in real-time tables](https://docs.pinot.apache.org/build-with-pinot/ingestion/upsert-dedup/upsert)
- [The demo, load tests, and results](https://github.com/dbms-engineering/using-apache-pinot)
