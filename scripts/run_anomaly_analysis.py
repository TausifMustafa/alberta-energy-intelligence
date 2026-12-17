"""Evaluate the frozen Day 12 rules; write private, verified local artifacts."""

import argparse
import hashlib
import json
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from alberta_energy.anomaly import (
    MAD_FACTOR,
    RULE_VERSION,
    AnomalyConfig,
    build_context,
    meets_floor,
    score_metric,
)
from alberta_energy.statistical_data import METRIC_UNITS

# Independent dated expectations from the executed exploratory notebook.
# Columns: history-eligible, positive MAD, zero MAD, raw >3.5, >5, >7.
EDA_EXPECTED = {
    "oil_prod_m3": (144001, 127399, 16602, 10110, 5540, 3021),
    "gas_prod_1000_m3": (144001, 122539, 21462, 14435, 8879, 5656),
    "gas_flared_1000_m3": (144001, 24240, 119761, 3180, 2161, 1517),
    "gas_vented_1000_m3": (144001, 55229, 88772, 6133, 4142, 2784),
}
PERIODS = {
    "full_snapshot": (None, None),
    "calibration": ("2024-07-01", "2025-12-01"),
    "evaluation": ("2026-01-01", "2026-08-01"),
}
THRESHOLDS = (3.5, 5.0, 7.0)


def period_rows(result, period):
    start, end = PERIODS[period]
    if start is None:
        return result
    return result.loc[result["report_month"].between(pd.Timestamp(start), pd.Timestamp(end))]


def check_eda(result, metric):
    cal = period_rows(result, "calibration")
    robust = cal["scoring_method"].eq("modified_z")
    fallback = cal["scoring_method"].eq("zero_mad_rule")
    score = cal["anomaly_score"].abs()
    actual = (int((robust | fallback).sum()), int(robust.sum()), int(fallback.sum()),
              *(int(score.gt(t).sum()) for t in THRESHOLDS))
    if len(cal) != 151487 or actual != EDA_EXPECTED[metric]:
        raise ValueError(f"EDA reconciliation failed for {metric}: {actual}; expected {EDA_EXPECTED[metric]}")
    return actual


def pct(numerator, denominator):
    return 100 * numerator / denominator if denominator else np.nan


def summarize(result, metric, config):
    summary, sensitivity, reasons = [], [], []
    for period in PERIODS:
        subset = period_rows(result, period)
        robust = subset["scoring_method"].eq("modified_z")
        fallback = subset["scoring_method"].eq("zero_mad_rule")
        flagged = subset["anomaly_flag"].fillna(False)
        evaluated = int((robust | fallback).sum())
        n_robust, n_fallback = int(robust.sum()), int(fallback.sum())
        n_mad_flags = int((robust & flagged).sum())
        n_fallback_flags = int((fallback & flagged).sum())
        n_flags = int(flagged.sum())
        row = {"period": period, "metric": metric, "reported": len(subset),
               "eligible": evaluated, "unscorable": len(subset) - evaluated,
               "modified_z_eligible": n_robust, "zero_mad_eligible": n_fallback,
               "modified_z_flags": n_mad_flags, "zero_mad_flags": n_fallback_flags,
               "flags": n_flags, "unflagged": evaluated - n_flags,
               "flag_rate_pct_eligible": pct(n_flags, evaluated),
               "eligibility_pct_reported": pct(evaluated, len(subset)),
               "high_priority": int(subset["review_priority"].eq("high").sum())}
        if n_mad_flags + n_fallback_flags != n_flags:
            raise ValueError("Method flag counts do not reconcile")
        summary.append(row)
        score = subset["anomaly_score"].abs()
        material = meets_floor(subset["absolute_deviation"].to_numpy(dtype=float), config.floors[metric])
        for threshold in THRESHOLDS:
            raw = int((robust & score.gt(threshold)).sum())
            mad_flags = int((robust & score.gt(threshold) & material).sum())
            combined = mad_flags + n_fallback_flags
            if threshold == config.score_threshold and combined != n_flags:
                raise ValueError("Frozen threshold sensitivity does not reconcile")
            sensitivity.append({"period": period, "metric": metric, "threshold": threshold,
                                "score_eligible": n_robust, "raw_score_exceedances": raw,
                                "raw_score_exceedance_pct": pct(raw, n_robust),
                                "material_mad_flags": mad_flags,
                                "material_mad_flag_pct": pct(mad_flags, n_robust),
                                "fallback_flags_fixed": n_fallback_flags,
                                "all_rule_eligible": evaluated, "combined_flags": combined,
                                "combined_flag_pct_eligible": pct(combined, evaluated)})
        grouped = subset.groupby(["scoring_status", "reason_code"], dropna=False).size()
        for (status, reason), count in grouped.items():
            reasons.append({"period": period, "metric": metric, "status": status,
                            "reason": reason, "count": int(count)})
    return summary, sensitivity, reasons


def select_cases(result):
    """A deterministic middle-magnitude case from each available category."""
    evaluation = period_rows(result, "evaluation")
    flagged = evaluation["scoring_status"].eq("flagged")
    masks = {
        "ordinary_scored": evaluation["scoring_status"].eq("unflagged") & evaluation["scoring_method"].eq("modified_z"),
        "ordinary_zero_mad": evaluation["scoring_status"].eq("unflagged") & evaluation["scoring_method"].eq("zero_mad_rule"),
        "modified_z_flag": flagged & evaluation["scoring_method"].eq("modified_z"),
        "zero_mad_flag": flagged & evaluation["scoring_method"].eq("zero_mad_rule"),
        "unscorable": evaluation["scoring_status"].eq("unscorable"),
    }
    rows = []
    for label, mask in masks.items():
        candidates = evaluation.loc[mask].sort_values(["absolute_deviation", "battery_code", "report_month"])
        if not candidates.empty:
            rows.append(candidates.iloc[[len(candidates) // 2]].assign(case_type=label))
    return pd.concat(rows, ignore_index=True) if rows else result.iloc[0:0].assign(case_type="")


def audit_case(case, facts, config):
    """Independently recalculate one case with a direct calendar history slice."""
    month = pd.Timestamp(case.report_month)
    earliest = month - pd.DateOffset(months=config.window_months)
    subset = facts.loc[facts["battery_code"].eq(case.battery_code)]
    history = subset.loc[subset["report_month"].ge(earliest) & subset["report_month"].lt(month), case.metric]
    values = history.to_numpy(dtype=float)
    values = values[np.isfinite(values) & (values >= 0)]
    observed = subset.loc[subset["report_month"].eq(month), case.metric]
    if len(observed) != 1:
        raise ValueError("Case source observation missing or duplicated")
    current = float(observed.iloc[0])
    if len(values) != case.history_count or int((values == 0).sum()) != case.history_zero_count:
        raise ValueError("Case history counts differ")
    if np.isfinite(current) and not np.isclose(current, case.observed_value):
        raise ValueError("Case observed value differs")
    valid = np.isfinite(current) and current >= 0
    if len(values) < config.min_history:
        if pd.notna(case.baseline_median) or pd.notna(case.historical_mad) or pd.notna(case.anomaly_flag):
            raise ValueError("Insufficient history case was evaluated")
        return
    med = float(np.median(values))
    mad = float(np.median(np.abs(values - med)))
    if not np.isclose(med, case.baseline_median) or not np.isclose(mad, case.historical_mad):
        raise ValueError("Case direct baseline or MAD differs")
    if not valid:
        if pd.notna(case.anomaly_flag):
            raise ValueError("Invalid current was evaluated")
        return
    deviation = abs(current - med)
    floor = config.floors[case.metric]
    material = bool(meets_floor(deviation, floor))
    if mad > 0:
        score = MAD_FACTOR * (current - med) / mad
        expected = abs(score) > config.score_threshold and material
        if not np.isclose(score, case.anomaly_score):
            raise ValueError("Case direct score differs")
    else:
        expected = deviation > 0 and material and (med == 0 or bool(meets_floor(deviation, config.zero_mad_relative_floor * med)))
        if pd.notna(case.anomaly_score):
            raise ValueError("Fallback case has invented score")
    if pd.isna(case.anomaly_flag) or bool(case.anomaly_flag) != expected:
        raise ValueError("Case direct rule result differs")


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def verify_export(path, result):
    """Roundtrip identities and nullable flags without coercing leading zeros."""
    columns = ["battery_code", "report_month", "metric", "anomaly_flag"]
    persisted = pd.read_csv(path, usecols=columns, dtype=str, keep_default_na=False)[columns]
    expected = result[columns].copy()
    expected["report_month"] = expected["report_month"].dt.strftime("%Y-%m-%d")
    expected["anomaly_flag"] = expected["anomaly_flag"].map({True: "True", False: "False"}).fillna("")
    if not np.array_equal(persisted.to_numpy(dtype=str), expected.to_numpy(dtype=str)):
        raise ValueError(f"Export identity/flag roundtrip failed: {path.name}")


def run_analysis(frame, output, config, *, enforce_dated_eda=True):
    """Write only in an empty new destination, publishing after all checks."""
    context = build_context(frame)
    output = Path(output)
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}; choose another local --output directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    summaries, sensitivities, reasons, cases, files = [], [], [], [], []
    with tempfile.TemporaryDirectory(prefix=".anomaly-build-", dir=output.parent) as directory:
        stage = Path(directory) / "results"
        stage.mkdir()
        checks_passed = 0
        for metric in METRIC_UNITS:
            print(f"Scoring {metric}...", flush=True)
            result = score_metric(context, metric, config)
            if enforce_dated_eda:
                check_eda(result, metric)
            summary, sensitivity, reason = summarize(result, metric, config)
            summaries.extend(summary)
            sensitivities.extend(sensitivity)
            reasons.extend(reason)
            examples = select_cases(result)
            for case in examples.itertuples(index=False):
                audit_case(case, context.frame, config)
                checks_passed += 1
            cases.append(examples)
            path = stage / f"{metric}.csv.gz"
            result.to_csv(path, index=False, date_format="%Y-%m-%d", float_format="%.17g",
                          compression={"method": "gzip", "compresslevel": 5, "mtime": 0})
            verify_export(path, result)
            files.append({"metric": metric, "file": path.name, "rows": len(result), "sha256": file_sha256(path)})
            print(f"  {len(result):,} rows; export roundtrip passed; {len(examples)} cases audited.", flush=True)
        if sum(item["rows"] for item in files) != len(frame) * len(METRIC_UNITS):
            raise ValueError("Combined output row count mismatch")
        summary = pd.DataFrame(summaries)
        sensitivity = pd.DataFrame(sensitivities)
        reason_table = pd.DataFrame(reasons)
        case_table = pd.concat(cases, ignore_index=True)
        summary.to_csv(stage / "summary.csv", index=False)
        sensitivity.to_csv(stage / "sensitivity.csv", index=False)
        reason_table.to_csv(stage / "reason_counts.csv", index=False)
        case_table.to_csv(stage / "private_cases.csv", index=False, date_format="%Y-%m-%d", float_format="%.17g")
        run_manifest = {"rule_version": RULE_VERSION, "config_id": config.config_id,
                        "snapshot_id": context.snapshot_id, "config": asdict(config),
                        "source_months": context.manifest, "metric_exports": files,
                        "case_audits_passed": checks_passed, "dated_eda_reconciled": enforce_dated_eda}
        (stage / "run_manifest.json").write_text(json.dumps(run_manifest, indent=2) + "\n", encoding="utf-8")
        report = ["ST60 anomaly analysis - Day 12", f"Snapshot: {context.snapshot_id}",
                  f"Configuration: {config.config_id}", f"Rule version: {RULE_VERSION}",
                  f"Result rows: {sum(item['rows'] for item in files):,}",
                  f"EDA raw-score reconciliation: {'4/4 metrics passed' if enforce_dated_eda else 'not requested'}",
                  f"Export grain/flag roundtrip: {len(files)}/{len(METRIC_UNITS)} passed",
                  f"Direct case baseline/score/flag audits passed: {checks_passed}",
                  "Parameters: " + json.dumps(asdict(config)),
                  "\nScoring summary (flag rates use all evaluated observations)\n" + summary.to_string(index=False, float_format=lambda x: f"{x:.4f}"),
                  "\nThreshold sensitivity (fallback flags held fixed; no accuracy claims)\n" + sensitivity.loc[sensitivity["period"].ne("full_snapshot")].to_string(index=False, float_format=lambda x: f"{x:.4f}"),
                  "\nReason counts (evaluation period only)\n" + reason_table.loc[reason_table["period"].eq("evaluation")].to_string(index=False),
                  "\nPrivate representative cases are in private_cases.csv; never publish without approval."]
        (stage / "anomaly_summary.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
        if output.exists():
            raise FileExistsError(f"Output appeared during build: {output}")
        stage.rename(output)
    print(f"PASS: {len(frame) * len(METRIC_UNITS):,} result rows; {checks_passed} private case audits.")
    print("Local aggregate report:", output / "anomaly_summary.txt")
    return run_manifest


def main():
    from alberta_energy.pipeline import connect_database
    from alberta_energy.statistical_data import read_statistical_snapshot

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "processed" / "statistics" / "anomaly_v1")
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / "data" / "processed").resolve()):
        parser.error("Output must be inside Git-ignored data/processed/")
    if output.exists():
        parser.error("Output already exists. Choose a new --output path inside data/processed/.")
    config = AnomalyConfig()
    with connect_database() as connection:
        frame = read_statistical_snapshot(connection)
    months = frame["report_month"]
    actual = (len(frame), frame["battery_code"].nunique(), months.nunique(),
              months.min().strftime("%Y-%m"), months.max().strftime("%Y-%m"))
    expected = (371244, 13104, 44, "2023-01", "2026-08")
    if actual != expected:
        raise ValueError(f"Snapshot differs from dated EDA baseline: {actual}")
    print("Verified input snapshot:", actual)
    run_analysis(frame, output, config)


if __name__ == "__main__":
    main()
