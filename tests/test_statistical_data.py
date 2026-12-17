"""Synthetic contract checks for the statistical input reader."""

import pandas as pd
import pytest

from alberta_energy.statistical_data import (
    METRIC_UNITS,
    StatisticalDataError,
    metric_profile,
    prepare_snapshot,
    snapshot_manifest,
)


@pytest.fixture
def sample():
    return pd.DataFrame([
        {"battery_code": "0001", "report_month": "2023-02-01", "oper_code": "0008",
         **dict.fromkeys(METRIC_UNITS, 0), "source_file_id": 2, "source_row_number": 4,
         "source_file_name": "feb.csv", "source_sha256": "b" * 64},
        {"battery_code": "0001", "report_month": "2023-01-01", "oper_code": "0007",
         **dict.fromkeys(METRIC_UNITS, 2), "source_file_id": 1, "source_row_number": 4,
         "source_file_name": "jan.csv", "source_sha256": "a" * 64},
    ])


def test_sorted_codes_and_null_zero_negative(sample):
    sample.loc[1, "oil_prod_m3"] = None
    sample.loc[1, "gas_prod_1000_m3"] = -1
    result = prepare_snapshot(sample)
    assert result["battery_code"].tolist() == ["0001", "0001"]
    assert result["oper_code"].tolist() == ["0007", "0008"]
    assert pd.isna(result.loc[0, "oil_prod_m3"])
    assert result.loc[1, "oil_prod_m3"] == 0
    profile = metric_profile(result).set_index("metric")
    assert profile.loc["oil_prod_m3", "missing"] == 1
    assert profile.loc["gas_prod_1000_m3", "negative"] == 1
    assert snapshot_manifest(result)["battery_month_rows"].tolist() == [1, 1]


def test_duplicate_key_rejected(sample):
    with pytest.raises(StatisticalDataError, match="Duplicate battery-month"):
        prepare_snapshot(pd.concat([sample, sample.iloc[[0]]]))


def test_invalid_month_rejected(sample):
    sample.loc[0, "report_month"] = "2023-02-02"
    with pytest.raises(StatisticalDataError, match="Invalid report month"):
        prepare_snapshot(sample)


def test_multiple_versions_rejected(sample):
    sample.loc[0, "report_month"] = "2023-01-01"
    sample.loc[0, "battery_code"] = "0002"
    with pytest.raises(StatisticalDataError, match="source version"):
        prepare_snapshot(sample)


def test_nonfinite_measurement_rejected(sample):
    sample["oil_prod_m3"] = float("inf")
    with pytest.raises(StatisticalDataError, match="Non-finite"):
        prepare_snapshot(sample)


def test_missing_column_rejected(sample):
    with pytest.raises(StatisticalDataError, match="missing columns"):
        prepare_snapshot(sample.drop(columns="source_sha256"))
