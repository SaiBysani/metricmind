WITH prior_month AS (
    SELECT DISTINCT customer_id
    FROM customer_snapshot
    WHERE snapshot_date = DATE '2026-08-31'
      AND subscription_status = 'active'
      AND is_paid_plan = TRUE
      AND is_internal = FALSE
),
current_month AS (
    SELECT DISTINCT customer_id
    FROM customer_snapshot
    WHERE snapshot_date = DATE '2026-09-30'
      AND subscription_status = 'active'
      AND is_paid_plan = TRUE
      AND is_internal = FALSE
)
SELECT ROUND(
    100.0 * SUM(CASE WHEN c.customer_id IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*),
    2
) AS retention_rate_pct
FROM prior_month p
LEFT JOIN current_month c ON p.customer_id = c.customer_id;
