#!/bin/sh
# usage: after-load.sh ROWS LABEL   (e.g. 10000000 10m)
set -u
ROWS=$1; L=$2
S=/path/to/scratch
cd /Users/x/pinot-scale/demo
export COMPOSE_FILE=/Users/x/pinot-scale/demo/compose.yaml:$S/override.yaml ORDER_ROWS=$ROWS
R=../results/$L
ts() { date '+%Y-%m-%d %H:%M:%S'; }
echo "== $(ts) correctness"
{ echo "# full-table comparison after the initial load, status|count|sum(amount_cents), $ROWS rows"; echo "## PostgreSQL"
docker compose exec -T postgres env PGPASSWORD=postgres psql -U postgres -d shop -Atc "SELECT status, count(*), sum(amount_cents) FROM orders GROUP BY status ORDER BY status"
echo "## Pinot"
curl -s -XPOST -H 'Content-Type: application/json' http://localhost:8000/query/sql -d '{"sql":"SELECT status, COUNT(*), SUM(amount_cents) FROM orders GROUP BY status ORDER BY status"}' | python3 -c "import json,sys;[print('|'.join(str(int(x)) if not isinstance(x,str) else x for x in r)) for r in json.load(sys.stdin)['resultTable']['rows']]"; } > $R/correctness.log
cat $R/correctness.log
# stop the memory sampler: it would compete with the benchmark
[ -f $S/sampler.pid ] && kill $(cat $S/sampler.pid) 2>/dev/null
cp $S/setup-$L.log $R/setup-timing.log
echo "== $(ts) start replica"
( time docker compose --profile compare up -d --wait replica ) 2>&1 | tail -4
echo "== $(ts) debezium LSN nudge (no-op update of one row; see scale-notes.md)"
docker compose exec -T bench psql -Atc "UPDATE orders SET updated_at = updated_at WHERE order_id = 1"
sleep 15
docker compose exec -T bench psql -Atc "select 'slot lag MB', pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn)/1048576 from pg_replication_slots"
echo "== $(ts) evaluate.py queries"
( time python3 bench/evaluate.py queries ) > $R/run-queries.log 2>&1; tail -20 $R/run-queries.log
echo "== $(ts) aligned queries"
( time python3 ../results/tools/aligned_queries.py ) > $R/run-queries-aligned.log 2>&1; tail -20 $R/run-queries-aligned.log
for i in 0 1 2; do
  echo "== $(ts) load round $i"
  ( time python3 bench/evaluate.py load $i ) > $R/run-load-round$i.log 2>&1; cat $R/run-load-round$i.log
done
echo "== $(ts) ALL DONE"
