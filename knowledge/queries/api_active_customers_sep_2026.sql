SELECT COUNT(DISTINCT ca.customer_id) AS api_active_customers
FROM customer_activity ca
JOIN customers c ON ca.customer_id = c.customer_id
WHERE c.is_internal = FALSE
  AND ca.event_type = 'api_call'
  AND ca.event_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30';
