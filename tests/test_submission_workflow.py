"""Guard the submitted refresh order and its formerly missing robustness stage."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import run


class SubmissionWorkflowTest(unittest.TestCase):
    def commands(self, stage):
        calls = []
        with patch.object(sys, 'argv', ['run.py', stage, '--source', '/tmp/raw.parquet',
                                        '--trends', '/tmp/trends.csv']), \
             patch.object(run, 'raw_stages'), \
             patch.object(run.subprocess, 'run', side_effect=lambda command, **_: calls.append(command)):
            run.main()
        return calls

    def test_all_refreshes_robustness_before_report(self):
        commands = self.commands('all')
        names = [Path(command[1]).stem for command in commands]
        self.assertLess(names.index('trends_primary'), names.index('robustness'))
        self.assertLess(names.index('robustness'), names.index('render_report'))
        robustness = commands[names.index('robustness')]
        self.assertEqual(Path(robustness[robustness.index('--trends') + 1]),
                         Path('/tmp/trends.csv').resolve())
        self.assertEqual(set(robustness[i + 1] for i, value in enumerate(robustness[:-1])
                             if value == '--stage'),
                         {'external', 'parameters', 'ablation', 'lags', 'recalibration',
                          'subgroups', 'bootstrap'})

    def test_current_preserves_frozen_model_and_robustness_outputs(self):
        names = [Path(command[1]).stem for command in self.commands('current')]
        self.assertNotIn('benchmark', names)
        self.assertNotIn('robustness', names)
        self.assertEqual(names[-1], 'render_report')

    def test_robustness_command_runs_every_supported_experiment(self):
        command, = self.commands('robustness')
        self.assertEqual(Path(command[1]).name, 'robustness.py')
        self.assertEqual(sum(value == '--stage' for value in command), 7)
