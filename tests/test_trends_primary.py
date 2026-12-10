"""Reconcile the published matched Trends comparison with analytical cohorts."""
import json
import hashlib
import unittest

import numpy as np
import pandas as pd

from benchmark import load_dataset, partitions
from external_context import add_context, load_trends
from full_history import TASK_MODELS
from trends_primary import OUT, TREND, ROOT
from render_report import purchase_decomposition
from run import STAGES
from period_descriptive import build_rows


class TrendsPrimaryTests(unittest.TestCase):
    def test_full_refresh_stage_order(self):
        order = list(STAGES)
        self.assertLess(order.index("models"), order.index("full_history"))
        self.assertLess(order.index("full_descriptive"), order.index("report"))
        self.assertLess(order.index("period_descriptive"), order.index("report"))
        self.assertLess(order.index("full_history"), order.index("trends"))
        self.assertLess(order.index("trends"), order.index("report"))

    def test_period_descriptive_matches_saved_maturity_cohorts(self):
        saved = pd.read_csv(ROOT / "outputs/assessment/period_segments.csv")
        self.assertEqual(set(saved.target), set(TASK_MODELS))
        rebuilt = pd.DataFrame(build_rows())
        keys = ["target", "period", "dimension", "segment"]
        observed = saved.set_index(keys)[["n", "positives"]].sort_index()
        expected = rebuilt.set_index(keys)[["n", "positives"]].sort_index()
        pd.testing.assert_frame_equal(observed, expected, check_dtype=False)

    def test_purchase_decomposition_reconciles(self):
        rates = pd.read_csv(ROOT / "outputs/assessment/outcome_rates.csv").to_dict("records")
        for row in purchase_decomposition(rates):
            self.assertAlmostEqual(row["traffic_component"] + row["conversion_component"],
                                   row["purchase_change"], places=9)
            self.assertIn(row["target"], ("purchase", "product"))

    def test_alignment_and_matched_populations(self):
        source = ROOT / "inputs/google_trend.csv"
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),
                         "aa57ba71ae4e8fac32949edc0d03c401950d8235c3d364803b3a7eabc9d7d9b0")
        interest = load_trends(source)
        self.assertEqual(len(interest), 92)
        for target in TASK_MODELS:
            with self.subTest(target=target):
                full = load_dataset(target)
                aligned = add_context(full, interest)
                expected = (aligned.index_time.dt.normalize() - pd.Timedelta(days=1)).map(interest)
                self.assertTrue(np.allclose(aligned[TREND].fillna(-1), expected.fillna(-1)))
                matched = aligned.dropna(subset=[TREND])
                meta = json.loads((OUT / f"{target}_metadata.json").read_text())
                self.assertEqual(meta["matched_n"], len(matched))
                self.assertEqual(meta["excluded_n"], len(full) - len(matched))
                self.assertEqual(meta["primary_specification"], TASK_MODELS[target])
                split = partitions(matched)
                for name, part in split.items():
                    self.assertEqual(meta["populations"][name]["n"], len(part))
                self.assertLess(split["refit"].mature_time.max(), split["out_of_time"].index_time.min())

    def test_aggregate_predictions_and_baseline(self):
        for target in TASK_MODELS:
            with self.subTest(target=target):
                metrics = pd.read_csv(OUT / f"{target}_metrics.csv")
                series = pd.read_csv(OUT / f"{target}_timeseries.csv")
                accuracy = pd.read_csv(OUT / f"{target}_temporal_accuracy.csv")
                for (design, split, model), group in series.groupby(["design", "split", "model"]):
                    metric = metrics.query("design == @design and split == @split and model == @model").iloc[0]
                    for granularity in ("daily", "weekly"):
                        buckets = group[group.granularity.eq(granularity)]
                        rate = accuracy.query("split == @split and model == @model and granularity == @granularity").iloc[0]
                        errors = buckets.fitted_rate - buckets.actual_rate
                        self.assertEqual(int(buckets.n.sum()), int(metric.n))
                        self.assertEqual(int(buckets.actual_count.sum()), int(metric.positives))
                        self.assertAlmostEqual(buckets.expected_count.sum()/metric.n, metric.predicted, places=9)
                        self.assertTrue(np.allclose(buckets.actual_count/buckets.n, buckets.actual_rate))
                        self.assertTrue(np.allclose(buckets.expected_count/buckets.n, buckets.fitted_rate))
                        self.assertAlmostEqual(np.sqrt(np.mean(errors**2)), rate.rate_rmse, places=9)
                        self.assertAlmostEqual(np.sqrt(np.average(errors**2, weights=buckets.n)), rate.weighted_rate_rmse, places=9)
                    if split == "historical_fit":
                        self.assertTrue((group.last_observation < "2021-01-01").all())
                    if split == "january_holdout":
                        self.assertTrue((group.first_observation >= "2021-01-01").all())
                for (design, split), pair in metrics.groupby(["design", "split"]):
                    self.assertEqual(set(pair.model), {"M0", "M2"})
                    self.assertEqual(pair.n.nunique(), 1)
                    self.assertEqual(pair.positives.nunique(), 1)
                    self.assertEqual(pair.baseline_probability.nunique(), 1)

    def test_trends_contrast_and_refitted_ablation(self):
        for target in TASK_MODELS:
            with self.subTest(target=target):
                effects = pd.read_csv(OUT / f"{target}_effects.csv")
                trends = effects[(effects.model == "M2") & (effects.feature == TREND)].iloc[0]
                self.assertAlmostEqual(trends.adjusted_odds_ratio_10,
                    np.exp(10*trends.standardized_coefficient/trends.training_scale), places=9)
                self.assertEqual(len(effects[effects.model == "M0"]), len(effects[effects.model == "M2"]) - 1)
                ablation = pd.read_csv(OUT / f"{target}_ablation.csv")
                self.assertTrue(np.allclose(ablation.reduced_log_loss-ablation.full_log_loss, ablation.delta_log_loss))
                trend_row = ablation[ablation.group == "Google Trends"].iloc[0]
                dec = pd.read_csv(OUT / f"{target}_metrics.csv").query("split == 'december_validation'")
                m0, m2 = (dec[dec.model == m].iloc[0] for m in ("M0", "M2"))
                self.assertAlmostEqual(trend_row.delta_log_loss, m0.log_loss-m2.log_loss, places=9)
                self.assertLessEqual(trend_row.ci_low, trend_row.delta_log_loss)
                self.assertGreaterEqual(trend_row.ci_high, trend_row.delta_log_loss)


if __name__ == "__main__":
    unittest.main()
