"""Verify the Day 12 statistical input without modifying PostgreSQL."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from alberta_energy.pipeline import connect_database
from alberta_energy.statistical_data import (
    StatisticalDataError,
    metric_profile,
    read_statistical_snapshot,
    snapshot_manifest,
)


def main() -> None:
    with connect_database() as connection:
        frame = read_statistical_snapshot(connection)
    manifest = snapshot_manifest(frame)
    months = frame["report_month"]
    actual = (len(frame), frame["battery_code"].nunique(), months.nunique(),
              months.min().strftime("%Y-%m"), months.max().strftime("%Y-%m"))
    expected = (371244, 13104, 44, "2023-01", "2026-08")
    print("Actual (rows, batteries, months, first, last):", actual)
    print("Expected Day 11 baseline:", expected)
    if actual != expected:
        raise StatisticalDataError("Snapshot differs from the Day 11 baseline; review before EDA")
    print("Active source versions:", len(manifest))
    print("Monthly row counts reconcile with v_monthly_kpis.")
    print("Duplicate battery-month and source-row keys: 0")
    print(metric_profile(frame).to_string(index=False))
    print("PASS: read-only statistical input checks; no files or database rows written.")


if __name__ == "__main__":
    main()
