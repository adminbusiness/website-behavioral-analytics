"""Maturity-restricted descriptive segments for all four current outcomes."""
import pandas as pd

from modeling import ROOT, load_dataset, partitions
from full_descriptive import segment_rows

OUT = ROOT / "outputs/assessment/period_segments.csv"
TARGETS = ("engagement_10s", "purchase", "product", "retention")
PERIODS = ("train", "validation", "out_of_time")


def build_rows():
    rows = []
    for target in TARGETS:
        parts = partitions(load_dataset(target))
        threshold = parts["train"].span_seconds.median() if target == "retention" else None
        for period in PERIODS:
            rows.extend({**row, "period": period} for row in segment_rows(parts[period], target, threshold))
    return rows


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(build_rows()).to_csv(OUT, index=False)
