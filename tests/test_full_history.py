"""Reconcile active retrospective and temporal dashboard aggregates."""
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from benchmark import load_dataset, partitions, specifications
from full_history import FULL, TEMPORAL, TASK_MODELS


class FullHistoryOutputTests(unittest.TestCase):
    def test_population_prediction_and_separation(self):
        for target in TASK_MODELS:
            with self.subTest(target=target):
                frame = load_dataset(target)
                full = pd.read_csv(FULL / f"{target}_timeseries.csv")
                temporal = pd.read_csv(TEMPORAL / f"{target}_timeseries.csv")
                metric = pd.read_csv(FULL / f"{target}_metrics.csv").iloc[0]
                meta = json.loads((FULL / f"{target}_metadata.json").read_text())
                daily = full[full.granularity.eq("daily")]
                weekly = full[full.granularity.eq("weekly")]
                self.assertEqual(len(frame), int(metric.n))
                self.assertEqual(int(frame.y.sum()), int(metric.positives))
                for rows in (daily, weekly):
                    self.assertEqual(int(rows.n.sum()), len(frame))
                    self.assertEqual(int(rows.actual_count.sum()), int(frame.y.sum()))
                    self.assertTrue(np.allclose(rows.actual_rate, rows.actual_count / rows.n))
                    self.assertTrue(np.allclose(rows.fitted_rate, rows.expected_count / rows.n))
                    self.assertAlmostEqual(rows.expected_count.sum()/len(frame), metric.predicted, places=9)
                self.assertNotEqual(meta["full_model_id"], meta["temporal_model_id"])
                self.assertEqual(set(temporal.model_id), {meta["temporal_model_id"]})
                self.assertEqual(set(temporal.split), {"historical_fit", "january_holdout"})
                self.assertFalse((temporal.loc[temporal.split.eq("historical_fit"), "last_observation"] >= "2021-01-01").any())
                self.assertFalse((temporal.loc[temporal.split.eq("january_holdout"), "first_observation"] < "2021-01-01").any())
                split = partitions(frame)
                self.assertEqual(meta["pre_january_fit_n"], len(split["refit"]))
                self.assertLess(split["refit"].mature_time.max(), split["out_of_time"].index_time.min())
                self.assertEqual(meta["specification"], specifications(target, split["train"])[TASK_MODELS[target]])

    def test_effects_are_complete_and_separate(self):
        for target in TASK_MODELS:
            effects = pd.read_csv(FULL / f"{target}_effects.csv")
            self.assertGreater(len(effects), 5)
            self.assertTrue((effects.adjusted_odds_ratio > 0).all())
            self.assertTrue(effects.contrast.notna().all())
            self.assertEqual(effects.model_id.nunique(), 1)

    def test_frozen_selection_still_present(self):
        for target in TASK_MODELS:
            selection = json.loads((Path("outputs/models") / f"{target}_selection.json").read_text())
            self.assertIn("selected", selection)
            self.assertIn("december_log_loss", selection)

    def test_ordered_funnel_and_full_segments(self):
        funnel = pd.read_csv("outputs/assessment/ordered_funnel.csv")
        comparable = funnel[funnel.month.isin(("2020-12-01", "2021-01-01"))]
        self.assertEqual(len(comparable), 2)
        for row in comparable.itertuples():
            self.assertTrue(row.sessions >= row.product >= row.then_cart >= row.then_checkout >= row.then_purchase)
            self.assertTrue(0 <= row.then_cart/row.product <= 1)
        for target in TASK_MODELS:
            segments = pd.read_csv(FULL / f"{target}_segments.csv")
            n = len(load_dataset(target))
            positives = int(load_dataset(target).y.sum())
            for _, group in segments.groupby("dimension"):
                self.assertEqual(group.n.sum(), n)
                self.assertEqual(group.positives.sum(), positives)
                self.assertAlmostEqual(group.population_share.sum(), 1, places=9)
                self.assertAlmostEqual(group.contribution.sum(), 1, places=9)


if __name__ == "__main__":
    unittest.main()
