SELECT ROUND(SUM(r.refund_amount), 2) AS completed_refunds_usd
FROM refunds r
JOIN customers c ON r.customer_id = c.customer_id
WHERE r.refund_status = 'completed'
  AND c.is_internal = FALSE
  AND r.refund_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30';
