"""Shared landmark populations, feature specifications and fitted estimators."""
from copy import deepcopy
from pathlib import Path
import warnings

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "data" / "analytical"
DEC = pd.Timestamp("2020-12-01")
JAN = pd.Timestamp("2021-01-01")
CONTEXT = ["device", "medium", "continent", "weekday", "hour_block"]
COUNTS = ["views", "products", "scrolls", "searches", "promos"]
TASKS = {
    "product": dict(label="Product-view purchase", unit="Session", landmark="Complete first product-view timestamp group",
        eligibility="Interior session with a product view and no purchase through the landmark.",
        outcome="A purchase strictly after the landmark within the same session.",
        guidance="Only events through the first product view supply predictors."),
    "retention": dict(label="Seven-day retention", unit="Cookie", landmark="End of first observed session",
        eligibility="First observed session with seven days of follow-up and unambiguous next-session timing.",
        outcome="The next session starts strictly after the index session ends and within seven days.",
        guidance="A prospective use would require an operational session-close rule and fresh validation."),
    "purchase": dict(label="Entry purchase", unit="Session", landmark="Complete entry timestamp group",
        eligibility="Interior session with no purchase through entry.",
        outcome="A purchase strictly after entry within the same session.",
        guidance="Early purchase benchmark for the eligible entry population."),
    "engagement": dict(label="Continued browsing", unit="Session", landmark="Complete entry timestamp group",
        eligibility="Interior session.",
        outcome="A page view strictly after entry within the same session.",
        guidance="Measurement diagnostic sensitive to rapid repeat events."),
    "engagement_10s": dict(label="Browsing after 10 seconds", unit="Session", landmark="Complete entry timestamp group",
        eligibility="Interior session.",
        outcome="A page view strictly more than 10 seconds after entry within the same session.",
        guidance="Preferred provisional proxy because it is less sensitive to rapid repeat events. Genuine engagement remains unvalidated."),
}
TARGETS = tuple(TASKS)
DIAGNOSTICS = {"purchase", "engagement", "engagement_10s"}
LOGISTIC = dict(C=1., solver="lbfgs", max_iter=600, tol=1e-6)
BOOSTING = dict(n_estimators=180, max_depth=3, learning_rate=.055, min_child_weight=20,
                reg_lambda=5, tree_method="hist", n_jobs=2, random_state=17, eval_metric="logloss")
# Published primary specification names. "legacy_M2" is the original entry-outcome
# feature set; the separate matched Trends analysis calls its augmented model "M2".
TASK_MODELS = {
    "engagement_10s": "legacy_M2",  # Entry context, counts, reported timing and visit history.
    "purchase": "legacy_M2",        # Same entry features, with a different outcome.
    "product": "behavioral",        # Product-landmark behavior and prior visit number.
    "retention": "behavioral",      # First-session behavior, duration and purchase flag.
}
ALLOWED = {
    "retention": set(CONTEXT + COUNTS + [
        "span_seconds", "timed_seconds", "prior_number", "first_marker", "bought",
        "any_timing_missing", "all_timing_missing", "shopping_event_window",
        "signed_days_to_nearest_shopping_event", "google_merch_interest_lag1",
        "google_merch_interest_lag3", "google_merch_interest_lag7"]),
    "product": set(CONTEXT + COUNTS + [
        "elapsed_seconds", "timed_seconds", "prior_number", "first_marker",
        "any_timing_missing", "all_timing_missing", "shopping_event_window",
        "signed_days_to_nearest_shopping_event", "google_merch_interest_lag1",
        "google_merch_interest_lag3", "google_merch_interest_lag7"]),
}
for _target in DIAGNOSTICS:
    ALLOWED[_target] = set(CONTEXT + COUNTS + ['timed_seconds', 'prior_number', 'first_marker',
                                             'all_timing_missing', 'any_timing_missing',
                                             'google_merch_interest_lag1', 'google_merch_interest_lag3',
                                             'google_merch_interest_lag7'])


def load_dataset(target, directory=LOCAL):
    if target not in TASKS:
        raise ValueError(f"Unknown target: {target}")
    source = "engagement" if target == "engagement_10s" else target
    path = directory / f"{source}.parquet"
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing. Run python scripts/run.py build --source PATH first.")
    df = pd.read_parquet(path)
    if "any_timing_missing" not in df:
        raise ValueError("Analytical tables use an older schema. Run python scripts/run.py build --source PATH again.")
    return prepare_dataset(df, target)


def prepare_dataset(df, target):
    """Apply the shared outcome and landmark-time columns to an analytical cohort."""
    if target == "engagement_10s":
        df["y"] = df.y_after_10s
    df["index_time"] = pd.to_datetime(df.index_ts, unit="us")
    df["mature_time"] = pd.to_datetime(df.mature_ts, unit="us")
    return df.sort_values(["index_ts", "cookie_key", "visit_number"]).reset_index(drop=True)


def partitions(df):
    return {
        "train": df[(df.index_time < DEC) & (df.mature_time < DEC)],
        "validation": df[(df.index_time >= DEC) & (df.index_time < JAN) & (df.mature_time < JAN)],
        "refit": df[(df.index_time < JAN) & (df.mature_time < JAN)],
        "out_of_time": df[df.index_time >= JAN],
    }


def model_spec(algorithm="logistic", *, context=CONTEXT, counts=(), flags=(), external=(), transform="raw", missing="median", enforce_nonnegative=True, target=None):
    return dict(algorithm=algorithm, context=list(context), counts=list(counts), flags=list(flags),
                external=list(external), transform=transform, missing=missing, enforce_nonnegative=enforce_nonnegative, target=target)


def specifications(target, train):
    """Return the published candidates, keeping primary names in TASK_MODELS."""
    baseline = model_spec("baseline", context=())
    if target in DIAGNOSTICS:
        # Engagement 10s and entry purchase use legacy_M2 as their primary
        # explanatory specification; "engagement" is a measurement diagnostic.
        specs = {
            "legacy_M0": baseline,
            "legacy_M1": model_spec(),
            "legacy_M2": model_spec(counts=COUNTS + ["timed_seconds"],
                flags=["prior_number", "first_marker", "all_timing_missing"], transform="log1p", missing="zero", enforce_nonnegative=False),
        }
    else:
        duration = "span_seconds" if target == "retention" else "elapsed_seconds"
        # Screen count features on mature November only; later periods cannot
        # influence which product or retention predictors enter the model.
        counts = [c for c in COUNTS + [duration] if train[c].value_counts(normalize=True).max() < .999]
        behavior = ["prior_number"] + (["bought"] if target == "retention" else [])
        specs = {
            "baseline": baseline,
            "context": model_spec(),
            "history": model_spec(flags=["prior_number"]),
            "behavioral_raw": model_spec(counts=counts, flags=behavior),
            "behavioral": model_spec(counts=counts, flags=behavior, transform="log1p"),
            "boosting": model_spec("boosting", counts=counts, flags=behavior),
            "first_marker": model_spec(counts=counts, flags=["first_marker"] + behavior[1:], transform="log1p"),
            "reported_timing": model_spec(counts=counts + ["timed_seconds"],
                flags=behavior + ["any_timing_missing"], transform="log1p"),
            "no_medium": model_spec(context=[c for c in CONTEXT if c != "medium"],
                counts=counts, flags=behavior, transform="log1p"),
        }
    return {name: {**spec, "target": target} for name, spec in specs.items()}


def preprocessing_inputs(df, spec, fill_values):
    categories, counts, binary = (spec[k] for k in ("context", "counts", "flags"))
    numeric = counts + spec.get("external", [])
    x = df[categories + numeric + binary].copy()
    x[numeric] = x[numeric].fillna(fill_values).astype(float)
    if spec["enforce_nonnegative"]:
        x[counts] = x[counts].clip(lower=0)
    x[binary] = x[binary].fillna(False).astype(int)
    if spec["transform"] == "log1p":
        x[counts] = np.log1p(x[counts])
    return x


def encode_features(train, test, spec):
    categories, counts, binary = (spec[k] for k in ("context", "counts", "flags"))
    numeric = counts + spec.get("external", [])
    fill_values = train[numeric].median().fillna(0) if spec["missing"] == "median" else 0

    quant = "passthrough" if spec["algorithm"] == "boosting" else StandardScaler()
    processor = ColumnTransformer([
        ("category", OneHotEncoder(handle_unknown="ignore", sparse_output=False), categories),
        ("flag", "passthrough", binary),
        ("numeric", quant, numeric),
    ])
    train_x = processor.fit_transform(preprocessing_inputs(train, spec, fill_values))
    test_x = processor.transform(preprocessing_inputs(test, spec, fill_values))
    return train_x, test_x, processor


def adjusted_odds_ratios(train, spec, processor, estimator):
    """Express fitted Logistic Regression coefficients as stated contrasts."""
    categories, counts, binary = (spec[k] for k in ("context", "counts", "flags"))
    numeric = counts + spec.get("external", [])
    categories_fit = processor.named_transformers_["category"].categories_ if categories else []
    coefficients = estimator.coef_[0]
    effects = []
    offset = 0
    for feature, levels in zip(categories, categories_fit):
        # With full one-hot encoding, compare each level to the modal training level.
        reference = pd.Series(train[feature]).mode().iloc[0]
        ref_coef = coefficients[offset + list(levels).index(reference)]
        for index, level in enumerate(levels):
            if level != reference:
                effects.append(dict(feature=feature, contrast=f"{level} vs {reference}",
                                    adjusted_odds_ratio=np.exp(coefficients[offset + index] - ref_coef)))
        offset += len(levels)
    for feature, coef in zip(binary, coefficients[offset:]):
        effects.append(dict(feature=feature, contrast="true vs false", adjusted_odds_ratio=np.exp(coef)))
    if numeric:
        scales = processor.named_transformers_["numeric"].scale_
        use_log = spec["transform"] == "log1p"
        # A doubling of (1+x) changes a log1p count by log(2); coefficients
        # are divided by the scale learned from the training population.
        delta = np.log(2) if use_log else 1
        for feature, coef, scale in zip(numeric, coefficients[offset + len(binary):], scales):
            if feature in counts:
                contrast, step = ("doubling (1+x)" if use_log else "one raw unit higher"), delta
            else:
                contrast, step = ("one day higher" if "days" in feature else "one index point higher"), 1
            effects.append(dict(feature=feature, contrast=contrast,
                                adjusted_odds_ratio=np.exp(coef * step / scale), training_scale=scale))
    return effects


@threadpool_limits.wrap(limits=2)
def fit_model(train, spec, **hyperparameters):
    """Fit an inspectable model in memory, using training rows only."""
    unavailable = {"y", "y_after_10s", "cookie_key", "visit_number", "index_ts", "mature_ts",
                   "index_time", "mature_time", "return_hours", "acquisition_proxy"}
    selected = set(spec["context"] + spec["counts"] + spec["flags"] + spec.get("external", []))
    if selected & unavailable:
        raise ValueError(f"Outcome or bookkeeping fields cannot be predictors: {sorted(selected & unavailable)}")
    if spec.get("target") in ALLOWED and selected - ALLOWED[spec["target"]]:
        raise ValueError(f"Features unavailable at landmark: {sorted(selected - ALLOWED[spec['target']])}")
    algorithm = spec["algorithm"]
    if algorithm == "baseline":
        return dict(spec=spec, prevalence=train.y.mean(), estimator=None, processor=None,
                    fill_values=None, effects=[], train_index=train.index,
                    design=np.empty((len(train), 0)), feature_names=np.array([]))
    train_x, _, processor = encode_features(train, train.iloc[:1], spec)
    numeric = spec["counts"] + spec.get("external", [])
    settings = {**(BOOSTING if algorithm == "boosting" else LOGISTIC), **hyperparameters}
    if algorithm == "boosting":
        from xgboost import XGBClassifier
        estimator = XGBClassifier(**settings)
    else:
        estimator = LogisticRegression(**settings)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        estimator.fit(train_x, train.y)

    effects = [] if algorithm == "boosting" else adjusted_odds_ratios(train, spec, processor, estimator)
    fill_values = train[numeric].median().fillna(0) if spec["missing"] == "median" else 0
    return dict(spec=spec, processor=processor, estimator=estimator, fill_values=fill_values,
                effects=effects, train_index=train.index, design=train_x,
                feature_names=processor.get_feature_names_out(), prevalence=train.y.mean())


def predict_proba(fitted, data):
    if fitted["estimator"] is None:
        return np.full(len(data), fitted["prevalence"])
    x = preprocessing_inputs(data, fitted["spec"], fitted["fill_values"])
    return fitted["estimator"].predict_proba(fitted["processor"].transform(x))[:, 1]


def fit_predict(train, test, spec):
    fitted = fit_model(train, spec)
    return predict_proba(fitted, test), fitted["effects"]


def remove_group(spec, removed):
    result = deepcopy(spec)
    for key in ('context', 'counts', 'flags', 'external'):
        result[key] = [f for f in spec.get(key, []) if f not in removed]
    return result
