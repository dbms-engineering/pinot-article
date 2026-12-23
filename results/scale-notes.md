# Scale run notes: 10 million and 25 million orders

Measured on 23 December 2026, one machine, runs in sequence. The demo code (`demo/`) and `demo/compose.yaml` are unchanged. All differences are in override files kept in `results/tools/`.

## Environment

- Mac mini, Apple silicon, 10 cores, 16 GB RAM. Docker Desktop 29.5.3, Compose v5.1.4, Docker VM with 10 CPUs and 7.75 GiB memory (not raised: that needs a Docker restart, and another user's container runs there).
- Docker Desktop's data folder is on an external APFS volume (`/Volumes/homelander`), not the internal disk.
- During the runs the host showed memory pressure: about 1.3 GB of 2 GB swap in use and about 5 GB in the compressor. The Docker VM process held 8 GB resident and 10 GB compressed. I did not close the user's applications.
- Same image versions as the earlier runs (PostgreSQL 18, Kafka 4.1.1, Debezium 3.3, Pinot 1.6.1). The images were not on the machine and were pulled for the first run. I removed them afterwards. Pull time is inside the `stack_up_s` of the first 10M attempt only.

## Commands

Each scale started from `docker compose down -v`. `COMPOSE_FILE` points at `demo/compose.yaml` plus an override file (below).

```sh
# setup: same steps as demo/setup.sh, plus timestamps and one retry (see "Healthcheck" below)
ORDER_ROWS=10000000 results/tools/setup-timed.sh
ORDER_ROWS=25000000 results/tools/setup-timed.sh
# everything after the load, in order (results/tools/after-load.sh ROWS LABEL):
#   full-table correctness query on PostgreSQL and Pinot
#   docker compose --profile compare up -d --wait replica
#   UPDATE orders SET updated_at = updated_at WHERE order_id = 1      (see "Debezium" below)
#   ORDER_ROWS=N python3 bench/evaluate.py queries
#   ORDER_ROWS=N python3 ../results/tools/aligned_queries.py          (supplement, see "Time windows")
#   ORDER_ROWS=N python3 bench/evaluate.py load 0 / 1 / 2
```

The scripts contain absolute paths of this machine. `results/tools/sampler.sh` wrote `docker stats` every 5 seconds during setup and the Pinot load (`*/docker-stats-load.csv`). I stopped it before the benchmarks so it could not disturb them.

Overrides (`results/tools/compose-override.yaml`, plus the Pinot block in `compose-override-25m.yaml` for 25M only):

| Change | Why |
| --- | --- |
| Connect host port 8083 became 18083 | Another container on this machine owns 8083. `setup-timed.sh` posts to 18083. |
| `shm_size: 256m` on `postgres` and `replica` | Failure at 10M, see below. Docker's default is 64 MB. |
| 25M only: Pinot `-Xmx4g` (was `-Xmx2g`) and `mem_limit: 5000m` (was `3500m`) | Failure at 25M, see below. |

CPU limits and the memory limits of PostgreSQL, replica, Kafka and Connect are as in `compose.yaml`.

## Wall-clock times

| Step | 10M | 25M |
| --- | --- | --- |
| `docker compose up -d --wait` until PostgreSQL healthy (includes generating the rows) | 253.6 s | 620.1 s |
| Connector registered to `COUNT(*)` equal to rows in Pinot | 344.1 s (about 29,000 rows/s) | not completed, see below |
| Whole `setup-timed.sh` | 621.4 s | not completed |
| Pinot re-ingest of the 25M messages already in Kafka (table created to count complete, after the heap change) | | 529.1 s (about 47,000 rows/s), plus 82 s to recreate Pinot |
| Replica start (`pg_basebackup`) | 112 s | 189 s |
| `evaluate.py queries` | 3 min 11 s | 13 min 50 s |
| Aligned supplement | 2 min 36 s | 16 min 44 s |
| `evaluate.py load`, 3 rounds | 2:36, 2:50, about 2:34 | 6:27, 7:39, 8:40 |

1M control for comparison: Pinot load 31.3 s.

Peak memory per container, from `docker stats` during setup and the Pinot load (MB, includes page cache; limits in brackets):

| | 10M | 25M, first attempt (to the OOM) | 25M, Pinot re-ingest |
| --- | ---: | ---: | ---: |
| Pinot | 3,365 (3,500m) | 3,417 (3,500m) | 4,996 (5,000m, at the limit) |
| Connect | 1,324 (1,500m) | 1,421 (1,500m) | 931 |
| Kafka | 801 (1,024m) | 890 (1,024m) | 691 |
| PostgreSQL | 609 | 605 | 114 |

## What failed or looked odd

1. **PostgreSQL healthcheck gives up before the data is generated (10M and 25M).** `compose.yaml` allows 90 retries at 2 s, about 3 minutes. PostgreSQL needed 3.7 min (10M) and about 10 min (25M) to run `init.sql`. `docker compose up -d --wait` printed "container peak-sales-postgres-1 is unhealthy" and exited 1 after 187.8 s and 186.1 s. The container kept working. I waited for it to become healthy and ran `up -d --wait` again once (this is in `setup-timed.sh`). 1M is not affected. Logs: `scale-logs/*-setup*.log`.
2. **Debezium does not confirm WAL until it has seen a change, which fails `run.reset()` at 10M.** Right after the load, `bench/run.py reset()` waited 60 s for the replication slot lag to fall under 16 MB and stopped with "replication slot did not catch up". The connector log says "Received offset commit request ... but ignoring it. LSN flushing is not allowed yet". The `VACUUM` in `reset()` writes more than 16 MB of WAL at this size. Retry: one no-op update (`UPDATE orders SET updated_at = updated_at WHERE order_id = 1`) after the correctness check. The slot lag then fell to 0 and the benchmark ran. The data in both systems is unchanged. 1M did not need it.
3. **PostgreSQL parallel query ran out of shared memory (10M, first attempt).** `ERROR: could not resize shared memory segment "/PostgreSQL.1897945650" to 6311936 bytes: No space left on device`, with 8 clients running the dashboard queries. Docker gives each container a 64 MB `/dev/shm`. I discarded that attempt (`scale-logs/10m-attempt1-*`), added `shm_size: 256m`, and started again from `down -v`. All reported numbers come from the second 10M attempt. The 1M and 5M runs did not hit this.
4. **Pinot ran out of heap at 12.7 million orders (25M, first attempt).** `java.lang.OutOfMemoryError: Java heap space`, logged by Pinot at 11:46:45 UTC (14 min after the table was created, `scale-logs/25m-attempt1-pinot-oom.log`). The Pinot count stayed at exactly 12,700,000 for at least 4 minutes, until I stopped waiting (`25m-attempt1-pinot-count-progress.log`). Debezium had already put all 25M rows in Kafka, and PostgreSQL was healthy. The cause is the upsert key map: about 126 bytes of heap per order with `-Xmx2g`.
   - Smallest change I tried: `-Xmx4g` and `mem_limit: 5000m` for Pinot only. I recreated the Pinot container, created the table again, and Pinot read the existing topic from the start. It reached 25,000,000 with no OOM. The "load time" for 25M above is therefore a Pinot-only ingest of a ready Kafka topic, not the whole pipeline.
   - 4 GB of heap is only just enough. At the end of the run `jstat` showed the old generation at 99.8%, 12 full GCs and 38 s spent in them (`scale-logs/25m-pinot-jstat-gcutil-end.txt`). The Pinot container sat at its 5 GB limit. With the other containers, the Docker VM (7.75 GiB) has no room for more.
5. **Pinot queries time out at 25M (error 427, "1 servers not responded").**
   - The first query after the load timed out (`Timing out on: Project`). The same query then succeeded in 2.6 s (`scale-logs/25m-correctness-first-attempt-pinot-timeout.log`).
   - `evaluate.py queries` at 25M: the 8 capacity clients died on the first error 427 (the script does not catch it), so `capacity_qps.pinot` = 0.1 in `queries.json` and 0.0 in `queries-aligned.json` is a failure count, not a capacity. A retry of `evaluate.capacity("pinot")` gave 0.45 q/s with the same errors, and one query alone took 10 s.
   - `results/tools/pinot_capacity_tolerant.py` runs the same loop but counts errors instead of dying. Result (`25m/capacity-pinot-tolerant.json`): 61 queries in 20 s, 3.05 q/s, median 2,657 ms, p99 6,108 ms, 0 errors. This run came after the segments had been read by the earlier retries.
   - In the load test, the Pinot dashboard thread died on its warm-up query (error 427) in all three rounds. The "pinot" rows of the 25M load test therefore ran checkout with **no dashboard**: `dashboard_queries` is 0. Do not read them as "Pinot dashboard at 25M". The checkout throughput of those rows (562 tx/s median, 429 to 570) is also lower than the no-dashboard baseline (1,050), so something else was slowing checkout at that time. I did not find out what.
6. **Replication slot did not catch up in 25M round 2 (first try).** Same message as item 2, after round 1. Slot lag was about 0 when I looked a few minutes later. I ran round 2 again once; the second try completed (`scale-logs/25m-round2-attempt1-slot-catchup-failure.log`).
7. **Time windows go stale (10M and 25M), which empties `payment-success` on PostgreSQL.** The dashboard queries use `now() - interval '15 minutes'` (60 minutes for sales per minute), and `init.sql` stamps the rows relative to the start of its INSERT. At 1M and 5M the benchmark started minutes after the data was created. At 10M the headline query run started 14 minutes after the newest row (the aligned run 17 minutes), at 25M 45 minutes after (aligned run 59). The 15-minute window then holds no rows, or almost none: `payment-success` shows **0.0 ms on primary and replica** in `queries.json` and Pinot answers in 2 to 3 ms because it prunes by time. These headline numbers are exactly what the unchanged harness measured, and they flatter PostgreSQL (it scans nothing) and shrink its `q/s` workload. I did not change the harness. Instead `results/tools/aligned_queries.py` repeats the queries with `now()` replaced by the newest `created_at` (a fixed anchor), so each window holds the same share of the data as on a fresh load. Both systems return the same row counts for each window (`window_row_counts` in `queries-aligned.json`). Use `queries-aligned.json` for the PostgreSQL and Pinot query-time comparison. The dashboard in the load tests uses the unchanged queries, so the 15- and 60-minute panels there are also lighter than designed; the 24-hour top-categories panel dominates the cost.
8. **This machine's checkout throughput is about 1,200 tx/s, whatever the size.** The article reports 5,402 tx/s without a dashboard at 1M. I ran 1M again here with the same code, settings and rounds (`results/1m-control/`; `results/1m` is untouched): 1,180 tx/s without a dashboard, and 1,218 tx/s with the dashboard on the primary, so no interference at 1M here. The disk (external) is the likely limit, but I did not test that. Compare the 10M and 25M checkout columns with `1m-control`, not with the article. The article's `1m` and `5m` query numbers are also not from this machine: queries here are about 2 to 2.5 times faster at 1M (primary top categories 47.8 ms against 121.5 ms).
9. **Replica, 10M round 0 and 25M.** In 10M round 0 the replica scenario gave 75 tx/s with the dashboard at 18.6 s median, then 1,053 and 1,072 tx/s in rounds 1 and 2. I do not know why. At 25M the replica scenario gave 57, 8 and 48 tx/s. Checkout p99 was 15.8 s in the 8 tx/s round.
10. **Dashboard latency under overload is not comparable across scales.** `dashboard_queries` counts finished queries only: at 10M and 25M the primary dashboard finished 15 to 26 of the 160 queries it was meant to send in 20 s, so its median describes only the queries that finished.
11. **Pinot keeps deleted rows.** The load tests insert orders that `run.py` deletes from PostgreSQL afterwards. Those deletes do not reach Pinot. Right after the load Pinot held 25,000,000 rows; after the load rounds 25,110,394 while PostgreSQL held 25,000,000. Same effect as the 1M "after load" file in the article. The 25M query retries ran after this (0.4% extra rows).
12. **Docker Desktop was staging a self-update** (`com.docker.install/.../Docker.app`) during the 25M run. It did not restart Docker.
13. **Not run: 50M.** Pinot does not hold 25M orders in 2 GB of heap and barely holds them in 4 GB. At about 126 bytes per order a 50M run would need roughly 6.5 GB of Pinot heap or more (my estimate, not measured), which does not fit in this Docker VM, so I did not attempt it. Disk was not the limit: the Docker VM had 120 GB free; PostgreSQL held 3.9 GB at 25M.

## Docker state at the end

`docker compose --profile compare down -v` run after each scale. The pulled images and the three anonymous volumes that `down -v` left behind (created during my runs, referenced by no container) were removed. Docker holds again 18 images, 101 volumes and the same two containers as at the start.
