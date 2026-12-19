SELECT COUNT(DISTINCT p.customer_id) AS paying_customers
FROM payments p
JOIN customers c ON p.customer_id = c.customer_id
WHERE p.payment_status = 'succeeded'
  AND p.gross_amount > 0
  AND c.is_internal = FALSE
  AND p.payment_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30';
