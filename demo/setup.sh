#!/bin/sh
# Start the stack, register the connector, and create the Pinot table.
set -eu
cd "$(dirname "$0")"
export ORDER_ROWS="${ORDER_ROWS:-1000000}"

post() {
	curl -sSf -m 60 -XPOST -H 'Content-Type: application/json' "$1" -d "@$2" >/dev/null
}

docker compose up -d --wait
post http://localhost:8083/connectors debezium/orders-connector.json
# The topic must exist before Pinot can create the table.
until docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh \
	--bootstrap-server kafka:9092 --list | grep -qx shop.public.orders; do sleep 2; done
post http://localhost:9000/schemas pinot/orders-schema.json
# Pinot answers health checks before its server registers, so retry.
until post http://localhost:9000/tables pinot/orders-table.json 2>/dev/null; do sleep 3; done

printf 'Loading orders into Pinot'
until curl -s -m 10 -XPOST -H 'Content-Type: application/json' http://localhost:8000/query/sql \
	-d '{"sql":"SELECT COUNT(*) FROM orders"}' | grep -q "\[\[$ORDER_ROWS\]\]"; do
	printf .
	sleep 3
done
echo ' done'
