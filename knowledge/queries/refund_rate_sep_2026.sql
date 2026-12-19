WITH gross AS (
    SELECT SUM(p.gross_amount) AS gross_total
    FROM payments p
    JOIN customers c ON p.customer_id = c.customer_id
    WHERE p.payment_status = 'succeeded'
      AND c.is_internal = FALSE
      AND p.payment_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30'
),
completed_refunds AS (
    SELECT SUM(r.refund_amount) AS refund_total
    FROM refunds r
    JOIN customers c ON r.customer_id = c.customer_id
    WHERE r.refund_status = 'completed'
      AND c.is_internal = FALSE
      AND r.refund_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30'
)
SELECT ROUND(100.0 * completed_refunds.refund_total / gross.gross_total, 2) AS refund_rate_pct
FROM gross, completed_refunds;
