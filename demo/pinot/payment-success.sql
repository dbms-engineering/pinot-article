SELECT payment_provider,
	AVG(CASE WHEN status = 'PAID' THEN 1 ELSE 0 END) AS success_rate
FROM orders
WHERE status IN ('PAID', 'FAILED') AND created_at > ago('PT15M')
GROUP BY payment_provider
