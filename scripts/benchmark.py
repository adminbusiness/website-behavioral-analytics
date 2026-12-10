"""Historical benchmark experiments and frozen selection records."""
import argparse
import json
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

# Re-export the established notebook and test interface while keeping one implementation.
from modeling import (ROOT, CONTEXT, COUNTS, TASKS, TARGETS, DIAGNOSTICS,
                      LOGISTIC, BOOSTING, ALLOWED,
                      load_dataset, partitions, model_spec, specifications,
                      preprocessing_inputs, encode_features, fit_model, predict_proba,
                      fit_predict)
from evaluation import (CURVE_POINTS, individual_loss, ranking, calibration_fit,
                        evaluate, clustered_mean_interval, paired, support, label_support)

OUT = ROOT / "outputs/models"
RESULT_TABLES = ("metrics", "curves", "slices", "effects", "challenges", "utility", "support", "variation")
TOLERANCE = 0.0005

def aggregate_subset(test, predictions, train, keys, records):
    weeks = test.index_time.dt.to_period("W-SUN").dt.start_time
    seen = test.cookie_key.isin(train.cookie_key)
    groups = [("week", week.date(), weeks.eq(week)) for week in sorted(weeks.unique())]
    groups += [("device", device, test.device.eq(device)) for device in ["desktop", "mobile", "tablet"]]
    groups += [("cookie", "seen", seen), ("cookie", "unseen", ~seen)]
    for dimension, segment, mask in groups:
        if mask.any():
            stats, _ = evaluate(test.loc[mask], predictions[mask.to_numpy()], train.y.mean())
            records["slices"].append(dict(**keys, dimension=dimension, segment=segment, **stats))


def comparisons(target):
    if target in DIAGNOSTICS:
        return [("information", "legacy_M0", "legacy_M1"), ("information", "legacy_M1", "legacy_M2"),
                ("information", "legacy_M0", "legacy_M2")]
    return [
        ("information", "baseline", "context"), ("information", "context", "history"),
        ("information", "history", "behavioral"), ("specification", "behavioral_raw", "behavioral"),
        ("specification", "behavioral", "boosting"),
        ("measurement", "behavioral", "first_marker"), ("measurement", "behavioral", "reported_timing"),
        ("measurement", "no_medium", "behavioral"),
    ]


def populations(metrics):
    columns = ["period", "fit_period", "fit_n", "fit_positives", "fit_first", "fit_last",
               "fit_label_through", "n", "cookies", "positives", "negatives", "prevalence"]
    return metrics[columns].drop_duplicates(ignore_index=True)


def load_results(target, directory=OUT):
    """Load aggregate tables, selection and fit windows without fitting models."""
    selection = directory / f"{target}_selection.json"
    if not selection.is_file():
        raise FileNotFoundError(f"{selection} is missing. Run python scripts/run.py models --target {target}.")
    results = {"selection": json.loads(selection.read_text())}
    for name in RESULT_TABLES:
        path = directory / f"{target}_{name}.csv"
        if not path.is_file():
            raise FileNotFoundError(f"{path} is missing. Run python scripts/run.py models --target {target}.")
        try:
            results[name] = pd.read_csv(path, keep_default_na=False, na_values=[""])
        except pd.errors.EmptyDataError:
            results[name] = pd.DataFrame()
    results["populations"] = populations(results["metrics"])
    return results


def save_results(target, results, directory=OUT):
    directory.mkdir(parents=True, exist_ok=True)
    for name in RESULT_TABLES:
        tmp = directory / f"{target}_{name}.tmp"
        results[name].to_csv(tmp, index=False, float_format="%.10g")
        tmp.replace(directory / f"{target}_{name}.csv")
    path = directory / f"{target}_selection.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(results["selection"], indent=2) + "\n")
    tmp.replace(path)


@threadpool_limits.wrap(limits=2)
def run_analysis(target, data):
    """Fit one target and return aggregate tables (no cookie-level predictions)."""
    splits = partitions(data)
    if any(part.empty for part in splits.values()):
        raise ValueError(f"{target}: each fit and evaluation window needs eligible observations.")
    specs = specifications(target, splits["train"])
    legacy_task = target in DIAGNOSTICS
    records = {name: [] for name in RESULT_TABLES}
    records["support"] = list(label_support(data))
    for feature in COUNTS + (["elapsed_seconds"] if target == "product" else []):
        values = splits["train"][feature]
        records["variation"].append(dict(feature=feature, unique=values.nunique(),
            modal_share=values.value_counts(normalize=True).max(),
            included=feature in specs.get("behavioral", specs.get("legacy_M2"))["counts"]))
    for period, fit_period in [("validation", "train"), ("out_of_time", "refit")]:
        train, test = splits[fit_period], splits[period]
        if train.mature_time.max() >= test.index_time.min():
            raise ValueError(f"{target}: fit outcomes overlap {period}")
        baseline = train.y.mean()
        candidates = list(specs)
        if period == "out_of_time" and not legacy_task:
            shortlist = {"baseline", winner, "behavioral", "history"}
            candidates = [m for m in specs if m in shortlist]
        probabilities, losses = {}, {}
        # The November training probabilities and December probabilities share a fitted model.
        combined = pd.concat([train, test]) if period == "validation" else test
        for model in candidates:
            print(target, period, model, flush=True)
            probs, effects = fit_predict(train, combined, specs[model])
            probabilities[model] = probs[-len(test):]
            periods = [(period, test, probabilities[model])]
            if period == "validation":
                periods.insert(0, ("in_sample", train, probs[:len(train)]))
            window = dict(fit_period=fit_period, fit_n=len(train), fit_positives=int(train.y.sum()),
                          fit_first=train.index_time.min(), fit_last=train.index_time.max(),
                          fit_label_through=train.mature_time.max())
            for eval_period, sample, p in periods:
                keys = dict(target=target, model=model, period=eval_period, population="all")
                stats, curves = evaluate(sample, p, baseline, diagnostics=True)
                records["metrics"].append(dict(**keys, **window, **stats))
                for curve, points in curves.items():
                    records["curves"].extend(dict(**keys, curve=curve, **point) for point in points)
                records["effects"].extend(dict(**keys, **effect) for effect in effects)
                aggregate_subset(sample, p, train, keys, records)
                if eval_period == period:
                    losses[model] = stats["log_loss"]
            if period == "out_of_time" and model == winner:
                coverage = [.05, .1, .2, .5]
                scores = {"model": probabilities[model], "random": np.zeros(len(test)),
                          "more page views": test.views.to_numpy()}
                if target == "product":
                    scores["longer to first product"] = test.elapsed_seconds.to_numpy()
                for rule, score in scores.items():
                    for c, k in zip(coverage, ranking(test.y.to_numpy(), score, coverage)):
                        records["utility"].append(dict(target=target, model=model, period=period,
                            population="all", rule=rule, coverage=c, n=len(test), positives=int(test.y.sum()),
                            expected_positives=k, precision=k/(c*len(test)), gains=k/test.y.sum()))
        if period == "validation":
            cutoff = min(losses.values()) + TOLERANCE
            winner = next(model for model in candidates if losses[model] <= cutoff)
            selection = dict(target=target, selected=winner, criterion="December log loss",
                             tolerance=TOLERANCE, december_log_loss=losses, specifications=specs)
        planned = comparisons(target)
        base = "legacy_M0" if legacy_task else "baseline"
        planned += [("selection", base, winner)]
        for category, reference, model in dict.fromkeys(planned):
            if model != reference and {model, reference} <= probabilities.keys():
                records["challenges"].append(dict(target=target, period=period, population="all",
                    category=category, reference=reference, model=model,
                    **paired(test, probabilities[reference], probabilities[model])))
    results = {name: pd.DataFrame(rows) for name, rows in records.items()}
    return {**results, "selection": selection, "populations": populations(results["metrics"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=TARGETS, action="append")
    args = parser.parse_args()
    for target in args.target or TARGETS:
        save_results(target, run_analysis(target, load_dataset(target)))


if __name__ == "__main__":
    main()
