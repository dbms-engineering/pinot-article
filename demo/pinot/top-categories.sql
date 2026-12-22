SELECT country, category, SUM(amount_cents) AS revenue_cents
FROM orders
WHERE status = 'PAID' AND created_at > ago('PT24H')
GROUP BY country, category
ORDER BY revenue_cents DESC
LIMIT 25
