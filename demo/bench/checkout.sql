\set amount random(500, 200000)
\set paid random(1, 100)
INSERT INTO orders (country, category, payment_provider, status, amount_cents)
VALUES ('ZA', 'electronics', 'card', 'PENDING', :amount)
RETURNING order_id \gset
UPDATE orders
SET status = CASE WHEN :paid <= 85 THEN 'PAID' ELSE 'FAILED' END, updated_at = now()
WHERE order_id = :order_id;
