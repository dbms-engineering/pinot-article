SELECT country, category, sum(amount_cents) AS revenue_cents
FROM orders
WHERE status = 'PAID' AND created_at > now() - interval '24 hours'
GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 25;
