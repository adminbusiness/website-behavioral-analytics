import tempfile
import unittest
from pathlib import Path

import pandas as pd

from external_context import add_context, load_trends
from benchmark import fit_model, model_spec, preprocessing_inputs
from robustness import remove_group


class ExternalContextTest(unittest.TestCase):
    def test_signed_external_and_removal(self):
        train = pd.DataFrame({'views': [-1, 2, 4, 8]*10,
                              'signed_days_to_nearest_shopping_event': [-3, -1, 1, 3]*10,
                              'google_merch_interest_lag1': [20,30,40,50]*10, 'y': [0,1,0,1]*10})
        spec = model_spec(context=[], counts=['views'], external=['signed_days_to_nearest_shopping_event', 'google_merch_interest_lag1'], transform='log1p')
        inputs = preprocessing_inputs(train,spec,0)
        self.assertEqual(inputs.signed_days_to_nearest_shopping_event.iloc[0], -3)
        self.assertEqual(inputs.views.iloc[0], 0)
        reduced = fit_model(train,remove_group(spec,['google_merch_interest_lag1']),C=.1)
        self.assertFalse(any('google_merch' in name for name in reduced['feature_names']))
        self.assertEqual(reduced['estimator'].C,.1)

    def test_strict_lag_and_missing_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trends.csv"
            path.write_text("Category: All categories\n\nDay,Google merch: (Worldwide)\n2020-11-26,40\n2020-11-27,50\n")
            series = load_trends(path)
            data = pd.DataFrame({"index_time": pd.to_datetime(["2020-11-26", "2020-11-27", "2020-11-28"]),
                                 "mature_time": pd.to_datetime(["2021-01-01"] * 3)})
            result = add_context(data, series)
            self.assertTrue(pd.isna(result.google_merch_interest_lag1.iloc[0]))
            self.assertEqual(result.google_merch_interest_lag1.iloc[1:].tolist(), [40, 50])
            self.assertEqual(result.shopping_event_window.tolist(), [1, 1, 1])
            self.assertEqual(result.signed_days_to_nearest_shopping_event.tolist(), [0, 0, -1])
            with self.assertRaises(ValueError):
                add_context(data, series, lags=(0,))

    def test_target_allowlist_rejects_future_field(self):
        train = pd.DataFrame({"y": [0, 1]})
        with self.assertRaisesRegex(ValueError, "unavailable at landmark"):
            fit_model(train, model_spec(context=["future_purchase"], target="retention"))


if __name__ == "__main__":
    unittest.main()
