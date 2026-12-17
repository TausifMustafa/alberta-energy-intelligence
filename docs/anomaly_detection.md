# Explainable ST60 anomaly detection — v1 methodology

## Status and scope

Day 12 initial policy and implementation, selected from the executed aggregate EDA on the dated Jan 2023–Aug 2026 active ST60 snapshot. The notebook recorded 371,244 accepted battery-months, 13,104 reported battery codes and 44 months. The owner executed the full anomaly engine against the dated local PostgreSQL snapshot on 2026-12-17. Validation confirmed 1,484,976 result rows, exact EDA reconciliation for all four metrics, four successful export roundtrips and 20 representative real-data case audits. The targeted anomaly suite passed 16 tests and seven subtests, and Ruff validation passed. These checks establish implementation correctness against the tested contracts, not anomaly detection accuracy against labeled outcomes.

The input is `aei.v_fact_battery_month` through the Batch A repeatable-read, read-only statistical reader. Each metric is evaluated separately using original source units. One reported battery code is a reporting identifier; it does not necessarily represent an unchanged physical site. ST60 covers reported crude oil/bitumen battery quantities, not all Alberta energy activity. Unusual observations suggest review; we cannot infer an incident, failure, environmental release, regulatory violation, or cause.

## Evidence and frozen initial configuration

Calibration: Jul 2024–Dec 2025 inclusive (151,487 reported battery-months per metric), chosen so all tested windows have a full preceding global calendar span. The descriptive EDA spans the entire dated snapshot; the candidate comparison and magnitude evidence used to set the initial rules use only calibration. Jan–Aug 2026 is a separate chronological evaluation period, not a ground-truth accuracy test. Full historical output includes earlier warmup and insufficient-history records. Active source revisions may not have been available at each historical reporting time; this is retrospective, not a real-time backtest.

| Configuration | History eligibility (%) |
|---|---:|
| 6 months / 3 | 96.7535 |
| 6 months / 6 | 93.4318 |
| 12 months / 3 | 97.0882 |
| **12 months / 6** | **95.0583** |
| 12 months / 9 | 92.9096 |
| 18 months / 6 | 95.3884 |
| 18 months / 9 | 93.5724 |

The 12-month / six-valid-observation choice balances history coverage with recency and uses only the prior 12 calendar months. An absent battery-month is not a zero. All four metrics have zero missing/negative values in this dated snapshot, but the engine protects future inputs.

| Metric | Full snapshot zero share (%) | Eligible zero MAD (%) in calibration | Raw score > 5 rate (%) among positive MAD | Absolute deviation P10 among raw > 5 candidates | Initial absolute floor (original source unit) |
|---|---:|---:|---:|---:|---:|
| Oil production (m³) | 15.9574 | 11.5291 | 4.3485 | 6.3 | 5.0 |
| Gas production (thousand m³) | 14.5513 | 14.9041 | 7.2459 | 1.75 | 1.0 |
| Gas flaring (thousand m³) | 82.9848 | 83.1668 | 8.9150 | 1.7 | 1.0 |
| Gas venting (thousand m³) | 38.7217 | 61.6468 | 7.4997 | 0.6 | 0.5 |

The floors are rounded, provisional review-materiality choices informed by the calibration magnitude evidence, not industry or regulatory thresholds. They suppress extremely small absolute variations while retaining larger changes, and may also suppress genuine small changes. Zero-MAD positive-baseline fallback uses a 25% relative-deviation floor in addition to the absolute floor; this is an explicit conservative engineering choice without labeled outcomes. Zero-MAD histories are often intermittent rather than constant across every month. A zero historical median is not proof of a new start.

Initial config: 12 months, six valid history values, absolute modified Z-score strictly greater than 5, high review priority only for flagged modified-Z observations with absolute score strictly greater than 7; fixed metric floors above, zero-MAD positive-baseline relative floor 25%. Sensitivity compares 3.5, 5, and 7 with all other settings held fixed. The choice is an initial review policy; no threshold is empirically optimal without labeled outcomes.

## Algorithm and rule precedence

1. Build a calendar grid by battery code, without creating result rows for absent battery-months. Preserve original historical operator and source row metadata. For time t, include valid nonnegative values from [t−12 months, t); no current or future values affect its baseline. Count reported zeros as valid history. Track valid and zero history counts. No interpolation or imputation.
2. Missing, negative or nonfinite current measurement -> unscorable. Fewer than six valid prior observations -> unscorable. An unscorable result has a nullable flag (`NULL`/empty CSV); score remains null. Baseline and MAD are null when minimum history fails. Prior reporting gaps and operator changes are context fields, not triggers. The baseline is not reset when the historical operator changes.
3. Compute median m and MAD = median(abs(history−m)). If MAD > 0, score z = 0.67449 × (current−m)/MAD. Flag only when abs(z) > 5 AND abs(current−m) reaches the metric floor. A finite score can be retained when materiality suppresses the flag. A nonfinite score is unscorable, not infinity.
4. If MAD = 0, never divide by it. A value unchanged from the median is evaluated and unflagged. For a changed value with m = 0, apply the absolute floor. Distinguish all observed valid history zero from zero median with some positive history. For a changed value with m > 0, apply both the absolute floor and absolute deviation >= 0.25 × m. For these fallbacks the statistical score remains null. A positive baseline falling to zero is separately identified when flagged. These are reporting deviations, not confirmed shutdown or restart events.
5. Relative deviation is a signed fraction (current−median)/median and is provided only for eligible observations whose positive baseline is at least the metric floor. This prevents unstable percentage outputs with tiny denominators; the zero-MAD relative guard is implemented directly on the difference, so it does not require this displayed ratio. Absolute and relative materiality boundaries are inclusive with numerical comparison tolerance 1e-12. Score thresholds are strict. Absolute deviation uses original metric units.
6. A flagged modified-Z observation with abs(z) > 7 receives `high` review priority; other flags receive `review`. Unflagged -> `none`, unscorable -> `not_evaluated`. Priority is statistical triage, not consequence or safety risk; zero-MAD deviations do not have comparable Z-scores. Flag direction is `high` or `low` only for flagged rows.

## Result grain and important fields

One row per observed battery code × reporting month × metric for one snapshot/configuration. For this baseline, verified 1,484,976 result rows (four separate metric exports, each 371,244), including unflagged and unscorable rows.

- Identity: `battery_code`, `report_month`, `oper_code`, `metric`, `unit`; codes stay text.
- Values: `observed_value`, `baseline_median`, `historical_mad`, `signed_deviation`, `absolute_deviation`, `relative_deviation` (fraction, not percent), `anomaly_score`.
- Eligibility/context: `window_months`, `min_history`, `history_count`, `history_zero_count`, `absolute_floor`, `score_threshold`, `previous_gap_months` (absent months between consecutive observations, null for first report), `operator_changed` (previous observed operator differs, null for first report; may span a gap).
- Classification: `scoring_method` (`modified_z`, `zero_mad_rule`, `none`), `scoring_status` (`flagged`, `unflagged`, `unscorable`), `anomaly_flag` (nullable bool), `anomaly_direction`, `reason_code`, `review_priority`.
- Reproducibility: `rule_version`, `config_id` (SHA-256 hash of canonical configuration including rule version), `snapshot_id` (SHA-256 hash of sorted month/source filename/checksum/row-count manifest, excluding local DB surrogate IDs).
- Lineage: `source_file_id`, `source_row_number`, `source_file_name`, `source_sha256`. Exact source values remain auditable in PostgreSQL. Float64 is for statistical computations only.

### Reason codes

| Code | Meaning |
|---|---|
| `MISSING_CURRENT`, `NEGATIVE_CURRENT`, `NONFINITE_CURRENT` | Current observation cannot be evaluated |
| `INSUFFICIENT_HISTORY` | Fewer than configured prior valid observations |
| `NUMERIC_UNSCORABLE` | Required baseline/finite score could not be computed |
| `WITHIN_SCORE_THRESHOLD` | Positive MAD, score threshold not exceeded |
| `BELOW_ABSOLUTE_FLOOR` | Score threshold exceeded, but absolute change too small under policy |
| `MAD_HIGH`, `MAD_LOW`, `MAD_DROP_TO_ZERO` | Positive-MAD rule flags high/low/positive-to-zero deviation |
| `ZERO_MAD_UNCHANGED` | Zero MAD and current equals baseline |
| `ZERO_MAD_BELOW_ABSOLUTE_FLOOR` | Zero-MAD deviation does not reach absolute floor |
| `ZERO_MAD_BELOW_RELATIVE_FLOOR` | Zero-MAD positive-baseline deviation does not reach relative floor |
| `ALL_ZERO_HISTORY_POSITIVE` | Material positive current value after all valid prior values were zero |
| `ZERO_MEDIAN_POSITIVE` | Material positive current value with zero historical median and some positive prior history |
| `ZERO_MAD_HIGH`, `ZERO_MAD_LOW`, `ZERO_MAD_DROP_TO_ZERO` | Zero-MAD positive-baseline material increase/decrease/positive-to-zero |

## Reproduction and validation

From the existing Windows repository root and active `.venv`:

```powershell
python -m pytest tests/test_anomaly.py -q
python -m ruff check src/alberta_energy/anomaly.py scripts/run_anomaly_analysis.py tests/test_anomaly.py
python scripts/run_anomaly_analysis.py
```

The runner opens PostgreSQL read-only through the existing Batch A reader. No schema changes or database writes. It requires the dated baseline and checks the notebook's independent calibration outcomes (history eligibility, positive/zero MAD, raw score counts at 3.5/5/7) exactly for all four metrics. It also checks grain, finite outputs, nullable flag consistency, CSV key/flag roundtrip, and recomputes selected ordinary, flagged and unscorable evaluation cases using direct historical slices. Local synthetic tests exercise configuration, gap/calendar semantics, leakage, isolation, data validity, both scoring methods, materiality, deterministic results, sensitivity and a complete compressed export roundtrip. Real cases are not labeled ground truth. Reconciliation compares against a read-only EDA on the same snapshot, not an independent external incident database.

Output is written into a new directory `data/processed/statistics/anomaly_v1/` only after all validation passes. Existing output is not overwritten; use `--output data/processed/statistics/anomaly_v1_repeat` for a separate comparison run if needed. The runner saves:

- Four gzip CSV metric files with complete result rows; empty flag = unscorable, `True` = flagged, `False` = evaluated unflagged.
- `run_manifest.json`: full configuration, source manifest, hashes, metric output counts and case audit count.
- `summary.csv`, `sensitivity.csv`, `reason_counts.csv`, `anomaly_summary.txt`: aggregate outcomes. Overall anomaly rates use all evaluated rows, raw score exceedance rates use positive-MAD score-eligible rows. Threshold simulation adjusts only the modified-Z rule, never the zero-MAD fallback.
- `private_cases.csv`: deterministic middle-magnitude representative records for each available method/status category and metric in 2026; the runner directly recalculates history, median, MAD, score and flag for these cases.

Day 13 will integrate the verified local output into a PostgreSQL result table with its own constraints and relationships to the existing BI star schema. No generated output, real case records, raw data, notebook output, passwords, or database are authorized for public publication by this implementation. Keep generated artifacts under the Git-ignored directory.
