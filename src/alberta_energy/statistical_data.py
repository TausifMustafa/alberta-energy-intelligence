"""Read and validate the active ST60 snapshot for statistical analysis."""

from typing import Any

import numpy as np
import pandas as pd

METRIC_UNITS = {
    "oil_prod_m3": "m3",
    "gas_prod_1000_m3": "1000 m3",
    "gas_flared_1000_m3": "1000 m3",
    "gas_vented_1000_m3": "1000 m3",
}
KEY = ["battery_code", "report_month"]
LINEAGE = ["source_file_id", "source_row_number", "source_file_name", "source_sha256"]
COLUMNS = [*KEY, "oper_code", *METRIC_UNITS, *LINEAGE]
# All identifiers are fixed project constants, not external input.
FACT_SQL = f"SELECT {', '.join(COLUMNS)} FROM aei.v_fact_battery_month ORDER BY battery_code, report_month"


class StatisticalDataError(ValueError):
    """The statistical input contract was violated."""


def prepare_snapshot(frame: pd.DataFrame) -> pd.DataFrame:
    """Validate grain and provenance; retain nulls, zeros and negatives."""
    missing = set(COLUMNS) - set(frame.columns)
    if missing or frame.empty:
        raise StatisticalDataError(f"Empty input or missing columns: {sorted(missing)}")
    result = frame[COLUMNS].copy()
    for column in ("battery_code", "oper_code", "source_file_name", "source_sha256"):
        values = result[column]
        if not values.map(lambda x: isinstance(x, str) and bool(x.strip())).all():
            raise StatisticalDataError(f"Invalid text in {column}")
        result[column] = values.astype("string")
    if not result["source_sha256"].str.fullmatch(r"[0-9a-f]{64}").all():
        raise StatisticalDataError("Invalid source checksum")
    result["report_month"] = pd.to_datetime(result["report_month"], errors="raise")
    months = result["report_month"]
    if months.isna().any() or not months.eq(months.dt.to_period("M").dt.to_timestamp()).all():
        raise StatisticalDataError("Invalid report month (expected month start)")
    if result.duplicated(KEY).any():
        raise StatisticalDataError("Duplicate battery-month key")
    for column, minimum in (("source_file_id", 1), ("source_row_number", 4)):
        if not result[column].map(lambda x, minimum=minimum: isinstance(x, (int, np.integer)) and not isinstance(x, bool) and x >= minimum).all():
            raise StatisticalDataError(f"Invalid {column}")
    if result.duplicated(["source_file_id", "source_row_number"]).any():
        raise StatisticalDataError("Duplicate source row")
    manifest = snapshot_manifest(result)
    if manifest["report_month"].duplicated().any() or manifest["source_file_id"].duplicated().any():
        raise StatisticalDataError("Inconsistent active source version mapping")
    for metric in METRIC_UNITS:
        # PostgreSQL keeps exact NUMERIC values; Float64 is for statistics only.
        result[metric] = pd.to_numeric(result[metric], errors="raise").astype("float64")
        if np.isinf(result[metric].to_numpy()).any():
            raise StatisticalDataError(f"Non-finite values in {metric}")
    return result.sort_values(KEY).reset_index(drop=True)


def snapshot_manifest(frame: pd.DataFrame) -> pd.DataFrame:
    """One source version and row count per reporting month."""
    fields = ["report_month", "source_file_id", "source_file_name", "source_sha256"]
    return (
        frame.groupby(fields, dropna=False, sort=True)
        .size().rename("battery_month_rows").reset_index()
    )


def read_statistical_snapshot(connection: Any) -> pd.DataFrame:
    """Read a consistent, explicitly read-only snapshot via a fresh connection."""
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cursor.execute(FACT_SQL)
        frame = pd.DataFrame.from_records(cursor.fetchall(), columns=COLUMNS)
        cursor.execute("SELECT report_month, battery_month_rows FROM aei.v_monthly_kpis ORDER BY report_month")
        expected = {pd.Timestamp(month): int(count) for month, count in cursor.fetchall()}
    result = prepare_snapshot(frame)
    actual = result.groupby("report_month").size().to_dict()
    if actual != expected:
        raise StatisticalDataError("Monthly row counts differ from SQL KPIs")
    return result


def metric_profile(frame: pd.DataFrame) -> pd.DataFrame:
    """Aggregate-only input checks, with no individual battery records."""
    rows = []
    for metric, unit in METRIC_UNITS.items():
        values = frame[metric]
        rows.append({
            "metric": metric,
            "unit": unit,
            "rows": len(values),
            "missing": int(values.isna().sum()),
            "zero": int(values.eq(0).sum()),
            "negative": int(values.lt(0).sum()),
            "positive": int(values.gt(0).sum()),
        })
    return pd.DataFrame(rows)
