"""Bounded experiments on existing analytical Parquets; aggregate outputs only."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd

from modeling import (ROOT, LOGISTIC, BOOSTING, load_dataset, partitions, specifications,
                      fit_model, predict_proba, remove_group)
from evaluation import evaluate, paired, individual_loss, clustered_mean_interval
from external_context import load_trends, add_context

OUT = ROOT / 'outputs/robustness'


def save_results(target, records, stages):
    """Publish only tables owned by requested stages, never unrelated empty results."""
    owned = set()
    for stage, tables in {'external': {'coverage','metrics','weekly','curves'},
                          'parameters': {'parameters','effects','failures'},
                          'ablation': {'ablation'}}.items():
        if stage in stages:
            owned.update(tables)
    for key in owned:
        frame = pd.DataFrame(records[key])
        if frame.empty:
            frame = pd.DataFrame(columns=['target','status'])
        path = OUT / f'{target}_{key}.csv'
        temporary = path.with_suffix('.tmp')
        frame.to_csv(temporary,index=False)
        temporary.replace(path)
GROUPS = {'device': ['device'], 'geography': ['continent'], 'acquisition': ['medium'],
          'temporal': ['weekday', 'hour_block'], 'history': ['prior_number', 'first_marker'],
          'counts': ['views', 'products', 'scrolls', 'searches', 'promos'],
          'duration': ['span_seconds', 'elapsed_seconds'], 'calendar': ['shopping_event_window'],
          'demand': ['google_merch_interest_lag1']}


def configurations(algorithm):
    if algorithm == 'logistic':
        return [('C', value, {'C': value}) for value in [.01, .1, 1, 10, 100]]
    result = [('reference', 0, {})]
    for key, values in dict(max_depth=[2,4,5], n_estimators=[90,360], learning_rate=[.025,.1],
                            min_child_weight=[10,40], reg_lambda=[1,10]).items():
        result += [(key, value, {key: value}) for value in values]
    return result + [('joint', i, dict(learning_rate=rate, n_estimators=trees))
                     for i, (rate, trees) in enumerate([(.025,360),(.1,90)])]


def lag_sensitivity(target, trends_path):
    data = add_context(load_dataset(target),load_trends(trends_path),lags=(1,3,7))
    data = data.dropna(subset=[f'google_merch_interest_lag{lag}' for lag in (1,3,7)])
    split = partitions(data)
    rows = []
    for algorithm, name in [('logistic','behavioral'),('boosting','boosting')]:
        spec = specifications(target,split['train'])[name]
        for period, fit_rows in [('validation',split['train']),('out_of_time',split['refit'])]:
            test = split[period]
            baseline = None
            for lag in (0,1,3,7):
                candidate = {**spec,'external': [] if lag==0 else [f'google_merch_interest_lag{lag}']}
                fitted = fit_model(fit_rows,candidate)
                p = predict_proba(fitted,test)
                if baseline is None:
                    baseline = p
                metrics,_ = evaluate(test,p,fit_rows.y.mean(),diagnostics=True)
                rows.append(dict(target=target,algorithm=algorithm,period=period,lag=lag,
                    training_n=len(fit_rows),feature_spec=json.dumps(candidate,sort_keys=True),
                    hyperparameters=json.dumps(fitted['estimator'].get_params(),sort_keys=True),
                    loss_improvement=paired(test,baseline,p)['loss_improvement'],**metrics))
    pd.DataFrame(rows).to_csv(OUT/f'{target}_lags.csv',index=False)


def temporal_recalibration(target, trends_path):
    """Freeze November model; calibrate on mature December, evaluate January."""
    from scipy.special import expit, logit
    from evaluation import calibration_fit
    data = add_context(load_dataset(target),load_trends(trends_path))
    split = partitions(data.dropna(subset=['google_merch_interest_lag1']))
    rows = []
    for model in ['M0','M2']:
        spec = specifications(target,split['train'])['behavioral']
        spec['external'] = ['google_merch_interest_lag1'] if model=='M2' else []
        fit = fit_model(split['train'],spec)
        calibration = predict_proba(fit,split['validation'])
        intercept,slope = calibration_fit(split['validation'].y.to_numpy(),calibration)
        test = split['out_of_time']
        raw = predict_proba(fit,test)
        for label,scores in [('frozen',raw),('recalibrated',expit(intercept+slope*logit(np.clip(raw,1e-12,1-1e-12))))]:
            metrics,_ = evaluate(test,scores,split['train'].y.mean(),diagnostics=True)
            rows.append(dict(target=target,model=model,design=label,calibration_n=len(calibration),
                fitted_intercept=intercept,fitted_slope=slope,**metrics))
    pd.DataFrame(rows).to_csv(OUT/f'{target}_recalibration.csv',index=False)


def subgroup_analysis(target):
    from behavior import segment_table
    data = load_dataset(target)
    split = partitions(data)
    threshold = split['train'].span_seconds.median() if target=='retention' else None
    descriptive, predictive = [], []
    for period in ['validation','out_of_time']:
        train = split['train' if period=='validation' else 'refit']
        test = split[period].copy()
        test['cookie_status'] = np.where(test.cookie_key.isin(train.cookie_key),'seen','unseen')
        dimensions = ['device','continent','medium','cookie_status']
        if target=='retention':
            test['depth_duration'] = pd.cut(test.views,[-1,1,4,np.inf],labels=['0–1','2–4','5+']).astype(str) + np.where(test.span_seconds<=threshold,' / short',' / long')
            dimensions += ['depth_duration']
        predictions = {}
        for algorithm,name in [('logistic','behavioral'),('boosting','boosting')]:
            fit = fit_model(train,specifications(target,train)[name])
            predictions[algorithm] = pd.Series(predict_proba(fit,test),index=test.index)
        for dimension in dimensions:
            summary = segment_table(test,test[dimension])
            descriptive += [dict(target=target,period=period,dimension=dimension,duration_threshold=threshold,**row) for row in summary.to_dict('records')]
            for group,frame in test.groupby(dimension):
                for algorithm,p in predictions.items():
                    metrics,_ = evaluate(frame,p.loc[frame.index].to_numpy(),train.y.mean())
                    if min(metrics['positives'],metrics['negatives'])<30:
                        metrics['roc_auc']=np.nan
                        metrics['average_precision']=np.nan
                    predictive.append(dict(target=target,period=period,dimension=dimension,group=group,algorithm=algorithm,**metrics))
    pd.DataFrame(descriptive).to_csv(OUT/f'{target}_segments.csv',index=False)
    pd.DataFrame(predictive).to_csv(OUT/f'{target}_subgroups.csv',index=False)


def coefficient_bootstrap(target, replicates=10):
    """Exploratory cookie refit bootstrap of fixed numeric raw-scale contrasts."""
    train = partitions(load_dataset(target))['train']
    spec = specifications(target,train)['behavioral']
    cookies = train.cookie_key.unique()
    grouped = train.groupby('cookie_key').indices
    rng = np.random.default_rng(17)
    rows = []
    for replicate in range(replicates):
        indices = np.concatenate([grouped[c] for c in rng.choice(cookies,len(cookies),replace=True)])
        sample = train.iloc[indices].reset_index(drop=True)
        try:
            fitted = fit_model(sample,spec)
            rows += [dict(target=target,replicate=replicate,status='ok',**effect)
                     for effect in fitted['effects'] if effect['feature'] in spec['counts']+spec['flags']]
        except Exception as error:
            rows.append(dict(target=target,replicate=replicate,status='failed',error=str(error)))
    pd.DataFrame(rows).to_csv(OUT/f'{target}_bootstrap.csv',index=False)


def run(target, trends_path, stages=('external', 'parameters', 'ablation')):
    OUT.mkdir(parents=True, exist_ok=True)
    series = load_trends(trends_path)
    data = add_context(load_dataset(target), series, lags=(1,3,7))
    records = {key: [] for key in ['coverage','metrics','parameters','ablation','effects','weekly','curves','failures']}
    if series is None:
        raise FileNotFoundError(f'External experiment requires {trends_path}; original pipeline remains available')
    for period, frame in partitions(data).items():
        records['coverage'].append(dict(target=target, period=period, n=len(frame),
            eligible=int(frame.google_merch_interest_lag1.notna().sum()),
            common_lag_eligible=int(frame.filter(like='google_merch_interest_lag').notna().all(axis=1).sum())))
    daily = data.groupby(data.index_time.dt.normalize()).agg(n=('y','size'), positives=('y','sum'))
    daily['rate'] = daily.positives / daily.n
    daily['interest'] = series.reindex(daily.index)
    if 'external' in stages:
        daily.to_csv(OUT / f'{target}_timeseries.csv', index_label='date')
    matched = data[data.google_merch_interest_lag1.notna()].copy()
    split = partitions(matched)
    train, validation = split['train'], split['validation']
    for algorithm, name in [('logistic','behavioral'), ('boosting','boosting')]:
        base = specifications(target, train)[name]
        for period, fit_rows in [('validation', train), ('out_of_time', split['refit'])]:
            test = split[period]
            baseline = None
            for label in (['M0','M1','M2','M3'] if {'external','ablation'}.intersection(stages) else ['M0']):
                spec = deepcopy(base)
                if label in ('M1','M3') and fit_rows.shopping_event_window.nunique() > 1:
                    spec['flags'].append('shopping_event_window')
                if label in ('M2','M3'):
                    spec['external'] = ['google_merch_interest_lag1']
                started = perf_counter()
                fitted = fit_model(fit_rows, spec)
                p = predict_proba(fitted, test)
                if baseline is None:
                    baseline = p
                keys = dict(target=target, algorithm=algorithm, model=label, period=period)
                configuration = dict(feature_spec=json.dumps(spec,sort_keys=True),
                    hyperparameters=json.dumps(BOOSTING if algorithm=='boosting' else LOGISTIC,sort_keys=True),
                    calendar_status=('skipped_constant' if label in ('M1','M3') and fit_rows.shopping_event_window.nunique()<2 else 'included' if label in ('M1','M3') else 'not_requested'))
                metrics, curves = evaluate(test, p, fit_rows.y.mean(), diagnostics=True)
                delta = individual_loss(test.y.to_numpy(),baseline)-individual_loss(test.y.to_numpy(),p)
                block = test.index_time.dt.to_period('W').astype(str)
                center, low, high = clustered_mean_interval(delta, block)
                records['metrics'].append(dict(**keys, **configuration, **metrics, seconds=perf_counter()-started,
                    loss_improvement=paired(test,baseline,p)['loss_improvement'],
                    time_block_low=low, time_block_high=high, blocks=block.nunique(),
                    calendar_supported=fit_rows.shopping_event_window.nunique()>1))
                for curve, rows in curves.items():
                    records['curves'] += [dict(**keys, curve=curve, **row) for row in rows]
                weeks = pd.DataFrame(dict(week=block, y=test.y, p=p)).groupby('week').agg(n=('y','size'), observed=('y','mean'), predicted=('p','mean'))
                records['weekly'] += [dict(**keys, **row) for row in weeks.reset_index().to_dict('records')]
                if period == 'validation' and label == 'M0' and 'parameters' in stages:
                    for parameter, value, settings in configurations(algorithm):
                        start = perf_counter()
                        try:
                            fit = fit_model(train,spec,**settings)
                            scores = predict_proba(fit,validation)
                            stats,_ = evaluate(validation,scores,train.y.mean(),diagnostics=True)
                            records['parameters'].append(dict(**keys,parameter=parameter,value=value,
                                feature_spec=json.dumps(spec,sort_keys=True),hyperparameters=json.dumps(fit['estimator'].get_params(),sort_keys=True),seconds=perf_counter()-start,**stats))
                            records['effects'] += [dict(**keys,parameter=parameter,value=value,**effect) for effect in fit['effects']]
                        except Exception as error:
                            records['failures'].append(dict(**keys,parameter=parameter,value=value,error=str(error)))
                if period == 'validation' and label == 'M3' and 'ablation' in stages:
                    selected = set(sum([spec.get(k,[]) for k in ('context','counts','flags','external')],[]))
                    for group, fields in GROUPS.items():
                        if not selected.intersection(fields):
                            continue
                        reduced = fit_model(train,remove_group(spec,fields))
                        scores = predict_proba(reduced,validation)
                        comparison = paired(validation,scores,p)
                        records['ablation'].append(dict(**keys,group=group,
                            feature_spec=json.dumps(remove_group(spec,fields),sort_keys=True),
                            hyperparameters=configuration['hyperparameters'],delta_log_loss=comparison.pop('loss_improvement'),**comparison))
    save_results(target,records,stages)
    print(target, 'completed', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trends', type=Path, default=ROOT / 'inputs/google_trend.csv')
    parser.add_argument('--target', choices=['retention','product'], action='append')
    parser.add_argument('--stage', choices=['external','parameters','ablation','lags','recalibration','subgroups','bootstrap'], action='append')
    parser.add_argument('--replicates',type=int,default=10)
    args = parser.parse_args()
    for target in args.target or ['retention','product']:
        stages = args.stage or ('external','parameters','ablation')
        if set(stages).intersection({'external','parameters','ablation'}):
            run(target,args.trends,stages)
        if 'lags' in stages:
            lag_sensitivity(target,args.trends)
        if 'recalibration' in stages:
            temporal_recalibration(target,args.trends)
        if 'subgroups' in stages:
            subgroup_analysis(target)
        if 'bootstrap' in stages:
            coefficient_bootstrap(target,args.replicates)
