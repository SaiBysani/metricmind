SELECT ROUND(SUM(mrr_delta_usd), 2) AS expansion_mrr_usd
FROM plan_changes
WHERE change_type = 'upgrade'
  AND mrr_delta_usd > 0
  AND is_internal = FALSE
  AND change_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30';
