-- Day 11 read-only independent checkpoints. Run in the project database.
-- Fixed snapshot Jan 2023–Aug 2026. All percentage results are in percent units.
BEGIN TRANSACTION READ ONLY;

-- 1. Quality profile: accepted records, missing and negative volumes.
SELECT COUNT(*) AS records,
       COUNT(DISTINCT report_month) AS months,
       COUNT(*) FILTER (WHERE gas_flared_1000_m3 IS NULL) AS missing_flare,
       COUNT(*) FILTER (WHERE gas_vented_1000_m3 IS NULL) AS missing_vent,
       COUNT(*) FILTER (WHERE gas_flared_1000_m3 < 0) AS negative_flare,
       COUNT(*) FILTER (WHERE gas_vented_1000_m3 < 0) AS negative_vent
FROM aei.v_fact_battery_month;

-- 2. Matched-month comparison and blank behavior under representative filters.
WITH scenarios(scope, first_month, last_month, operator_code) AS (
    VALUES ('2026 YTD all', DATE '2026-01-01', DATE '2026-08-01', NULL::text),
           ('2026 YTD 0007', DATE '2026-01-01', DATE '2026-08-01', '0007'),
           ('2026 YTD 0039', DATE '2026-01-01', DATE '2026-08-01', '0039'),
           ('August 2026', DATE '2026-08-01', DATE '2026-08-01', NULL),
           ('2023 first year', DATE '2023-01-01', DATE '2023-12-01', NULL),
           ('Cross year', DATE '2025-08-01', DATE '2026-06-01', NULL)
), months AS (
    SELECT s.*, g.month_start::date AS selected_month
    FROM scenarios s
    CROSS JOIN LATERAL generate_series(s.first_month, s.last_month, INTERVAL '1 month') g(month_start)
), periods AS (
    SELECT *, 'current' AS period, selected_month AS target_month FROM months
    UNION ALL
    SELECT *, 'prior', (selected_month - INTERVAL '1 year')::date FROM months
), totals AS (
    SELECT p.scope, p.period, p.first_month, p.last_month,
           COUNT(DISTINCT p.target_month) AS expected_months,
           COUNT(DISTINCT f.report_month) AS observed_months,
           COUNT(f.battery_code) AS records,
           SUM(f.gas_flared_1000_m3) AS flare,
           SUM(f.gas_vented_1000_m3) AS vent,
           COUNT(f.gas_flared_1000_m3) = COUNT(f.battery_code)
               AND MIN(f.gas_flared_1000_m3) >= 0 AS flare_complete,
           COUNT(f.gas_vented_1000_m3) = COUNT(f.battery_code)
               AND MIN(f.gas_vented_1000_m3) >= 0 AS vent_complete
    FROM periods p
    LEFT JOIN aei.v_fact_battery_month f
      ON f.report_month = p.target_month
     AND (p.operator_code IS NULL OR f.oper_code = p.operator_code)
    GROUP BY p.scope, p.period, p.first_month, p.last_month
), matched AS (
    SELECT c.*, p.observed_months AS prior_observed_months,
           CASE WHEN EXTRACT(YEAR FROM c.first_month) = EXTRACT(YEAR FROM c.last_month)
                     AND c.observed_months = c.expected_months
                     AND p.observed_months = c.expected_months
                     AND p.flare_complete THEN p.flare END AS prior_flare,
           CASE WHEN EXTRACT(YEAR FROM c.first_month) = EXTRACT(YEAR FROM c.last_month)
                     AND c.observed_months = c.expected_months
                     AND p.observed_months = c.expected_months
                     AND p.vent_complete THEN p.vent END AS prior_vent
    FROM totals c JOIN totals p USING (scope)
    WHERE c.period = 'current' AND p.period = 'prior'
)
SELECT scope, expected_months, observed_months, prior_observed_months, records,
       flare, vent,
       CASE WHEN flare_complete AND vent_complete THEN flare + vent END AS combined,
       CASE WHEN flare_complete AND vent_complete
            THEN ROUND(100 * vent / NULLIF(flare + vent, 0), 2) END AS vent_share_pct,
       prior_flare, prior_vent,
       CASE WHEN flare_complete AND prior_flare > 0
            THEN ROUND(100 * (flare - prior_flare) / prior_flare, 2) END AS flare_yoy_pct,
       CASE WHEN vent_complete AND prior_vent > 0
            THEN ROUND(100 * (vent - prior_vent) / prior_vent, 2) END AS vent_yoy_pct
FROM matched ORDER BY scope;

-- 3. Monthly trend values in the default page scope.
SELECT report_month, SUM(gas_flared_1000_m3) AS flare,
       SUM(gas_vented_1000_m3) AS vent
FROM aei.v_fact_battery_month
WHERE report_month BETWEEN DATE '2026-01-01' AND DATE '2026-08-01'
GROUP BY report_month ORDER BY report_month;

-- 4. All field centres and Top 10 operator/battery codes (include cutoff ties).
-- Only complete nonnegative combined totals qualify for combined-volume ranking.
WITH scoped AS (
    SELECT * FROM aei.v_fact_battery_month
    WHERE report_month BETWEEN DATE '2026-01-01' AND DATE '2026-08-01'
), grouped AS (
    SELECT CASE WHEN GROUPING(oper_code) = 0 THEN 'operator'
                WHEN GROUPING(battery_code) = 0 THEN 'battery'
                ELSE 'field centre' END AS kind,
           CASE WHEN GROUPING(oper_code) = 0 THEN oper_code
                WHEN GROUPING(battery_code) = 0 THEN battery_code
                ELSE field_centre END AS entity_code,
           SUM(gas_flared_1000_m3) AS flare,
           SUM(gas_vented_1000_m3) AS vent,
           CASE WHEN COUNT(gas_flared_1000_m3) = COUNT(*)
                     AND COUNT(gas_vented_1000_m3) = COUNT(*)
                     AND MIN(gas_flared_1000_m3) >= 0
                     AND MIN(gas_vented_1000_m3) >= 0
                THEN SUM(gas_flared_1000_m3) + SUM(gas_vented_1000_m3) END AS combined,
           COUNT(DISTINCT report_month) AS reported_months
    FROM scoped
    GROUP BY GROUPING SETS ((oper_code), (battery_code), (field_centre))
), ranked AS (
    SELECT *, RANK() OVER (PARTITION BY kind ORDER BY combined DESC NULLS LAST) AS volume_rank
    FROM grouped
)
SELECT kind, entity_code, flare, vent, combined, reported_months,
       CASE WHEN combined IS NOT NULL THEN ROUND(100 * vent / NULLIF(combined, 0), 2) END AS vent_share_pct,
       volume_rank
FROM ranked
WHERE kind = 'field centre' OR (combined > 0 AND volume_rank <= 10)
ORDER BY kind, volume_rank, entity_code;

ROLLBACK;
