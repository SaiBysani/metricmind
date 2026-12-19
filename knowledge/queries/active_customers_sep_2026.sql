SELECT COUNT(DISTINCT customer_id) AS active_customers
FROM customer_snapshot
WHERE snapshot_date = DATE '2026-09-30'
  AND subscription_status = 'active'
  AND is_paid_plan = TRUE
  AND is_internal = FALSE;
