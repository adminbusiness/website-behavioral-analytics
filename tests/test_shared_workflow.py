"""Protect shared implementations and the explicit offline report payload."""
import unittest

import pandas as pd

import benchmark
import evaluation
import full_history
import modeling
import robustness
import trends_primary
from render_report import OUTPUT, report_data


class SharedWorkflowTests(unittest.TestCase):
    def test_one_modeling_and_evaluation_implementation(self):
        self.assertIs(benchmark.model_spec, modeling.model_spec)
        self.assertIs(benchmark.specifications, modeling.specifications)
        self.assertIs(benchmark.encode_features, modeling.encode_features)
        self.assertIs(benchmark.fit_model, modeling.fit_model)
        self.assertIs(benchmark.predict_proba, modeling.predict_proba)
        self.assertIs(benchmark.evaluate, evaluation.evaluate)
        self.assertIs(benchmark.paired, evaluation.paired)
        self.assertIs(full_history.aggregates, evaluation.aggregates)
        self.assertIs(trends_primary.rate_metrics, evaluation.rate_metrics)
        self.assertIs(robustness.remove_group, modeling.remove_group)

    def test_report_contains_only_active_archived_tables(self):
        payload = report_data()
        self.assertEqual(set(payload["models"]), {"product", "retention"})
        self.assertEqual(len(payload["robustness"]), 6)
        self.assertTrue(all(row["granularity"] == "weekly"
                            for bundle in payload["full"].values() for row in bundle["timeseries"]))
        self.assertEqual(len(payload["trend_index"]),
                         len(pd.read_csv(OUTPUT / "robustness/product_timeseries.csv")))
        for saved, shown in zip(pd.read_csv(OUTPUT / "robustness/product_timeseries.csv").itertuples(),
                                payload["trend_index"]):
            self.assertEqual(saved.n, shown["n"])
        for target in modeling.TASK_MODELS:
            for model in ("M0", "M2"):
                rows = [r for r in payload["trends"][target]["metrics"] if r["model"] == model]
                self.assertEqual({r["split"] for r in rows},
                                 {"full_history", "december_validation", "historical_fit", "january_holdout"})


if __name__ == "__main__":
    unittest.main()
