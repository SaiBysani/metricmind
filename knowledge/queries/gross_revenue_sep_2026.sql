SELECT ROUND(SUM(p.gross_amount), 2) AS gross_revenue_usd
FROM payments p
JOIN customers c ON p.customer_id = c.customer_id
WHERE p.payment_status = 'succeeded'
  AND c.is_internal = FALSE
  AND p.payment_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30';
