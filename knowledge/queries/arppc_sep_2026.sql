SELECT ROUND(SUM(mrr_usd) / COUNT(DISTINCT customer_id), 2) AS arppc_usd
FROM customer_snapshot
WHERE snapshot_date = DATE '2026-09-30'
  AND subscription_status = 'active'
  AND is_paid_plan = TRUE
  AND is_internal = FALSE;
