-- Day 10: read-only matched-period production checkpoints.
-- Expected snapshot: January 2023 through August 2026.
-- The underlying checks were performed individually during Day 10.
-- This consolidated script has not been executed as a batch.
BEGIN TRANSACTION READ ONLY;

-- Overall and operator 0007 Jan-Aug matched-period comparisons.
WITH scoped AS (
    SELECT 'All' AS scope, report_month, oil_prod_m3, gas_prod_1000_m3
    FROM aei.v_fact_battery_month
    WHERE EXTRACT(YEAR FROM report_month) IN (2025, 2026)
      AND EXTRACT(MONTH FROM report_month) BETWEEN 1 AND 8
    UNION ALL
    SELECT '0007', report_month, oil_prod_m3, gas_prod_1000_m3
    FROM aei.v_fact_battery_month
    WHERE oper_code = '0007'
      AND EXTRACT(YEAR FROM report_month) IN (2025, 2026)
      AND EXTRACT(MONTH FROM report_month) BETWEEN 1 AND 8
), totals AS (
    SELECT
        scope,
        COUNT(DISTINCT report_month) FILTER (WHERE EXTRACT(YEAR FROM report_month) = 2025) AS months_2025,
        COUNT(DISTINCT report_month) FILTER (WHERE EXTRACT(YEAR FROM report_month) = 2026) AS months_2026,
        SUM(oil_prod_m3) FILTER (WHERE EXTRACT(YEAR FROM report_month) = 2025) AS oil_2025,
        SUM(oil_prod_m3) FILTER (WHERE EXTRACT(YEAR FROM report_month) = 2026) AS oil_2026,
        SUM(gas_prod_1000_m3) FILTER (WHERE EXTRACT(YEAR FROM report_month) = 2025) AS gas_2025,
        SUM(gas_prod_1000_m3) FILTER (WHERE EXTRACT(YEAR FROM report_month) = 2026) AS gas_2026
    FROM scoped
    GROUP BY scope
)
SELECT *,
    CASE WHEN months_2025 = 8 AND months_2026 = 8 AND oil_2025 > 0
        THEN ROUND(100.0 * (oil_2026 - oil_2025) / oil_2025, 2)
    END AS oil_yoy_pct,
    CASE WHEN months_2025 = 8 AND months_2026 = 8 AND gas_2025 > 0
        THEN ROUND(100.0 * (gas_2026 - gas_2025) / gas_2025, 2)
    END AS gas_yoy_pct
FROM totals
ORDER BY scope;

-- Top 10 gas operators: rank by unrounded gas sum, not oil volume.
SELECT
    oper_code,
    ROUND(SUM(gas_prod_1000_m3), 1) AS gas_produced_1000_m3,
    ROUND(SUM(oil_prod_m3), 1) AS oil_produced_m3
FROM aei.v_fact_battery_month
WHERE report_month BETWEEN DATE '2026-01-01' AND DATE '2026-08-01'
GROUP BY oper_code
ORDER BY SUM(gas_prod_1000_m3) DESC NULLS LAST, oper_code
LIMIT 10;

ROLLBACK;
