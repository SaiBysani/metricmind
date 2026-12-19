SELECT ROUND(
    100.0 * SUM(
        CASE
            WHEN converted_to_paid = TRUE
             AND conversion_date IS NOT NULL
             AND conversion_date <= trial_start_date + INTERVAL 30 DAY
            THEN 1 ELSE 0
        END
    ) / COUNT(*),
    2
) AS trial_conversion_rate_pct
FROM trial_users
WHERE is_internal = FALSE
  AND trial_start_date BETWEEN DATE '2026-07-01' AND DATE '2026-09-30'
  AND trial_end_date <= DATE '2026-12-15';
