"""Deterministic anomaly contract tests (also discoverable by pytest)."""

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from alberta_energy.anomaly import (
    AnomalyConfig,
    build_context,
    prior_features,
    score_metric,
)
from alberta_energy.statistical_data import METRIC_UNITS
from scripts.run_anomaly_analysis import audit_case, run_analysis, summarize

OIL = "oil_prod_m3"
CONFIG = AnomalyConfig(window_months=3, min_history=3)


def make_facts(series, start="2025-10-01"):
    """None means an absent row, np.nan means an observed missing metric."""
    rows = []
    for battery_number, (battery, values) in enumerate(series.items()):
        for i, (month, value) in enumerate(zip(pd.date_range(start, periods=len(values), freq="MS"), values, strict=True)):
            if value is None:
                continue
            rows.append({"battery_code": battery, "report_month": month, "oper_code": "0007" if i < 3 else "0008",
                         **dict.fromkeys(METRIC_UNITS, value), "source_file_id": i + 1,
                         "source_row_number": battery_number + 4, "source_file_name": f"month-{i}.csv",
                         "source_sha256": f"{i + 1:064x}"})
    return pd.DataFrame(rows)


def last(values, config=CONFIG, metric=OIL):
    return score_metric(build_context(make_facts({"0001": values})), metric, config).iloc[-1]


class AnomalyTests(unittest.TestCase):
    def test_modified_z_and_direction(self):
        row = last([90, 100, 110, 200])
        self.assertEqual(row.baseline_median, 100)
        self.assertEqual(row.historical_mad, 10)
        self.assertAlmostEqual(row.anomaly_score, 6.7449)
        self.assertTrue(row.anomaly_flag)
        self.assertEqual(row.reason_code, "MAD_HIGH")
        self.assertEqual(row.review_priority, "review")
        self.assertEqual(row.anomaly_direction, "high")
        low = last([90, 100, 110, 0])
        self.assertEqual(low.reason_code, "MAD_DROP_TO_ZERO")
        self.assertEqual(low.relative_deviation, -1)
        self.assertEqual(low.anomaly_direction, "low")

    def test_high_priority(self):
        self.assertEqual(last([90, 100, 110, 250]).review_priority, "high")
        self.assertEqual(last([0, 0, 0, 10000]).review_priority, "review")

    def test_unflagged_and_absolute_floor(self):
        ordinary = last([90, 100, 110, 105])
        self.assertFalse(ordinary.anomaly_flag)
        self.assertEqual(ordinary.reason_code, "WITHIN_SCORE_THRESHOLD")
        tiny = last([1.0, 1.1, 1.2, 2.0])
        self.assertGreater(tiny.anomaly_score, 5)
        self.assertFalse(tiny.anomaly_flag)
        self.assertEqual(tiny.reason_code, "BELOW_ABSOLUTE_FLOOR")
        self.assertTrue(pd.isna(tiny.relative_deviation))

    def test_zero_mad_all_zero_and_boundary(self):
        unchanged = last([0, 0, 0, 0])
        self.assertFalse(unchanged.anomaly_flag)
        self.assertEqual(unchanged.reason_code, "ZERO_MAD_UNCHANGED")
        small = last([0, 0, 0, 4.9])
        self.assertFalse(small.anomaly_flag)
        self.assertEqual(small.reason_code, "ZERO_MAD_BELOW_ABSOLUTE_FLOOR")
        boundary = last([0, 0, 0, 5.0])
        self.assertTrue(boundary.anomaly_flag)
        self.assertEqual(boundary.reason_code, "ALL_ZERO_HISTORY_POSITIVE")
        self.assertTrue(pd.isna(boundary.anomaly_score))
        self.assertTrue(pd.isna(boundary.relative_deviation))
        self.assertEqual(boundary.history_zero_count, 3)

    def test_zero_median_with_nonzero_history(self):
        row = last([0, 0, 10, 6])
        self.assertEqual(row.reason_code, "ZERO_MEDIAN_POSITIVE")
        self.assertTrue(row.anomaly_flag)
        self.assertEqual(row.history_zero_count, 2)

    def test_positive_zero_mad_relative_safeguard(self):
        small = last([100, 100, 100, 120])
        self.assertFalse(small.anomaly_flag)
        self.assertEqual(small.reason_code, "ZERO_MAD_BELOW_RELATIVE_FLOOR")
        large = last([100, 100, 100, 125])
        self.assertTrue(large.anomaly_flag)
        self.assertEqual(large.reason_code, "ZERO_MAD_HIGH")
        self.assertEqual(last([100, 100, 100, 0]).reason_code, "ZERO_MAD_DROP_TO_ZERO")
        self.assertEqual(last([100, 100, 100, 70]).reason_code, "ZERO_MAD_LOW")

    def test_missing_negative_and_nonfinite_current(self):
        for current, reason in ((np.nan, "MISSING_CURRENT"), (-1, "NEGATIVE_CURRENT"), (np.inf, "NONFINITE_CURRENT")):
            with self.subTest(current=current):
                row = last([10, 20, 30, current])
                self.assertTrue(pd.isna(row.anomaly_flag))
                self.assertTrue(pd.isna(row.anomaly_score))
                self.assertEqual(row.reason_code, reason)

    def test_prior_invalid_values_and_calendar_gaps(self):
        row = last([10, 20, None, 40, 100])
        self.assertEqual(row.history_count, 2)
        self.assertTrue(pd.isna(row.anomaly_flag))
        self.assertEqual(row.reason_code, "INSUFFICIENT_HISTORY")
        invalid_history = last([10, -1, np.nan, 100])
        self.assertEqual(invalid_history.history_count, 1)
        self.assertTrue(pd.isna(invalid_history.baseline_median))
        gap = last([10, 20, None, 40])
        self.assertEqual(gap.previous_gap_months, 1)
        self.assertTrue(gap.operator_changed)

    def test_first_and_changed_operator(self):
        result = score_metric(build_context(make_facts({"0001": [1, 2, 3, 100]})), OIL, CONFIG)
        self.assertTrue(pd.isna(result.iloc[0].operator_changed))
        self.assertTrue(pd.isna(result.iloc[0].previous_gap_months))
        self.assertFalse(result.iloc[1].operator_changed)
        self.assertTrue(result.iloc[3].operator_changed)
        self.assertEqual(result.iloc[3].history_count, 3)

    def test_no_current_or_future_leakage_and_isolation(self):
        facts = make_facts({"0001": [90, 100, 110, 200, 4], "0002": [1000, 2000, 3000, 4000, 5000]})
        base = score_metric(build_context(facts), OIL, CONFIG)
        changed = facts.copy()
        changed.loc[(changed["battery_code"] == "0001") & (changed["report_month"] >= pd.Timestamp("2026-01-01")), OIL] = 99999
        changed.loc[changed["battery_code"].eq("0002"), OIL] = 2
        other = score_metric(build_context(changed), OIL, CONFIG)
        target = base["battery_code"].eq("0001") & base["report_month"].eq(pd.Timestamp("2026-01-01"))
        self.assertEqual(base.loc[target, "baseline_median"].iloc[0], other.loc[target, "baseline_median"].iloc[0])
        self.assertEqual(base.loc[target, "historical_mad"].iloc[0], other.loc[target, "historical_mad"].iloc[0])
        self.assertEqual(base.loc[target, "history_count"].iloc[0], other.loc[target, "history_count"].iloc[0])

    def test_per_metric_floor(self):
        for metric, value, expected in ((OIL, 1, False), ("gas_prod_1000_m3", 1, True),
                                        ("gas_flared_1000_m3", 0.5, False), ("gas_vented_1000_m3", 0.5, True)):
            with self.subTest(metric=metric):
                self.assertEqual(bool(last([0, 0, 0, value], metric=metric).anomaly_flag), expected)

    def test_determinism_identity_and_revision(self):
        facts = make_facts({"0001": [1, 2, 3, 10], "0002": [0, 0, 0, 8]})
        one = build_context(facts)
        two = build_context(facts.sample(frac=1, random_state=42))
        pd.testing.assert_frame_equal(score_metric(one, OIL, CONFIG), score_metric(two, OIL, CONFIG))
        self.assertEqual(one.snapshot_id, two.snapshot_id)
        revised = facts.copy()
        revised.loc[revised["source_file_id"].eq(1), "source_sha256"] = "f" * 64
        self.assertNotEqual(one.snapshot_id, build_context(revised).snapshot_id)
        self.assertNotEqual(CONFIG.config_id, AnomalyConfig(window_months=3, min_history=3, score_threshold=3.5).config_id)

    def test_duplicate_and_invalid_configuration(self):
        facts = make_facts({"0001": [1, 2, 3]})
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            build_context(pd.concat([facts, facts.iloc[[0]]]))
        with self.assertRaises(ValueError):
            AnomalyConfig(window_months=3, min_history=4)
        with self.assertRaises(ValueError):
            AnomalyConfig(vent_floor=0)
        with self.assertRaises(ValueError):
            AnomalyConfig(score_threshold=8)

    def test_vectorized_features_match_direct_windows(self):
        rng = np.random.default_rng(120)
        grid = rng.choice([np.nan, -1.0, 0.0, 1.0, 10.0, 90.0], size=(13, 44))
        for window in (6, 12, 18):
            counts, zeros, medians, mads = prior_features(grid, window, block_size=4)
            for battery in range(len(grid)):
                for month in range(grid.shape[1]):
                    values = grid[battery, max(0, month - window):month]
                    values = values[np.isfinite(values) & (values >= 0)]
                    self.assertEqual(counts[battery, month], len(values))
                    self.assertEqual(zeros[battery, month], int((values == 0).sum()))
                    if len(values):
                        med = np.median(values)
                        self.assertEqual(medians[battery, month], med)
                        self.assertEqual(mads[battery, month], np.median(np.abs(values - med)))
                    else:
                        self.assertTrue(np.isnan(medians[battery, month]))
                        self.assertTrue(np.isnan(mads[battery, month]))

    def test_sensitivity_keeps_fallback_flags_fixed_and_audit(self):
        facts = make_facts({"0001": [90, 100, 110, 200], "0002": [0, 0, 0, 10]})
        result = score_metric(build_context(facts), OIL, CONFIG)
        summary, sensitivity, _ = summarize(result, OIL, CONFIG)
        evaluation = [row for row in sensitivity if row["period"] == "evaluation"]
        self.assertEqual([row["fallback_flags_fixed"] for row in evaluation], [1, 1, 1])
        self.assertEqual([row["combined_flags"] for row in evaluation], [2, 2, 1])
        self.assertEqual([row["score_eligible"] for row in evaluation], [1, 1, 1])
        self.assertEqual(summary[0]["reported"], len(result))
        for row in result.itertuples(index=False):
            audit_case(row, facts, CONFIG)

    def test_full_synthetic_export_roundtrip(self):
        facts = make_facts({"0001": [90, 100, 110, 200, 100], "0002": [0, 0, 0, 10, 0], "0003": [None, None, None, 5, 5]})
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "results"
            manifest = run_analysis(facts, directory, CONFIG, enforce_dated_eda=False)
            self.assertEqual(sum(entry["rows"] for entry in manifest["metric_exports"]), len(facts) * 4)
            self.assertTrue((directory / "anomaly_summary.txt").is_file())
            self.assertTrue((directory / "private_cases.csv").is_file())
            self.assertGreater(manifest["case_audits_passed"], 0)
            with self.assertRaises(FileExistsError):
                run_analysis(facts, directory, CONFIG, enforce_dated_eda=False)


if __name__ == "__main__":
    unittest.main()
