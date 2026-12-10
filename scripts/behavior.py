"""Produce descriptive journey and decision aggregates from local analytical tables."""
import numpy as np
import pandas as pd
from scipy.stats import norm

from modeling import CONTEXT, ROOT, TARGETS, load_dataset, partitions
from evaluation import clustered_mean_interval, support

OUT = ROOT / "outputs/assessment"


def outcome_rate(df):
    _, lo, hi = clustered_mean_interval(df.y, df.cookie_key)
    return {**support(df), "ci_low": np.clip(lo, 0, 1), "ci_high": np.clip(hi, 0, 1)}


def feature_diagnostics(month, frame, features, target):
    for feature in features + CONTEXT:
        values = frame[feature]
        counts = values.value_counts(dropna=False)
        row = dict(target=target, month=month, feature=feature, n=len(values),
                   distinct=values.nunique(), missing_share=values.isna().mean(),
                   modal_share=counts.iloc[0]/len(values), modal_value=str(counts.index[0]))
        if feature in features:
            numeric = values.astype(float)
            q10, median, q90 = numeric.quantile([.1, .5, .9])
            row.update(zero_share=numeric.eq(0).mean(), q10=q10, median=median, q90=q90)
        yield row


def segment_table(df, labels):
    results = []
    for value, group in df.groupby(labels, sort=False, observed=True):
        stats = outcome_rate(group)
        results.append(dict(segment=value, **stats, population_share=len(group)/len(df),
                            contribution=group.y.sum()/df.y.sum(), lift=group.y.mean()/df.y.mean()))
    result = pd.DataFrame(results)
    assert np.allclose(result.population_share * result.lift, result.contribution)
    assert np.isclose(result.contribution.sum(), 1)
    return result


def behavior_segments(df, target):
    if target == "retention":
        return pd.Series(np.select(
            [df.bought, df.views.ge(5), df.views.ge(2)],
            ["Purchased", "No purchase, 5+ pages", "No purchase, 2–4 pages"],
            default="No purchase, 0–1 pages"), index=df.index)
    if target == "product":
        return pd.Series(np.select(
            [df.elapsed_seconds.eq(0), df.elapsed_seconds.le(30)],
            ["Product viewed at entry", "Product viewed within 30 s"],
            default="Product viewed after 30 s"), index=df.index)
    return df.products.gt(0).map({True: "Product viewed at entry", False: "No product viewed at entry"})


def time_to_return(df):
    rows = []
    for dimension, labels in [
        ("month", df.index_time.dt.to_period("M").astype(str)),
        ("week", df.index_time.dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")),
    ]:
        for period, group in df.groupby(labels):
            for h in [1, 6, 12, 24, 48, 72, 96, 120, 144, 168]:
                returned = group.return_hours.le(h).sum()
                rows.append(dict(dimension=dimension, cohort=period, hours=h, n=len(group),
                                 returned=returned, probability=returned/len(group)))
    bins = pd.cut(df.loc[df.y.eq(1), "return_hours"], [0, 1, 6, 12, 24, 48, 72, 96, 120, 144, 168])
    distribution = bins.value_counts(sort=False).rename("returns").reset_index()
    distribution["return_hours"] = distribution.return_hours.astype(str)
    return pd.DataFrame(rows), distribution


def decomposition(df, groups):
    source = df.assign(month=df.index_time.dt.to_period("M"), group=groups)
    rows = []
    months = sorted(source.month.unique())
    for start, end in zip(months, months[1:]):
        a, b = [segment_table(part, part.group).set_index("segment")
                for part in [source[source.month.eq(month)] for month in [start, end]]]
        assert set(a.index) == set(b.index)
        b = b.reindex(a.index)
        composition = (b.population_share-a.population_share)*(b.prevalence+a.prevalence)/2
        within = (b.prevalence-a.prevalence)*(b.population_share+a.population_share)/2
        change = source.loc[source.month.eq(end), "y"].mean()-source.loc[source.month.eq(start), "y"].mean()
        assert np.isclose(change, (composition+within).sum())
        rows.extend(dict(start=str(start), end=str(end), segment=key, composition=composition[key],
                         within_group=within[key], total_change=change) for key in a.index)
    return pd.DataFrame(rows)


def experiment_size(p0=.06, p1=.07, alpha=.05, power=.8):
    average = (p0+p1)/2
    numerator = (norm.ppf(1-alpha/2)*np.sqrt(2*average*(1-average))
                 + norm.ppf(power)*np.sqrt(p0*(1-p0)+p1*(1-p1)))
    return dict(control_rate=p0, treatment_rate=p1, alpha=alpha, power=power,
                cookies_per_arm=int(np.ceil((numerator/(p1-p0))**2)))


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    records, correlations, diagnostics, rates = [], [], [], []
    for target in TARGETS:
        df = load_dataset(target)
        subsets = {"all": df, **{k: v for k, v in partitions(df).items() if k != "refit"}}
        for period, part in subsets.items():
            segments = segment_table(part, behavior_segments(part, target))
            records.extend(segments.assign(target=target, period=period).to_dict("records"))
        features = ["prior_number", "first_marker", "views", "products", "scrolls", "searches", "promos", "timed_seconds"]
        features += ["span_seconds", "bought"] if target == "retention" else []
        features += ["elapsed_seconds"] if target == "product" else []
        diagnostics_features = features + ["all_timing_missing", "any_timing_missing"]
        months = df.index_time.dt.strftime("%Y-%m")
        for month, part in df.groupby(months):
            diagnostics.extend(feature_diagnostics(month, part, diagnostics_features, target))
            rates.append(dict(target=target, month=month, **outcome_rate(part)))
        rates.append(dict(target=target, month="all", **outcome_rate(df)))
        mature_nov = subsets["train"][features].astype(float)
        corr = mature_nov.corr(method="spearman")
        for a in features:
            for b in features:
                correlations.append(dict(target=target, a=a, b=b, spearman=corr.loc[a,b],
                                         n=len(mature_nov.dropna(subset=list({a,b})))))
        if target == "retention":
            curve, distribution = time_to_return(df)
            curve.to_csv(OUT / "return_curve.csv", index=False)
            distribution.to_csv(OUT / "return_distribution.csv", index=False)
            groups = df.acquisition_proxy.map({True: "Acquisition markers agree", False: "Other or unknown"})
            decomposition(df, groups).to_csv(OUT / "retention_decomposition.csv", index=False)
    for name, rows in [("segments", records), ("correlations", correlations), ("experiment_size", [experiment_size()]),
                       ("feature_diagnostics", diagnostics), ("outcome_rates", rates)]:
        pd.DataFrame(rows).to_csv(OUT / f"{name}.csv", index=False)


if __name__ == "__main__":
    main()
