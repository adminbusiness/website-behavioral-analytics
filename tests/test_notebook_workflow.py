"""Keep the notebook's full refresh canonical and its exploration read-only."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd

import investigate
import modeling
import run


ROOT = Path(__file__).resolve().parents[1]


class NotebookWorkflowTests(unittest.TestCase):
    def test_current_refresh_order_and_trends_path(self):
        source = ROOT / "data/ga4_events.parquet"
        trends = ROOT / "inputs/google_trend.csv"
        argv = ["run.py", "current", "--source", str(source)]
        with patch.object(sys, "argv", argv), patch.object(run, "raw_stages") as raw, \
             patch.object(run.subprocess, "run") as execute, patch.object(run.os, "chdir"):
            run.main()
        raw.assert_called_once_with(source)
        commands = [call.args[0] for call in execute.call_args_list]
        self.assertEqual([Path(command[1]).name for command in commands],
                         ["behavior.py", "full_descriptive.py", "period_descriptive.py",
                          "full_history.py", "trends_primary.py", "render_report.py"])
        self.assertEqual(commands[-2][-2:], ["--trends", str(trends)])
        self.assertTrue(all(call.kwargs == {"cwd": ROOT, "check": True}
                            for call in execute.call_args_list))

    def test_notebook_uses_shared_modules_without_interactive_publication(self):
        notebook = json.loads((ROOT / "notebooks/analysis.ipynb").read_text())
        setup = "".join(notebook["cells"][1]["source"])
        trends = "".join(notebook["cells"][-1]["source"])
        self.assertIn("from modeling import", setup)
        self.assertIn("from evaluation import paired, ranking", setup)
        self.assertIn("from benchmark import load_results", setup)
        self.assertIn("'modeling', 'evaluation', 'benchmark'", setup)
        self.assertIn("'all'", setup)
        self.assertIn("'--trends', str(TRENDS_SOURCE)", setup)
        self.assertNotIn("raw_stages(SOURCE)", setup)
        self.assertNotIn("run_trends_primary", trends)

    def test_interactive_and_saved_dataset_share_preparation(self):
        self.assertIs(investigate.prepare_dataset, modeling.prepare_dataset)
        frame = pd.DataFrame({"index_ts": [2_000_000, 1_000_000],
                              "mature_ts": [4_000_000, 3_000_000],
                              "cookie_key": ["b", "a"], "visit_number": [2, 1],
                              "y": [0, 0], "y_after_10s": [1, 0]})
        result = modeling.prepare_dataset(frame.copy(), "engagement_10s")
        self.assertEqual(result.y.tolist(), [0, 1])
        self.assertEqual(result.cookie_key.tolist(), ["a", "b"])
        self.assertEqual(result.index_time.tolist(), list(pd.to_datetime([1, 2], unit="s")))
        self.assertEqual(result.mature_time.tolist(), list(pd.to_datetime([3, 4], unit="s")))


if __name__ == "__main__":
    unittest.main()
