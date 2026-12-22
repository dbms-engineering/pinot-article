SELECT payment_provider,
	avg(CASE WHEN status = 'PAID' THEN 1.0 ELSE 0 END) AS success_rate
FROM orders
WHERE status IN ('PAID', 'FAILED') AND created_at > now() - interval '15 minutes'
GROUP BY 1;
