# Scale results: 1M control, 10M and 25M orders

Numbers exactly as measured on one Mac mini (see `scale-notes.md` for method, failures and caveats; read it before using any 25M number). Medians of 3 rounds for the load test, median of 20 runs for query times. Query times are server-side milliseconds.

## 1 million (control run on this machine, same code and settings as the article)

### Queries: Unmodified harness

| Panel | Primary (ms) | Replica (ms) | Pinot (ms) |
| --- | ---: | ---: | ---: |
| sales-per-minute | 16.4 | 16.9 | 8.0 |
| payment-success | 5.4 | 5.3 | 4.0 |
| top-categories | 47.8 | 49.0 | 6.0 |
| **Capacity (queries/s)** | 23.30 | 61.10 | 260.35 |

Storage: PostgreSQL 135,372,800 bytes (table 90,398,720 + indexes 44,974,080); Pinot 35,389,493 bytes.

### Checkout load test (3 rounds, medians)

| Design | Orders/s | Checkout p99 (ms) | Dashboard p50 (ms) | Dashboard p99 (ms) | Dashboard queries finished per round |
| --- | ---: | ---: | ---: | ---: | --- |
| none | 1,180 | 10.1 | none | none | [0, 0, 0] |
| primary | 1,218 | 12.3 | 18 | 111 | [157, 173, 163] |
| matview | 1,190 | 11.0 | 0 | 1 | [146, 156, 164] |
| replica | 1,244 | 10.0 | 16 | 51 | [150, 136, 159] |
| pinot | 1,089 | 14.3 | 16 | 66 | [160, 160, 160] |

## 10 million

### Queries: Unmodified harness

| Panel | Primary (ms) | Replica (ms) | Pinot (ms) |
| --- | ---: | ---: | ---: |
| sales-per-minute | 554.2 | 385.8 | 12.0 |
| payment-success | 0.0 | 0.0 | 2.0 |
| top-categories | 923.6 | 605.2 | 86.0 |
| **Capacity (queries/s)** | 0.97 | 1.62 | 41.55 |

### Queries: Time windows anchored to the data (see notes, item 7)

| Panel | Primary (ms) | Replica (ms) | Pinot (ms) |
| --- | ---: | ---: | ---: |
| sales-per-minute | 500.9 | 292.2 | 10.0 |
| payment-success | 282.1 | 157.3 | 6.0 |
| top-categories | 1,020 | 623.9 | 57.0 |
| **Capacity (queries/s)** | 0.68 | 2.54 | 40.65 |

Storage: PostgreSQL 1,353,048,064 bytes (table 903,774,208 + indexes 449,273,856); Pinot 494,492,913 bytes.

### Checkout load test (3 rounds, medians)

| Design | Orders/s | Checkout p99 (ms) | Dashboard p50 (ms) | Dashboard p99 (ms) | Dashboard queries finished per round |
| --- | ---: | ---: | ---: | ---: | --- |
| none | 1,208 | 11.4 | none | none | [0, 0, 0] |
| primary | 114 | 223.2 | 10,897 | 20,812 | [20, 15, 19] |
| matview | 1,001 | 68.7 | 0 | 54 | [160, 158, 159] |
| replica | 1,053 | 38.1 | 3,106 | 8,319 | [11, 54, 63] |
| pinot | 1,121 | 21.7 | 98 | 703 | [160, 160, 160] |

## 25 million

### Queries: Unmodified harness

| Panel | Primary (ms) | Replica (ms) | Pinot (ms) |
| --- | ---: | ---: | ---: |
| sales-per-minute | 1,519 | 1,990 | 22.0 |
| payment-success | 0.0 | 0.0 | 3.0 |
| top-categories | 2,433 | 1,492 | 123.0 |
| **Capacity (queries/s)** | 0.14 | 0.20 | 0.10 |

### Queries: Time windows anchored to the data (see notes, item 7)

| Panel | Primary (ms) | Replica (ms) | Pinot (ms) |
| --- | ---: | ---: | ---: |
| sales-per-minute | 1,470 | 1,031 | 28.0 |
| payment-success | 1,683 | 1,697 | 10.0 |
| top-categories | 2,462 | 1,529 | 164.0 |
| **Capacity (queries/s)** | 0.09 | 0.10 | 0.00 |

Storage: PostgreSQL 3,382,386,688 bytes (table 2,259,288,064 + indexes 1,123,098,624); Pinot 1,246,391,333 bytes.

### Checkout load test (3 rounds, medians)

| Design | Orders/s | Checkout p99 (ms) | Dashboard p50 (ms) | Dashboard p99 (ms) | Dashboard queries finished per round |
| --- | ---: | ---: | ---: | ---: | --- |
| none | 1,050 | 19.5 | none | none | [0, 0, 0] |
| primary | 58 | 924.8 | 1,528 | 62,213 | [26, 22, 20] |
| matview | 146 | 446.2 | 0 | 1 | [160, 161, 161] |
| replica | 48 | 905.1 | 5,325 | 81,985 | [15, 18, 23] |
| pinot | 562 | 242.5 | none | none | [0, 0, 0] |

**25M caveats.** Pinot capacity in the two query tables (0.10 and 0.00 q/s) counts a failure: the 8 clients died on the first error 427. A run that counts errors and carries on (`25m/capacity-pinot-tolerant.json`) gave 3.05 q/s, median 2,657 ms, p99 6,108 ms, 0 errors. In the load test the Pinot dashboard thread died on its warm-up query in all 3 rounds, so the `pinot` row had no dashboard running. Pinot ran with `-Xmx4g` and a 5,000m limit at 25M (2g and 3,500m in `compose.yaml`).

## Initial load into Pinot and correctness

| Scale | Load into Pinot | Peak Pinot memory during load | Counts and totals per status, PostgreSQL vs Pinot |
| --- | --- | --- | --- |
| 1M control | 31.3 s | | identical (`1m-control/correctness.log`) |
| 10M | 344.1 s (connector registered to full count) | 3,365 MB of 3,500m | identical (`10m/correctness.log`) |
| 25M | first attempt: Pinot out of heap at 12,700,000 rows. After raising Pinot to `-Xmx4g`/5000m: 529.1 s to re-read the 25M messages from Kafka (Pinot only) | 4,996 MB of 5,000m | identical (`25m/correctness.log`) |
