SELECT date_trunc('minute', created_at) AS minute, count(*), sum(amount_cents)
FROM orders
WHERE status = 'PAID' AND created_at > now() - interval '60 minutes'
GROUP BY 1 ORDER BY 1;
