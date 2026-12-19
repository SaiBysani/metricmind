SELECT ROUND(SUM(net_recognized_amount), 2) AS net_revenue_usd
FROM finance_revenue
WHERE revenue_month = DATE '2026-09-01'
  AND recognition_status = 'recognized'
  AND is_internal = FALSE;
