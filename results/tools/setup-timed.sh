#!/bin/sh
# Same steps as demo/setup.sh, with Connect on host port 18083 and timestamps per phase.
set -eu
cd /Users/x/pinot-scale/demo
export ORDER_ROWS="${ORDER_ROWS:?}"
export COMPOSE_FILE=/Users/x/pinot-scale/demo/compose.yaml:/path/to/scratch/override.yaml
now() { python3 -c 'import time;print(time.time())'; }
T0=$(now); echo "start $T0"
post() { curl -sSf -m 60 -XPOST -H 'Content-Type: application/json' "$1" -d "@$2" >/dev/null; }
if ! docker compose up -d --wait; then
  echo "UP_WAIT_FAILED at $(now); waiting for postgres to become healthy, then retrying once"
  until [ "$(docker inspect -f '{{.State.Health.Status}}' peak-sales-postgres-1)" = healthy ]; do sleep 5; done
  echo "postgres_healthy_at $(now)"
  docker compose up -d --wait
fi
T1=$(now); echo "stack_up_s $(python3 -c "print(round($T1-$T0,1))")  (includes PostgreSQL generating $ORDER_ROWS rows)"
post http://localhost:18083/connectors debezium/orders-connector.json
T2=$(now); echo "connector_registered $T2"
until docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list | grep -qx shop.public.orders; do sleep 2; done
post http://localhost:9000/schemas pinot/orders-schema.json
until post http://localhost:9000/tables pinot/orders-table.json 2>/dev/null; do sleep 3; done
T3=$(now); echo "pinot_table_created $T3"
printf 'Loading orders into Pinot'
until curl -s -m 10 -XPOST -H 'Content-Type: application/json' http://localhost:8000/query/sql -d '{"sql":"SELECT COUNT(*) FROM orders"}' | grep -q "\[\[$ORDER_ROWS\]\]"; do printf .; sleep 3; done
echo ' done'
T4=$(now)
python3 - <<PY
t0,t1,t2,t3,t4=$T0,$T1,$T2,$T3,$T4
print(f"stack_up_s={t1-t0:.1f} connector_to_table_s={t3-t1:.1f} table_created_to_count_complete_s={t4-t3:.1f}")
print(f"LOAD_INTO_PINOT_s (connector registered -> COUNT(*) == rows) = {t4-t2:.1f}")
print(f"TOTAL_setup_s = {t4-t0:.1f}")
PY
