SELECT COUNT(DISTINCT ca.customer_id) AS mau
FROM customer_activity ca
JOIN customers c ON ca.customer_id = c.customer_id
WHERE c.is_internal = FALSE
  AND ca.event_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30'
  AND ca.event_type IN ('dashboard_view', 'query_run', 'report_export', 'api_call');
