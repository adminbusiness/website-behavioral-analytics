"""Check recomputed aggregate results against frozen reference fixtures."""
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from benchmark import ROOT, TASKS, load_results


class RegressionTest(unittest.TestCase):
    def test_population_and_landmark_audit(self):
        assessment = ROOT / "outputs" / "assessment"
        totals = pd.read_csv(assessment / "cohort_reconciliation.csv").set_index("target")
        expected = {
            "retention": (250514, 38532), "engagement": (354655, 207009),
            "purchase": (354654, 4816), "product": (75886, 4643),
        }
        for target, (n, k) in expected.items():
            self.assertEqual(tuple(totals.loc[target, ["observations", "positives"]]), (n, k))
        audit = pd.read_csv(assessment / "landmark_checks.csv").set_index("target")
        self.assertEqual(set(audit.index), set(TASKS))
        self.assertTrue(audit[["missing_keys", "feature_mismatch", "label_clock_mismatch"]].eq(0).all().all())
        selections = {t: load_results(t)["selection"]["selected"] for t in TASKS}
        self.assertEqual(selections, dict(product="boosting", retention="boosting", purchase="legacy_M2",
                                          engagement="legacy_M2", engagement_10s="legacy_M2"))

    def test_metrics_and_paired_intervals(self):
        fixture = Path(__file__).with_name("fixtures")
        results = [load_results(target) for target in TASKS]
        for table, keys in [
            ("metrics", ["target", "model", "period"]),
            ("challenges", ["target", "model", "period", "category", "reference"]),
        ]:
            with self.subTest(table=table):
                expected = pd.read_csv(fixture / f"regression_{table}.csv").set_index(keys).sort_index()
                actual = pd.concat([r[table] for r in results]).set_index(keys).sort_index()
                pd.testing.assert_index_equal(actual.index, expected.index)
                counts = [c for c in expected if pd.api.types.is_integer_dtype(expected[c])]
                pd.testing.assert_frame_equal(actual[counts], expected[counts])
                # Float tolerances allow differences in linear algebra and calibration optimization.
                np.testing.assert_allclose(actual[expected.columns], expected, atol=1e-8, rtol=1e-6,
                                           equal_nan=True)
