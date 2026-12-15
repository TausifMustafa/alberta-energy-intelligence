# Flaring & Venting — Power BI report

**Status:** implemented locally; targeted SQL/DAX reconciliation and owner-reported report interaction checks passed on December 15, 2026. The canonical PBIX remains local at `data/processed/powerbi/AlbertaEnergyIntelligence.pbix`.

## Purpose and scope

Analyze reported volumes by month, operator, field centre and battery code, using the same four-table Import model and 44-month January 2023–August 2026 snapshot. No schema or ETL change. ST60 covers reporting batteries, not all Alberta operations. Reported quantities are not emissions mass, a compliance determination or a causal finding.

AER [ST60](https://www.aer.ca/data-and-performance-reports/statistical-reports/st60) and [catalogue](https://www1.aer.ca/productcatalogue/28.html) identify gas production, receipts, flare and vent in thousands of cubic metres. [Manual 011](https://www.aer.ca/regulations-and-compliance-enforcement/rules-and-regulations/manuals/manual-011-how-to-submit-volumetric-data-to-the-aer) distinguishes receipts from production in facility accounting. [Directive 060](https://www.aer.ca/regulations-and-compliance-enforcement/rules-and-regulations/directives/directive-060) governs flaring, incinerating and venting; this dashboard does not implement regulatory tests. [AER emissions guidance](https://www.aer.ca/data-and-performance-reports/industry-performance/methane-performance/emissions-data) identifies a major definition change in 2020, before our snapshot. Source references reviewed December 11, 2026.

Venting share is vent / (flare + vent) for complete nonnegative volumes with positive combined denominator. It is a composition measure only, not a fraction of total gas produced or conservation rate. Production-based intensity deferred because receipts and facility balance are not resolved in the current model. No methane/CO2 conversion. See [DAX](../powerbi/dax/flaring_venting_measures.md) for guards and matched-period logic. A tiny positive baseline can yield a large YoY; use absolute values alongside percentages. A blank combined measure means unavailable, not necessarily zero; missing accepted-row measurements are not the same as absent facility-month records.

## Implemented page (1920 × 1080)

The page reuses Production Performance's theme, four slicers and reporting-period indicator. Default scope: January–August 2026, all operators and field centres. Use first-of-month endpoints and adjust both year and month slicers for historical selections.

| Visual | Fields / configuration |
| --- | --- |
| Year | DimDate[report_year] |
| Reporting Month (Between) | DimDate[month_start] |
| Operator | DimOperator[oper_code] |
| Field Centre | FactBatteryMonth[field_centre] |
| Selected reporting period | Reporting Period Context |
| Six KPI cards | Gas Flared, Gas Vented, Flared + Vented, Venting Share %, Flaring Matched YoY %, Venting Matched YoY % |
| Monthly flaring | DimDate[year_month], Gas Flared (1,000 m³) |
| Monthly venting | DimDate[year_month], Gas Vented (1,000 m³) |
| Field-centre comparison | FactBatteryMonth[field_centre]; stacked horizontal bars for flare and vent; combined total labels |
| Top 10 operators | DimOperator[oper_code], combined volume; descending Top N by combined volume |
| Top 10 batteries | FactBatteryMonth[battery_code], flared, vented, combined, venting share; descending Top N by combined volume; totals off |

The final design uses a single row of six KPI cards, straight-line monthly trends with markers, independent auto-scaled Y-axes, zero-based bar charts, and a compact bottom-row battery table. Amber represents flaring, purple venting and navy combined volume. The owner adjusted the original proposed positions manually; exact final coordinates are not recorded here. The final local PBIX is authoritative. Read axis values when interpreting nonzero trend baselines. The ranking is by reported volume, not environmental performance or anomaly severity. Historical attribution follows the fact records. Ties at the Top N cutoff may add rows.

## Validation evidence

The owner ran all four statements in [validate_flaring_venting.sql](../sql/validate_flaring_venting.sql) individually against the unchanged 44-month PostgreSQL snapshot. Screenshots show 371,244 records, 44 reporting months, zero missing flaring or venting measurements and zero negative flaring or venting measurements. These checks concern accepted records, not completeness of all physical facilities or source accuracy.

The overall six KPI cards reconciled at displayed precision. The DAX Query View check returned eight numerical metrics for each of the all-operator and operator-0007 scopes: all 16 matched PostgreSQL at displayed precision (volume precision 0.1, percentage precision 0.01 percentage points). See the [DAX reference and reproducible query](../powerbi/dax/flaring_venting_measures.md).

| Metric (volumes in 1,000 m³) | Jan–Aug 2026, all operators |
| --- | ---: |
| Gas flared | 561,264.5 |
| Gas vented | 55,689.4 |
| Combined volume | 616,953.9 |
| Venting share | 9.03% |
| Matched 2025 flared volume | 523,466.9 |
| Matched 2025 vented volume | 58,885.9 |
| Flaring YoY | +7.22% |
| Venting YoY | -5.43% |

The eight monthly SQL results sum to the displayed overall totals, and both trend shapes agree visually with the SQL series; individual DAX trend points were not separately queried. All ten operator codes and order and rounded labels, ten field-centre names and combined labels, and ten battery codes, order and displayed volume columns were reconciled against SQL. The individual battery venting-share percentages and exact chart series values were not independently checked point by point.

SQL scenario checks returned blank historical comparisons for 2023 and the cross-year selection, and null metrics for operator 0039 with no observations. The owner confirmed report interaction checks passed for operator 0007, August 2026, 2023 missing history, Slave Lake and the August 2025–June 2026 cross-year selection. These interaction checks were owner-reported, not individually screenshot-reconciled. No synthetic DAX null/negative/zero-denominator tests were executed. No new Python tests or ETL runs were necessary for this report-only milestone.

## Findings and limitations

For the matched January–August periods, reported flaring increased 7.22% while reported venting decreased 5.43%. This is a descriptive observation for the project's ST60 snapshot, not a causal or regulatory conclusion. These periods are not matched-battery cohorts.

The project intentionally does not implement gas-production intensity, conservation rates, emissions mass, equipment-failure diagnosis or compliance classifications. Anomaly detection and facility drillthrough remain future milestones. No raw records, PBIX, screenshots or derived datasets are included in this documentation update. Review source terms and obtain owner approval before publishing report assets or data exports.
