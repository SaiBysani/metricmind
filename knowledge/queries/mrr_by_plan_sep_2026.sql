SELECT cp.plan_name, ROUND(SUM(cs.mrr_usd), 2) AS mrr_usd, COUNT(DISTINCT cs.customer_id) AS customers
FROM customer_snapshot cs
JOIN customer_plans cp ON cs.plan_id = cp.plan_id
WHERE cs.snapshot_date = DATE '2026-09-30'
  AND cs.subscription_status = 'active'
  AND cs.is_paid_plan = TRUE
  AND cs.is_internal = FALSE
GROUP BY cp.plan_name
ORDER BY mrr_usd DESC;
