"""Render the offline V2 dashboard using only persisted aggregate output files."""
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs"
ASSETS = ROOT / "scripts"
CURRENT_TARGETS = ("engagement_10s", "purchase", "product", "retention")
HISTORICAL_TARGETS = ("product", "retention")
TREND_TABLES = ("metrics", "timeseries", "temporal_accuracy", "effects", "paired", "ablation", "curves")
TREND_COLUMNS = {
    "curves": ("design", "split", "model", "curve", "n", "positives", "predicted", "observed",
               "coverage", "gains", "lift", "x", "value"),
    "timeseries": ("model", "design", "split", "granularity", "date", "n", "actual_count",
                   "expected_count", "actual_rate", "fitted_rate", "first_observation",
                   "last_observation", "partial_week"),
    "temporal_accuracy": ("model", "split", "granularity", "rate_rmse", "weighted_rate_rmse"),
    "effects": ("model", "feature", "contrast", "adjusted_odds_ratio", "adjusted_odds_ratio_10"),
    "paired": ("design", "split", "loss_improvement", "ci_low", "ci_high"),
    "ablation": ("model", "split", "group", "removed", "delta_log_loss", "ci_low", "ci_high"),
}


def read_csv(path):
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing. Run the required profile, build and behavior stages first.")
    try:
        # Keep dates, model labels and population identifiers verbatim.
        df = pd.read_csv(path, keep_default_na=False, na_values=[""])
    except pd.errors.EmptyDataError:
        return []
    return json.loads(df.to_json(orient="records", double_precision=10))


def trend_table(output, target, name):
    rows = read_csv(output / "trends_primary" / f"{target}_{name}.csv")
    columns = TREND_COLUMNS.get(name)
    return [{key: row[key] for key in columns if row[key] is not None} for row in rows] if columns else rows


def purchase_decomposition(outcome_rates):
    result = []
    for target in ("purchase", "product"):
        periods = sorted((row for row in outcome_rates if row["target"] == target and row["month"] != "all"),
                         key=lambda row: row["month"])
        for before in periods:
            for after in periods:
                if before["month"] == after["month"]:
                    continue
                n0, n1 = before["n"], after["n"]
                r0, r1 = before["positives"] / n0, after["positives"] / n1
                volume = (n1 - n0) * (r0 + r1) / 2
                conversion = (r1 - r0) * (n0 + n1) / 2
                change = after["positives"] - before["positives"]
                assert abs(volume + conversion - change) < 1e-8
                result.append({"target": target, "from": before["month"], "to": after["month"],
                               "from_sessions": n0, "to_sessions": n1,
                               "from_rate": r0, "to_rate": r1,
                               "purchase_change": change, "traffic_component": volume,
                               "conversion_component": conversion})
    return result


def report_data(output=OUTPUT):
    # Keep only tables read by product_report.js. Archived outputs remain on disk.
    full = {target: {
        "timeseries": [row for row in read_csv(output / "full_history" / f"{target}_timeseries.csv")
                       if row["granularity"] == "weekly"],
        "segments": read_csv(output / "full_history" / f"{target}_segments.csv"),
    } for target in CURRENT_TARGETS}
    temporal = {target: {"utility": read_csv(output / "temporal_validation" / f"{target}_utility.csv")}
                for target in HISTORICAL_TARGETS}
    trends = {target: {name: trend_table(output, target, name)
                       for name in TREND_TABLES}
              | {"metadata": json.loads((output / "trends_primary" / f"{target}_metadata.json").read_text())}
              for target in CURRENT_TARGETS}
    outcome_rates = read_csv(output / "assessment/outcome_rates.csv")
    trend_index = read_csv(output / "robustness/product_timeseries.csv")
    period_segments = read_csv(output / "assessment/period_segments.csv")
    robustness = {f"{target}_{name}": read_csv(output / "robustness" / f"{target}_{name}.csv")
                  for target in HISTORICAL_TARGETS for name in ("recalibration", "bootstrap")}
    for target in HISTORICAL_TARGETS:
        robustness[f"{target}_segments"] = [row for row in period_segments if row["target"] == target]
    for target in HISTORICAL_TARGETS:
        for period, design, split in (("validation", "november_development", "december_validation"),
                                      ("out_of_time", "pre_january", "january_holdout")):
            rows = [r for r in robustness[f"{target}_segments"] if r["period"] == period and r["dimension"] == "device"]
            focal = next(r for r in trends[target]["metrics"] if r["model"] == "M0" and
                         r["design"] == design and r["split"] == split)
            if (sum(r["n"] for r in rows), sum(r["positives"] for r in rows)) != (focal["n"], focal["positives"]):
                raise ValueError(f"{target} {period} segments do not match current evaluation cohort")
    return {
        'outcome_rates': outcome_rates,
        'period_segments': period_segments,
        'full': full, 'temporal': temporal, 'trends': trends,
        'trend_index': [{"date": row["date"], "interest": row["interest"], "n": row["n"]}
                        for row in trend_index],
        'purchase_decomposition': purchase_decomposition(outcome_rates),
        'daily': read_csv(output / 'data_profile/daily.csv'),
        'overview': read_csv(output / 'data_profile/overview.csv'),
        'session_integrity': read_csv(output / 'data_profile/session_integrity.csv'),
        'calendar_integrity': read_csv(output / 'data_profile/calendar_integrity.csv'),
        'cart_coverage': read_csv(output / 'assessment/cart_coverage.csv'),
        'robustness': robustness,
        'models': {target: {"metrics": [row for row in read_csv(output / "models" / f"{target}_metrics.csv")
                                        if row["period"] == "out_of_time" and row["model"] in ("behavioral", "boosting")]}
                   for target in HISTORICAL_TARGETS},
        **{name: read_csv(output / "assessment" / f"{name}.csv") for name in
           ("source_verification", "ordered_funnel", "return_curve", "experiment_size", "measurement_validity")},
    }


def main():
    data = json.dumps(report_data(), separators=(",", ":"), ensure_ascii=False).replace("<", "\\u003c")
    html = (ASSETS / "product_template.html").read_text()
    html = html.replace("/* V2_STYLE */", (ASSETS / "style.css").read_text())
    html = html.replace("/* REPORT */", (ASSETS / "product_report.js").read_text())
    html = html.replace("/* DATA */", data)
    tmp = OUTPUT / "report.tmp"
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(OUTPUT / "report.html")


if __name__ == "__main__":
    main()
