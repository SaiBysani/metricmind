SELECT ROUND(SUM(recognized_amount), 2) AS deferred_revenue_usd
FROM finance_revenue
WHERE revenue_month = DATE '2026-09-01'
  AND recognition_status = 'deferred'
  AND is_internal = FALSE;
