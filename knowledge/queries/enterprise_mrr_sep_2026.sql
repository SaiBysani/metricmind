SELECT ROUND(SUM(cs.mrr_usd), 2) AS enterprise_mrr_usd
FROM customer_snapshot cs
JOIN customers c ON cs.customer_id = c.customer_id
WHERE cs.snapshot_date = DATE '2026-09-30'
  AND cs.subscription_status = 'active'
  AND cs.is_paid_plan = TRUE
  AND cs.is_internal = FALSE
  AND c.segment = 'Enterprise';
