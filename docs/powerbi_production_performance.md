# Production Performance — Power BI report

## Scope and implementation

Day 10 adds a Production Performance page to the existing Import-mode Power BI report. The canonical report is `data/processed/powerbi/AlbertaEnergyIntelligence.pbix` (local only). The original Day 8 and Day 9 reports are preserved under `data/processed/powerbi/backups/pre_day10_2026-10-15/`.

Source: [AER ST60](https://www.aer.ca/data-and-performance-reports/statistical-reports/st60), 44 reporting months (January 2023–August 2026), 371,244 accepted battery-month observations. ST60 is reported battery-level data, not all Alberta production. A reported volume change is not proof of operational efficiency, failure, causation or regulatory compliance.

## Business questions and page design

The page compares reported oil and gas production across equivalent reporting months, and explores the contribution of operators, field centres and battery codes. It uses the existing four-table semantic model, not a new database schema. The 1920 × 1080 page retains the light theme, teal oil and blue gas convention.

| Visual | Fields / measures |
| --- | --- |
| Year | DimDate[report_year] |
| Reporting Month (Between) | DimDate[month_start] |
| Operator | DimOperator[oper_code] |
| Field Centre | FactBatteryMonth[field_centre] |
| Reporting period | Reporting Period Context |
| Four KPI cards | Oil Produced (m³), Gas Produced (1,000 m³), Oil Matched YoY %, Gas Matched YoY % |
| Two monthly trends | DimDate[year_month], respective oil and gas measures |
| Field-centre oil contribution | FactBatteryMonth[field_centre], Oil Produced (m³) |
| Top 10 gas operators | DimOperator[oper_code], Gas Produced (1,000 m³); Top N by gas, descending |
| Top 10 battery codes by oil volume | FactBatteryMonth[battery_code], current oil, matched prior oil, oil YoY %, current gas; Top N by oil, descending; totals off |

The battery table is a volume-ranked investigation starting point, not a ranking of changes or facility performance. Blank comparisons are intentionally retained. Operator codes are historical reporting keys; battery codes do not prove an unchanged physical facility. Trend axes can have nonzero lower bounds; read the values rather than infer changes from visual steepness.

## Matched-period method

See [production measures](../powerbi/dax/production_measures.md). Selected month-start dates are shifted back 12 months. Only date filters are replaced; operator, field centre and battery filters remain. Both periods must contain observations in every selected month and the selection must be within one calendar year. Percentage comparisons require a positive prior-period total. This is not a matched-battery cohort: portfolios can change between years. Month coverage is record-based and does not guarantee every quantity is non-null. Very small positive baselines can yield unstable percentages. For reliable selections, use first-of-month dates and explicit year filtering.

## Validation evidence

Overall Jan–Aug 2026 versus Jan–Aug 2025 was reconciled independently in PostgreSQL and Power BI. Operator 0007 was checked separately. Volume comparisons use the displayed precision (cards are abbreviated); percentage cards match to two decimal places.

| Scope | 2025 oil (m³) | 2026 oil (m³) | Oil YoY | 2025 gas (1,000 m³) | 2026 gas (1,000 m³) | Gas YoY |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 79,904,678.2 | 91,107,077.1 | 14.02% | 20,271,300.1 | 21,241,534.6 | 4.79% |
| Operator 0007 | 6,010,494.4 | 6,020,983.9 | 0.17% | 256,008.2 | 254,234.1 | -0.69% |

Both periods contain eight reporting months in both scopes. The overall oil increase exceeds the gas increase in percentage terms; this is a descriptive comparison of reported quantities only.

### Gas operator ranking — Jan–Aug 2026

| Rank | Operator | Gas (1,000 m³) |
| ---: | --- | ---: |
| 1 | 0HE9 | 3,683,980.1 |
| 2 | A5D4 | 2,417,039.7 |
| 3 | A5D1 | 1,992,941.8 |
| 4 | A216 | 1,048,968.6 |
| 5 | A5BE | 884,489.0 |
| 6 | A04N | 482,952.7 |
| 7 | 0G30 | 453,725.2 |
| 8 | 0RL9 | 429,507.6 |
| 9 | 0TD9 | 391,564.5 |
| 10 | A8T8 | 388,682.9 |

An initial chart retained the copied oil-based Top N filter. After switching the filter to gas, all ten operator codes, their order and displayed rounded volumes matched SQL. This is a volume ranking, not an efficiency ranking.

## December 11, 2026 resumption health check

The owner reported clearing Windows Downloads. All nine checked project paths and all 11 ST60 source files were present. Python 3.13.16, pip check and Ruff passed. pytest: 56 passed, 4 skipped (opt-in analytical DB tests); the transaction test was deliberately excluded. Source preflight: 44 months, 371,244 accepted, zero quarantined, zero warning issues. `--verify-db data/raw` passed for all 44 months, reconciling source checksums, counts and five volume totals per month. SQL confirmed 13,104 distinct battery codes and the expected Jan–Aug production totals. The owner reported Power BI reopening, backup, interaction and refresh checks were good.

Run the independent queries in [validate_production_performance.sql](../sql/validate_production_performance.sql) against the same snapshot. The individual queries were used during Day 10; this consolidated file has not been executed as a batch. Additional final interaction/edge-case checks and a new final test run were deferred at the owner's request. Field-centre and battery rankings have not been independently reconciled here. No anomaly detection is claimed. PBIX, raw data and local status remain excluded from Git; no publication is authorized.
