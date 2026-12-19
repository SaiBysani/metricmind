SELECT ROUND(SUM(net_collected_amount), 2) AS net_revenue FROM payments WHERE payment_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30';
