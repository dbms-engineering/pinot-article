SELECT DATETRUNC('MINUTE', created_at) AS order_minute, COUNT(*), SUM(amount_cents)
FROM orders
WHERE status = 'PAID' AND created_at > ago('PT60M')
GROUP BY DATETRUNC('MINUTE', created_at)
ORDER BY order_minute
LIMIT 100
