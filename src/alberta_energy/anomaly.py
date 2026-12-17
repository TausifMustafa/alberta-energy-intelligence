"""Explainable retrospective anomaly rules for reported ST60 battery-months."""

import hashlib
import json
import warnings
from dataclasses import asdict, dataclass
from numbers import Integral

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from alberta_energy.statistical_data import LINEAGE, METRIC_UNITS, snapshot_manifest

RULE_VERSION = "st60-anomaly-v1.0"
MAD_FACTOR = 0.67449
TOLERANCE = 1e-12  # Only for comparisons of absolute/relative materiality boundaries.


@dataclass(frozen=True)
class AnomalyConfig:
    """Fixed review policy, calibrated on Jul 2024--Dec 2025, without labels."""

    window_months: int = 12
    min_history: int = 6
    score_threshold: float = 5.0
    high_score_threshold: float = 7.0
    zero_mad_relative_floor: float = 0.25
    oil_floor: float = 5.0  # m3
    gas_floor: float = 1.0  # thousand m3
    flare_floor: float = 1.0  # thousand m3
    vent_floor: float = 0.5  # thousand m3

    def __post_init__(self):
        for name in ("window_months", "min_history"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.min_history > self.window_months or self.window_months > 120:
            raise ValueError("Require min_history <= window_months <= 120")
        numbers = (self.score_threshold, self.high_score_threshold,
                   self.zero_mad_relative_floor, *self.floors.values())
        if not all(np.isfinite(v) and v > 0 for v in numbers):
            raise ValueError("All thresholds and volume floors must be positive and finite")
        if self.high_score_threshold < self.score_threshold:
            raise ValueError("High score threshold must be at least the review threshold")

    @property
    def floors(self):
        return {
            "oil_prod_m3": self.oil_floor,
            "gas_prod_1000_m3": self.gas_floor,
            "gas_flared_1000_m3": self.flare_floor,
            "gas_vented_1000_m3": self.vent_floor,
        }

    @property
    def config_id(self):
        policy = {"rule_version": RULE_VERSION, **asdict(self)}
        return _digest(policy)


def _digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def snapshot_identity(frame):
    """Stable hash of active monthly source provenance, independent of DB IDs."""
    manifest = snapshot_manifest(frame).sort_values("report_month")
    records = [
        {"report_month": pd.Timestamp(row.report_month).strftime("%Y-%m-%d"),
         "source_file_name": row.source_file_name, "source_sha256": row.source_sha256,
         "battery_month_rows": int(row.battery_month_rows)}
        for row in manifest.itertuples(index=False)
    ]
    return _digest(records), records


@dataclass
class AnomalyContext:
    frame: pd.DataFrame
    row_battery: np.ndarray
    row_month: np.ndarray
    grid_shape: tuple[int, int]
    previous_gap_months: pd.Series
    operator_changed: pd.Series
    snapshot_id: str
    manifest: list


def build_context(frame: pd.DataFrame) -> AnomalyContext:
    """Build calendar coordinates once from the validated Batch A input."""
    required = {"battery_code", "report_month", "oper_code", *METRIC_UNITS, *LINEAGE}
    if frame.empty or not required.issubset(frame.columns):
        raise ValueError("Empty input or missing anomaly input columns")
    facts = frame.copy()
    facts["report_month"] = pd.to_datetime(facts["report_month"], errors="raise")
    dates = facts["report_month"]
    if dates.isna().any() or not dates.eq(dates.dt.to_period("M").dt.to_timestamp()).all():
        raise ValueError("Expected month-start dates")
    for key in ("battery_code", "oper_code"):
        if not facts[key].map(lambda value: isinstance(value, str) and bool(value.strip())).all():
            raise ValueError(f"Invalid text key: {key}")
    if facts.duplicated(["battery_code", "report_month"]).any():
        raise ValueError("Duplicate battery-month key")
    facts = facts.sort_values(["battery_code", "report_month"]).reset_index(drop=True)
    row_battery, unique_batteries = pd.factorize(facts["battery_code"], sort=True)
    serial = facts["report_month"].dt.year * 12 + facts["report_month"].dt.month
    row_month = (serial - serial.min()).to_numpy(dtype=np.int64)
    same_battery = facts["battery_code"].eq(facts["battery_code"].shift()).fillna(False)
    gaps = (serial.diff() - 1).where(same_battery).astype("Int64")
    operator_changed = facts["oper_code"].ne(facts["oper_code"].shift()).astype("boolean")
    operator_changed = operator_changed.where(same_battery, pd.NA)
    snapshot_id, manifest = snapshot_identity(facts)
    return AnomalyContext(facts, row_battery, row_month,
                          (len(unique_batteries), int(row_month.max()) + 1),
                          gaps, operator_changed, snapshot_id, manifest)


def prior_features(grid, window, block_size=512):
    """Prior calendar-month counts (including zeros), medians, and MADs.

    Every window excludes the current month. Absent, negative and nonfinite
    history is ignored without compressing time. Blocked arrays bound memory.
    """
    if grid.ndim != 2 or window < 1 or block_size < 1:
        raise ValueError("Expected 2D grid and positive window/block size")
    n_batteries, n_months = grid.shape
    counts = np.zeros(grid.shape, dtype=np.int32)
    zeros = np.zeros(grid.shape, dtype=np.int32)
    medians = np.full(grid.shape, np.nan)
    mads = np.full(grid.shape, np.nan)
    for start in range(0, n_batteries, block_size):
        stop = min(start + block_size, n_batteries)
        values = grid[start:stop].astype(float, copy=True)
        values[~np.isfinite(values) | (values < 0)] = np.nan
        padded = np.pad(values, ((0, 0), (window, 0)), constant_values=np.nan)
        prior = sliding_window_view(padded, window, axis=1)[:, :n_months, :]
        counts[start:stop] = np.count_nonzero(~np.isnan(prior), axis=-1)
        zeros[start:stop] = np.count_nonzero(prior == 0, axis=-1)
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="All-NaN slice encountered", category=RuntimeWarning)
            med = np.nanmedian(prior, axis=-1)
            mad = np.nanmedian(np.abs(prior - med[..., None]), axis=-1)
        medians[start:stop] = med
        mads[start:stop] = mad
    return counts, zeros, medians, mads


def meets_floor(values, floor):
    """Inclusive materiality floor, tolerating floating-point boundary noise."""
    return (values >= floor) | np.isclose(values, floor, rtol=TOLERANCE, atol=TOLERANCE)


def score_metric(context: AnomalyContext, metric: str, config: AnomalyConfig | None = None):
    """One result per actual reported battery-month for the selected metric."""
    if metric not in METRIC_UNITS:
        raise ValueError(f"Unknown metric: {metric}")
    config = AnomalyConfig() if config is None else config
    floor = config.floors[metric]
    frame = context.frame
    current = frame[metric].to_numpy(dtype=float, na_value=np.nan)
    grid = np.full(context.grid_shape, np.nan)
    coords = (context.row_battery, context.row_month)
    grid[coords] = current
    count_grid, zero_grid, median_grid, mad_grid = prior_features(grid, config.window_months)
    count, zero_count, median, mad = (a[coords] for a in (count_grid, zero_grid, median_grid, mad_grid))
    sufficient = count >= config.min_history
    median = np.where(sufficient, median, np.nan)
    mad = np.where(sufficient, mad, np.nan)
    valid = np.isfinite(current) & (current >= 0)
    eligible = valid & sufficient & np.isfinite(median) & np.isfinite(mad)
    delta = np.where(eligible, current - median, np.nan)
    absolute = np.abs(delta)
    relative = np.full(len(frame), np.nan)
    # A tiny/zero baseline does not support a useful percentage comparison.
    np.divide(delta, median, out=relative, where=eligible & (median >= floor))
    score = np.full(len(frame), np.nan)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        np.divide(MAD_FACTOR * delta, mad, out=score, where=eligible & (mad > 0))
    robust = eligible & (mad > 0) & np.isfinite(score)
    fallback = eligible & (mad == 0)
    evaluated = robust | fallback
    score = np.where(robust, score, np.nan)
    absolute_ok = meets_floor(absolute, floor)
    robust_exceeds = robust & (np.abs(score) > config.score_threshold)
    robust_flag = robust_exceeds & absolute_ok
    changed = fallback & (absolute > 0)
    relative_ok = (median == 0) | meets_floor(absolute, config.zero_mad_relative_floor * median)
    fallback_flag = changed & absolute_ok & relative_ok
    flagged = robust_flag | fallback_flag

    reason = np.full(len(frame), "INSUFFICIENT_HISTORY", dtype=object)
    reason[valid & sufficient & ~evaluated] = "NUMERIC_UNSCORABLE"
    reason[np.isnan(current)] = "MISSING_CURRENT"
    reason[np.isinf(current)] = "NONFINITE_CURRENT"
    reason[np.isfinite(current) & (current < 0)] = "NEGATIVE_CURRENT"
    reason[robust] = "WITHIN_SCORE_THRESHOLD"
    reason[robust_exceeds & ~absolute_ok] = "BELOW_ABSOLUTE_FLOOR"
    reason[robust_flag & (delta > 0)] = "MAD_HIGH"
    reason[robust_flag & (delta < 0)] = "MAD_LOW"
    reason[robust_flag & (current == 0) & (median > 0)] = "MAD_DROP_TO_ZERO"
    reason[fallback] = "ZERO_MAD_UNCHANGED"
    reason[changed & ~absolute_ok] = "ZERO_MAD_BELOW_ABSOLUTE_FLOOR"
    reason[changed & absolute_ok & ~relative_ok] = "ZERO_MAD_BELOW_RELATIVE_FLOOR"
    reason[fallback_flag & (delta > 0)] = "ZERO_MAD_HIGH"
    reason[fallback_flag & (delta < 0)] = "ZERO_MAD_LOW"
    reason[fallback_flag & (current == 0) & (median > 0)] = "ZERO_MAD_DROP_TO_ZERO"
    reason[fallback_flag & (median == 0)] = "ZERO_MEDIAN_POSITIVE"
    reason[fallback_flag & (median == 0) & (zero_count == count)] = "ALL_ZERO_HISTORY_POSITIVE"

    method = np.select([robust, fallback], ["modified_z", "zero_mad_rule"], default="none")
    status = np.select([flagged, evaluated], ["flagged", "unflagged"], default="unscorable")
    flag = pd.array(flagged, dtype="boolean")
    flag[~evaluated] = pd.NA
    direction = np.select([flagged & (delta > 0), flagged & (delta < 0)], ["high", "low"], default="none")
    priority = np.select([robust_flag & (np.abs(score) > config.high_score_threshold), flagged, evaluated],
                         ["high", "review", "none"], default="not_evaluated")

    result = frame[["battery_code", "report_month", "oper_code", *LINEAGE]].copy()
    result = result.assign(
        metric=metric, unit=METRIC_UNITS[metric], observed_value=np.where(np.isfinite(current), current, np.nan),
        window_months=config.window_months, min_history=config.min_history,
        history_count=count, history_zero_count=zero_count, baseline_median=median,
        historical_mad=mad, signed_deviation=delta, absolute_deviation=absolute,
        relative_deviation=relative, absolute_floor=floor, anomaly_score=score,
        score_threshold=config.score_threshold, scoring_method=method, scoring_status=status,
        anomaly_flag=flag, anomaly_direction=direction, reason_code=reason, review_priority=priority,
        previous_gap_months=context.previous_gap_months, operator_changed=context.operator_changed,
        rule_version=RULE_VERSION, config_id=config.config_id, snapshot_id=context.snapshot_id,
    )
    validate_results(result, len(frame))
    return result


def validate_results(result, expected_rows):
    """Internal invariants shared by tests and the full-snapshot runner."""
    if len(result) != expected_rows or result.duplicated(["battery_code", "report_month", "metric"]).any():
        raise ValueError("Result grain or row count mismatch")
    if not result["scoring_status"].isin(["flagged", "unflagged", "unscorable"]).all():
        raise ValueError("Invalid scoring status")
    evaluated = result["scoring_status"].ne("unscorable")
    if not result["anomaly_flag"].notna().eq(evaluated).all():
        raise ValueError("Nullable flag and status disagree")
    if not result["anomaly_flag"].fillna(False).eq(result["scoring_status"].eq("flagged")).all():
        raise ValueError("Flagged status and flag disagree")
    if not result["anomaly_score"].notna().eq(result["scoring_method"].eq("modified_z")).all():
        raise ValueError("Only modified-Z observations may have a score")
    if not result["history_zero_count"].le(result["history_count"]).all():
        raise ValueError("Invalid history zero count")
    if not result["history_count"].le(result["window_months"]).all():
        raise ValueError("History count exceeds calendar window")
    if result["reason_code"].isna().any():
        raise ValueError("Missing reason code")
    numeric = ["observed_value", "baseline_median", "historical_mad", "signed_deviation",
               "absolute_deviation", "relative_deviation", "anomaly_score"]
    if np.isinf(result[numeric].to_numpy(dtype=float)).any():
        raise ValueError("Infinite numerical result")
