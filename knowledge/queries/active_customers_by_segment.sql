SELECT c.segment, COUNT(DISTINCT cs.customer_id) AS active_customers
FROM customer_snapshot cs
JOIN customers c ON cs.customer_id = c.customer_id
WHERE cs.snapshot_date = DATE '2026-09-30'
  AND cs.subscription_status = 'active'
  AND cs.is_paid_plan = TRUE
  AND cs.is_internal = FALSE
GROUP BY c.segment
ORDER BY active_customers DESC;
