CREATE TABLE orders (
	order_id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
	country          text        NOT NULL,
	category         text        NOT NULL,
	payment_provider text        NOT NULL,
	status           text        NOT NULL,
	amount_cents     bigint      NOT NULL,
	created_at       timestamptz NOT NULL DEFAULT now(),
	updated_at       timestamptz NOT NULL DEFAULT now()
);

\set rows `echo "${ORDER_ROWS:-1000000}"`

-- One million orders by default (ORDER_ROWS), spread over the last 24 hours. All values are synthetic.
INSERT INTO orders (country, category, payment_provider, status, amount_cents, created_at, updated_at)
SELECT
	(ARRAY['ZA','NG','KE','GH','EG'])[1 + floor(random() * 5)::int],
	(ARRAY['electronics','fashion','grocery','home','beauty'])[1 + floor(random() * 5)::int],
	(ARRAY['card','mobile_money','bank_transfer','bnpl'])[1 + floor(random() * 4)::int],
	CASE WHEN random() < 0.85 THEN 'PAID' ELSE 'FAILED' END,
	(500 + random() * 200000)::bigint,
	t, t
FROM (
	SELECT now() - random() * interval '24 hours' AS t
	FROM generate_series(1, :rows)
) AS s;

CREATE INDEX orders_created_at_idx ON orders (created_at);
ANALYZE orders;
