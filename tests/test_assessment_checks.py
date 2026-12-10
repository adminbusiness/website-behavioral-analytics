"""Regression tests for single and multi-file evidence references."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from assessment_checks import check_evidence_references


class EvidenceReferencesTest(unittest.TestCase):
    def test_single_and_multiple_references(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            first, second = out / "first.txt", out / "second.txt"
            first.touch()
            second.touch()
            pd.DataFrame({"available_evidence": [str(first), f" {first}; {second} ", None]}).to_csv(
                out / "evidence.csv", index=False)
            check_evidence_references(out)

    def test_missing_second_reference_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            first, missing = out / "first.txt", out / "missing.txt"
            first.touch()
            pd.DataFrame({"evidence": [f"{first}; {missing}"]}).to_csv(out / "evidence.csv", index=False)
            with self.assertRaisesRegex(AssertionError, "missing.txt"):
                check_evidence_references(out)
