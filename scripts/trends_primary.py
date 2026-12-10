"""Matched primary Logistic Regression comparison with lagged Google Trends."""
import argparse
import json

import numpy as np
import pandas as pd

from modeling import LOGISTIC, ROOT, TASK_MODELS, fit_model, load_dataset, partitions, predict_proba, remove_group, specifications
from evaluation import aggregates, evaluate, paired, rate_metrics
from external_context import add_context, load_trends

OUT = ROOT / "outputs/trends_primary"
TREND = "google_merch_interest_lag1"


def groups_for(spec):
    groups = {"User history": ["prior_number", "first_marker"],
              "Behavioral event counts": ["views", "products", "scrolls", "searches", "promos"],
              "Duration or timing": ["span_seconds", "elapsed_seconds", "timed_seconds"],
              "Purchase indicator": ["bought"], "Device": ["device"],
              "Geography": ["continent"], "Acquisition": ["medium"],
              "Temporal context": ["weekday", "hour_block"],
              "Google Trends": [TREND],
              "Measurement flags": ["any_timing_missing", "all_timing_missing"]}
    available = set(spec["context"] + spec["counts"] + spec["flags"] + spec["external"])
    return {name: sorted(set(features) & available) for name, features in groups.items() if set(features) & available}


def run(target, trend_source=ROOT / "inputs/google_trend.csv"):
    trend = load_trends(trend_source)
    if trend is None:
        raise FileNotFoundError(trend_source)
    complete = load_dataset(target)
    data = add_context(complete, trend).dropna(subset=[TREND]).copy()
    split = partitions(data)
    primary = specifications(target, split["train"])[TASK_MODELS[target]]
    # M0/M2 name this matched comparison; legacy_M2 names an older entry-task
    # feature specification and remains unchanged in published metadata.
    specs = {"M0": primary, "M2": {**primary, "external": [TREND]}}
    all_series, all_metrics, all_effects, all_temporal, all_curves, comparisons, ablations = [], [], [], [], [], [], []
    probabilities = {}
    for design, train, evaluations in (
        ("full_history", data, (("full_history", data),)),
        ("november_development", split["train"], (("december_validation", split["validation"]),)),
        ("pre_january", split["refit"], (("historical_fit", split["refit"]),
                                        ("january_holdout", split["out_of_time"])))):
        if design != "full_history" and any(train.mature_time.max() >= part.index_time.min()
                                               for name, part in evaluations if name in ("december_validation", "january_holdout")):
            raise ValueError("Training labels cross evaluation cutoff")
        for model, spec in specs.items():
            fitted = fit_model(train, spec)
            model_id = f"{target}:matched_lag1:{design}:{model}"
            for name, population in evaluations:
                p = predict_proba(fitted, population)
                probabilities[(design, name, model)] = p
                metrics, curves = evaluate(population, p, train.y.mean(), diagnostics=True)
                for curve, points in curves.items():
                    all_curves.extend(dict(target=target, design=design, split=name, model=model,
                                           model_id=model_id, curve=curve, **point) for point in points)
                all_metrics.append(dict(target=target, design=design, split=name, model=model,
                                        model_id=model_id, train_n=len(train),
                                        train_positives=int(train.y.sum()), **metrics))
                rows = aggregates(population, p, target, model_id, name)
                all_series.extend(dict(model=model, design=design, **r) for r in rows)
                all_temporal.extend(rate_metrics(rows, target, model, name))
            if design == "full_history":
                for effect in fitted["effects"]:
                    row = dict(target=target, model=model, model_id=model_id, **effect)
                    if effect["feature"] == TREND:
                        index = list(fitted["feature_names"]).index("numeric__" + TREND)
                        coefficient = float(fitted["estimator"].coef_[0, index])
                        row.update(standardized_coefficient=coefficient,
                                   adjusted_odds_ratio_10=np.exp(10*coefficient/effect["training_scale"]),
                                   contrast="10 index points higher")
                    all_effects.append(row)
    for design, name, population in (("november_development", "december_validation", split["validation"]),
                                      ("pre_january", "january_holdout", split["out_of_time"])):
        comparison = paired(population, probabilities[(design, name, "M0")],
                            probabilities[(design, name, "M2")])
        comparisons.append(dict(target=target, design=design, split=name, **comparison))
    full_spec = specs["M2"]
    full_fit = fit_model(split["train"], full_spec)
    full_p = predict_proba(full_fit, split["validation"])
    full_loss = evaluate(split["validation"], full_p, split["train"].y.mean())[0]["log_loss"]
    for group, fields in groups_for(full_spec).items():
        reduced = fit_model(split["train"], remove_group(full_spec, fields))
        reduced_p = predict_proba(reduced, split["validation"])
        reduced_loss = evaluate(split["validation"], reduced_p, split["train"].y.mean())[0]["log_loss"]
        interval = paired(split["validation"], reduced_p, full_p)
        ablations.append(dict(target=target, model="M2", split="december_validation", group=group,
                              removed=json.dumps(fields), n=len(split["validation"]),
                              full_log_loss=full_loss, reduced_log_loss=reduced_loss,
                              delta_log_loss=reduced_loss-full_loss,
                              ci_low=interval["ci_low"], ci_high=interval["ci_high"]))
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in (("metrics", all_metrics), ("timeseries", all_series), ("temporal_accuracy", all_temporal),
                       ("curves", all_curves),
                       ("effects", all_effects), ("paired", comparisons), ("ablation", ablations)):
        pd.DataFrame(rows).to_csv(OUT / f"{target}_{name}.csv", index=False, float_format="%.12g")
    metadata = dict(target=target, primary_specification=TASK_MODELS[target], specifications=specs,
                    hyperparameters=LOGISTIC, trend_feature=TREND, trend_range=[str(trend.index.min().date()), str(trend.index.max().date())],
                    full_eligible_n=len(complete), matched_n=len(data), excluded_n=len(complete)-len(data),
                    excluded_dates=complete.loc[~complete.index.isin(data.index), "index_time"].dt.date.astype(str).value_counts().to_dict(),
                    populations={key: dict(n=len(value), positives=int(value.y.sum())) for key, value in split.items()},
                    note="Retrospective normalized Trends values do not establish point-in-time availability.")
    (OUT / f"{target}_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(target, "matched", len(data), "excluded", len(complete)-len(data), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trends", default=ROOT / "inputs/google_trend.csv")
    args = parser.parse_args()
    for task in TASK_MODELS:
        run(task, args.trends)
