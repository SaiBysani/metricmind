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
SELECT COUNT(*) AS churned_customers
FROM prior_month
WHERE customer_id NOT IN (SELECT customer_id FROM current_month);
