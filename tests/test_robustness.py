import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import robustness


class StageSafetyTest(unittest.TestCase):
    def test_external_execution_copies_specification_before_fitting(self):
        class FitReached(Exception):
            pass

        frame = pd.DataFrame({
            'index_time': pd.to_datetime(['2020-11-02']),
            'y': [0],
            'google_merch_interest_lag1': [50.0],
            'shopping_event_window': [False],
        })
        splits = {key: frame for key in ('train', 'validation', 'refit', 'out_of_time')}
        series = pd.Series([50.0], index=pd.to_datetime(['2020-11-02']))
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(robustness, 'OUT', Path(directory)), \
             patch.object(robustness, 'load_trends', return_value=series), \
             patch.object(robustness, 'load_dataset', return_value=frame), \
             patch.object(robustness, 'add_context', return_value=frame), \
             patch.object(robustness, 'partitions', return_value=splits), \
             patch.object(robustness, 'specifications', return_value={'behavioral': {'flags': []}}), \
             patch.object(robustness, 'fit_model', side_effect=FitReached) as fit:
            with self.assertRaises(FitReached):
                robustness.run('product', 'trends.csv', stages=('external',))
            fit.assert_called_once()

    def test_partial_run_preserves_other_outputs(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(robustness,'OUT',Path(directory)):
            path = Path(directory) / 'retention_metrics.csv'
            path.write_text('verified,results\n1,2\n')
            robustness.save_results('retention', {'parameters':[{'C':1}], 'effects':[], 'failures':[]}, ['parameters'])
            self.assertEqual(path.read_text(),'verified,results\n1,2\n')
            self.assertEqual(pd.read_csv(Path(directory)/'retention_parameters.csv').C.tolist(),[1])
