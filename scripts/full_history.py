"""Publish retrospective full-history fits and independent pre-January validation.

Only aggregate predictions leave memory. Frozen benchmark and selection files are
never written by this module.
"""
import json
import platform

import numpy as np
import pandas as pd
import sklearn

from modeling import (LOGISTIC, ROOT, TASK_MODELS, fit_model, load_dataset,
                      partitions, predict_proba, specifications)
from evaluation import aggregates, evaluate, ranking

FULL = ROOT / "outputs/full_history"
TEMPORAL = ROOT / "outputs/temporal_validation"


def publish(target):
    frame = load_dataset(target)
    split = partitions(frame)
    spec_name = TASK_MODELS[target]
    spec = specifications(target, split["train"])[spec_name]
    full_id = f"{target}:full_history:logistic:{spec_name}"
    temporal_id = f"{target}:pre_january:logistic:{spec_name}"
    full_model = fit_model(frame, spec)
    full_p = predict_proba(full_model, frame)
    full_metrics, calibration = evaluate(frame, full_p, frame.y.mean(), diagnostics=True)
    full_rows = aggregates(frame, full_p, target, full_id, "full_history")
    assert len(frame) == sum(r["n"] for r in full_rows if r["granularity"] == "daily")
    assert np.isclose(full_p.sum(), sum(r["expected_count"] for r in full_rows if r["granularity"] == "daily"))

    train, holdout = split["refit"], split["out_of_time"]
    if train.mature_time.max() >= holdout.index_time.min():
        raise ValueError(f"{target}: pre-January labels overlap holdout")
    temporal_model = fit_model(train, spec)
    temporal_rows, temporal_metrics, utility = [], [], []
    for name, population in (("historical_fit", train), ("january_holdout", holdout)):
        scores = predict_proba(temporal_model, population)
        temporal_rows += aggregates(population, scores, target, temporal_id, name)
        metrics, _ = evaluate(population, scores, train.y.mean(), diagnostics=True)
        temporal_metrics.append(dict(target=target, model_id=temporal_id, split=name, **metrics))
        if name == "january_holdout" and target in ("product", "retention"):
            for rule, rule_score in (("Logistic Regression", scores),
                                     ("Random selection", np.zeros(len(population))),
                                     ("More page views", population.views.to_numpy())):
                for coverage, captured in zip((.05, .1, .2, .5),
                                              ranking(population.y.to_numpy(), rule_score, (.05, .1, .2, .5))):
                    utility.append(dict(target=target, model_id=temporal_id, split=name,
                                        rule=rule, coverage=coverage, n=len(population),
                                        positives=int(population.y.sum()), expected_positives=captured,
                                        gains=captured/population.y.sum(),
                                        precision=captured/(coverage*len(population))))
    assert not any(r["split"] == "historical_fit" and r["last_observation"] >= "2021-01-01"
                   for r in temporal_rows)
    assert not any(r["split"] == "january_holdout" and r["first_observation"] < "2021-01-01"
                   for r in temporal_rows)

    FULL.mkdir(parents=True, exist_ok=True)
    TEMPORAL.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(full_rows).to_csv(FULL / f"{target}_timeseries.csv", index=False, float_format="%.12g")
    pd.DataFrame([dict(target=target, model_id=full_id, split="full_history", **full_metrics)]).to_csv(
        FULL / f"{target}_metrics.csv", index=False, float_format="%.12g")
    pd.DataFrame([dict(target=target, model_id=full_id, **effect) for effect in full_model["effects"]]).to_csv(
        FULL / f"{target}_effects.csv", index=False, float_format="%.12g")
    pd.DataFrame([dict(target=target, model_id=full_id, **row) for row in calibration["calibration"]]).to_csv(
        FULL / f"{target}_calibration.csv", index=False, float_format="%.12g")
    pd.DataFrame(temporal_rows).to_csv(TEMPORAL / f"{target}_timeseries.csv", index=False, float_format="%.12g")
    pd.DataFrame(temporal_metrics).to_csv(TEMPORAL / f"{target}_metrics.csv", index=False, float_format="%.12g")
    pd.DataFrame(utility, columns=["target", "model_id", "split", "rule", "coverage", "n", "positives",
                                   "expected_positives", "gains", "precision"]).to_csv(
        TEMPORAL / f"{target}_utility.csv", index=False, float_format="%.12g")
    metadata = dict(target=target, specification_name=spec_name, specification=spec,
                    hyperparameters=LOGISTIC, full_model_id=full_id,
                    runtime=dict(python=platform.python_version(), numpy=np.__version__,
                                 pandas=pd.__version__, scikit_learn=sklearn.__version__),
                    full_fit_n=len(frame), full_positives=int(frame.y.sum()),
                    full_first=str(frame.index_time.min()), full_last=str(frame.index_time.max()),
                    temporal_model_id=temporal_id, pre_january_fit_n=len(train),
                    pre_january_fit_positives=int(train.y.sum()),
                    pre_january_fit_first=str(train.index_time.min()),
                    pre_january_fit_last=str(train.index_time.max()),
                    pre_january_labels_through=str(train.mature_time.max()),
                    holdout_n=len(holdout), holdout_positives=int(holdout.y.sum()),
                    holdout_first=str(holdout.index_time.min()), holdout_last=str(holdout.index_time.max()),
                    note="Retrospective full-history fit is in-sample; January predictions use only the separate pre-January model.")
    (FULL / f"{target}_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    features = list(dict.fromkeys(spec["counts"] + spec["flags"]))
    correlations = frame[features].astype(float).corr(method="spearman")
    pd.DataFrame([dict(target=target, a=a, b=b, spearman=correlations.loc[a, b], n=len(frame[[a, b]].dropna()))
                  for a in features for b in features]).to_csv(FULL / f"{target}_correlations.csv", index=False)
    print(target, "full", len(frame), int(frame.y.sum()), "pre-January", len(train), "holdout", len(holdout), flush=True)


if __name__ == "__main__":
    for task in TASK_MODELS:
        publish(task)
