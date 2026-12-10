"""Shared probability metrics, uncertainty and temporal aggregation."""
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score, roc_curve

CURVE_POINTS = 100

def individual_loss(y, p):
    p = np.clip(np.asarray(p, dtype=float), 1e-12, 1 - 1e-12)
    return -(y * np.log(p) + (1 - y) * np.log1p(-p))


def ranking(y, score, coverage):
    """Expected positives at fixed coverage with fractional membership in boundary ties."""
    order = np.argsort(-np.asarray(score), kind="stable")
    sorted_scores = np.asarray(score)[order]
    ends = np.r_[np.flatnonzero(np.diff(sorted_scores)) + 1, len(y)]
    positives = np.r_[0, np.cumsum(np.asarray(y)[order])[ends - 1]]
    return np.interp(np.asarray(coverage) * len(y), np.r_[0, ends], positives)


def calibration_fit(y, p):
    x = logit(np.clip(np.asarray(p, dtype=float), 1e-12, 1 - 1e-12))
    if np.ptp(x) < 1e-10 or len(np.unique(y)) < 2:
        return np.nan, np.nan

    def objective(beta):
        eta = beta[0] + beta[1] * x
        residual = expit(eta) - y
        return (np.logaddexp(0, eta) - y * eta).mean(), [residual.mean(), np.mean(residual * x)]

    fit = minimize(objective, [0., 1.], jac=True, method="BFGS", options={"gtol": 1e-8})
    if not fit.success or np.max(np.abs(fit.x)) > 100:
        return np.nan, np.nan
    return tuple(fit.x)


def evaluate(df, p, baseline, diagnostics=False):
    y = df.y.to_numpy()
    p = np.asarray(p, dtype=float)
    n, k = len(y), int(y.sum())
    observed = k / n
    loss = individual_loss(y, p).mean()
    top = float(ranking(y, p, [.1])[0])
    intercept, slope = calibration_fit(y, p) if diagnostics else (np.nan, np.nan)
    base_loss = individual_loss(y, baseline).mean()
    metrics = dict(
        n=n, cookies=df.cookie_key.nunique(), positives=k, negatives=n-k, prevalence=observed,
        baseline_probability=baseline, predicted=p.mean(), log_loss=loss, baseline_log_loss=base_loss, log_loss_improvement=base_loss-loss,
        log_loss_skill=1 - loss / base_loss, brier=np.mean((y-p)**2),
        roc_auc=roc_auc_score(y, p) if 0 < k < n else np.nan,
        average_precision=average_precision_score(y, p) if k else np.nan,
        calibration_bias=p.mean()-observed, calibration_intercept=intercept, calibration_slope=slope,
        top_precision=top / (.1*n), top_lift=top / (.1*k) if k else np.nan,
        top_gains=top / k if k else np.nan,
    )
    if not diagnostics:
        return metrics, {}
    cuts = np.unique(np.quantile(p, np.arange(.1, 1, .1)))
    bins = pd.DataFrame(dict(bin=np.searchsorted(cuts, p), predicted=p, observed=y))
    calibrated = bins.groupby("bin", as_index=False).agg(
        n=("observed", "size"), positives=("observed", "sum"),
        predicted=("predicted", "mean"), observed=("observed", "mean")).to_dict("records")
    coverage = np.linspace(.01, 1, CURVE_POINTS)
    gains = ranking(y, p, coverage) / k if k else np.full(len(coverage), np.nan)
    curves = dict(calibration=calibrated,
                  ranking=[dict(coverage=c, gains=g, lift=g/c) for c, g in zip(coverage, gains)])
    if 0 < k < n:
        fpr, tpr, _ = roc_curve(y, p)
        precision, recall, _ = precision_recall_curve(y, p)
        for name, x, values in [("roc", fpr, tpr), ("precision_recall", recall[::-1], precision[::-1])]:
            keep = np.unique(np.linspace(0, len(x)-1, min(len(x), 240), dtype=int))
            curves[name] = [dict(x=x[i], value=values[i]) for i in keep]
    return metrics, curves


def clustered_mean_interval(values, cookies):
    """Normal interval for a row mean with cookie-clustered residuals."""
    center = values.mean()
    groups = pd.Series(np.asarray(values) - center).groupby(np.asarray(cookies)).sum()
    m = len(groups)
    se = np.sqrt(m / (m-1) * np.square(groups).sum()) / len(values) if m > 1 else np.nan
    return center, center - 1.96 * se, center + 1.96 * se


def paired(df, reference, challenger):
    y = df.y.to_numpy()
    delta = individual_loss(y, reference) - individual_loss(y, challenger)
    center, lower, upper = clustered_mean_interval(delta, df.cookie_key)
    return dict(n=len(y), cookies=df.cookie_key.nunique(), loss_improvement=center, ci_low=lower, ci_high=upper)


def support(df):
    return dict(n=len(df), positives=int(df.y.sum()), negatives=int(len(df)-df.y.sum()),
                cookies=df.cookie_key.nunique(), prevalence=df.y.mean())


def label_support(df):
    weeks = df.index_time.dt.to_period("W-SUN").dt.start_time
    for week, sub in df.groupby(weeks):
        yield dict(week_start=week.date(), **support(sub),
                   positive_cookies=sub.loc[sub.y.eq(1), "cookie_key"].nunique(),
                   negative_cookies=sub.loc[sub.y.eq(0), "cookie_key"].nunique())


def aggregates(frame, probabilities, target, model_id, split):
    """Sum individual probabilities before deriving rates; never mix splits."""
    source = pd.DataFrame({"date": frame.index_time.dt.normalize().to_numpy(),
                           "actual": frame.y.to_numpy(), "expected": probabilities})
    rows = []
    for granularity, bucket in (("daily", source.date),
                                ("weekly", source.date.dt.to_period("W-SUN").dt.start_time)):
        for date, part in source.groupby(bucket, sort=True):
            n = len(part)
            actual, expected = int(part.actual.sum()), float(part.expected.sum())
            rows.append(dict(target=target, model_id=model_id, split=split,
                             granularity=granularity, date=date.date().isoformat(),
                             n=n, actual_count=actual, expected_count=expected,
                             actual_rate=actual/n, fitted_rate=expected/n,
                             first_observation=part.date.min().date().isoformat(),
                             last_observation=part.date.max().date().isoformat(),
                             partial_week=bool(granularity == "weekly" and
                                               (part.date.min() > date or
                                                part.date.max() < date + pd.Timedelta(days=6)))))
    return rows


def rate_metrics(rows, target, model, split):
    result = []
    for granularity in ("daily", "weekly"):
        points = pd.DataFrame(r for r in rows if r["granularity"] == granularity)
        error = points.fitted_rate - points.actual_rate
        result.append(dict(target=target, model=model, split=split, granularity=granularity,
                           buckets=len(points), n=int(points.n.sum()),
                           rate_mae=error.abs().mean(), rate_rmse=np.sqrt(np.mean(error**2)),
                           weighted_rate_rmse=np.sqrt(np.average(error**2, weights=points.n)),
                           calibration_bias=np.average(error, weights=points.n),
                           actual_count=int(points.actual_count.sum()),
                           expected_count=points.expected_count.sum(),
                           partial_weeks=int(points.partial_week.sum())))
    return result
