import unittest

import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.metrics import log_loss

from behavior import decomposition, segment_table
from benchmark import (calibration_fit, clustered_mean_interval, encode_features, evaluate, model_spec,
                       paired, partitions, ranking, fit_model, predict_proba, fit_predict)


class ModelingTest(unittest.TestCase):
    def test_inspectable_fit_matches_shared_prediction(self):
        train = pd.DataFrame(dict(device=['a','a','b','b'] * 10,
                                  views=[0.,1.,2.,3.] * 10, y=[0,0,1,1] * 10))
        spec = model_spec(context=['device'], counts=['views'], transform='log1p')
        fitted = fit_model(train, spec)
        scores = predict_proba(fitted, train)
        expected, _ = fit_predict(train, train, spec)
        np.testing.assert_array_equal(scores, expected)
        self.assertEqual(fitted['design'].shape[1], len(fitted['feature_names']))
        self.assertTrue(fitted['train_index'].equals(train.index))
        self.assertEqual(fitted['processor'].named_transformers_['numeric'].mean_[0],
                         np.log1p(train.views).mean())
        with self.assertRaisesRegex(ValueError, 'cannot be predictors'):
            fit_model(train, model_spec(context=['device'], counts=['y']))

    def test_strict_label_maturity(self):
        df = pd.DataFrame({
            "index_time": pd.to_datetime(["2020-11-29", "2020-11-29", "2020-12-29", "2020-12-29", "2021-01-02"]),
            "mature_time": pd.to_datetime(["2020-11-30", "2020-12-01", "2020-12-31", "2021-01-01", "2021-01-10"]),
        })
        split = partitions(df)
        self.assertEqual(list(split["train"].index), [0])
        self.assertEqual(list(split["validation"].index), [2])
        self.assertEqual(list(split["refit"].index), [0, 1, 2])
        self.assertEqual(list(split["out_of_time"].index), [4])

    def test_probability_metrics_and_rank_boundary_ties(self):
        df = pd.DataFrame({"y": [1, 0, 1, 0], "cookie_key": [1, 1, 2, 3]})
        scores = np.array([.8, .8, .3, .1])
        metrics, curves = evaluate(df, scores, .5, diagnostics=True)
        self.assertAlmostEqual(metrics["log_loss"], log_loss(df.y, scores))
        self.assertAlmostEqual(metrics["log_loss_skill"], 1 - log_loss(df.y, scores) / np.log(2))
        self.assertAlmostEqual(metrics["top_precision"], .5)
        self.assertAlmostEqual(metrics["top_gains"], .1)
        self.assertEqual(sum(row["n"] for row in curves["calibration"]), len(df))
        self.assertAlmostEqual(curves["ranking"][-1]["gains"], 1)
        self.assertAlmostEqual(paired(df, .5, scores)["loss_improvement"], np.log(2) - log_loss(df.y, scores))
        np.testing.assert_allclose(ranking(df.y, np.ones(4), [.1, .5, 1]), [.2, 1., 2.])
        np.testing.assert_allclose(ranking(df.y, scores, [.25, .75]), [.5, 2.])

    def test_timing_policies_use_distinct_indicators(self):
        train = pd.DataFrame(dict(device=["a", "a", "b"], timed_seconds=[0., np.nan, 8.],
                                  all_timing_missing=[0, 1, 0], any_timing_missing=[1, 1, 0]))
        test = pd.DataFrame(dict(device=["unseen"], timed_seconds=[np.nan],
                                 all_timing_missing=[1], any_timing_missing=[1]))
        for policy, flag, expected in [
            ("zero", "all_timing_missing", [0., 0., 8., 0.]),
            ("median", "any_timing_missing", [0., 4., 8., 4.]),
        ]:
            spec = model_spec(context=["device"], counts=["timed_seconds"], flags=[flag],
                              transform="log1p", missing=policy)
            fit, eval_x, processor = encode_features(train, test, spec)
            encoded = np.vstack([fit, eval_x])
            np.testing.assert_array_equal(encoded[:, -2], [*train[flag], 1])
            unscaled = processor.named_transformers_["numeric"].inverse_transform(encoded[:, -1:])
            np.testing.assert_allclose(unscaled.ravel(), np.log1p(expected), atol=1e-12)
            np.testing.assert_array_equal(eval_x[0, :2], [0, 0])

    def test_cluster_interval_known_residuals(self):
        mean, low, high = clustered_mean_interval(np.array([1., 1., 0., 0.]), [1, 1, 2, 2])
        self.assertEqual(mean, .5)
        self.assertAlmostEqual(low, .5 - 1.96 * .5)
        self.assertAlmostEqual(high, .5 + 1.96 * .5)

    def test_calibration_accepts_float32_scores(self):
        x = np.repeat([-2.0, -0.5, 0.6, 2.0], 10_000)
        p = expit(x).astype(np.float32)
        y = np.concatenate([
            np.r_[np.ones(n), np.zeros(10_000 - n)]
            for n in np.round(10_000 * expit(.35 + .7 * x[::10_000])).astype(int)
        ])
        np.testing.assert_allclose(calibration_fit(y, p), [.35, .7], atol=.001)
        self.assertTrue(np.isnan(calibration_fit(y, np.full(len(y), .3))).all())

    def test_segment_accounting_and_decomposition(self):
        df = pd.DataFrame({"index_time": pd.to_datetime(["2020-11-12"]*4 + ["2020-12-12"]*4),
                           "y": [1, 1, 0, 0, 0, 1, 0, 0],
                           "cookie_key": np.arange(8), "group": ["A","B","B","B","A","A","B","B"]})
        segments = segment_table(df, df.group)
        self.assertAlmostEqual(segments.contribution.sum(), 1)
        np.testing.assert_allclose(segments.contribution, segments.population_share * segments.lift)
        change = decomposition(df, df.group)
        self.assertAlmostEqual(change.composition.sum() + change.within_group.sum(), -.25)
