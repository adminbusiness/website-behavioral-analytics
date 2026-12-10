"""Full-eligible-population descriptive segments from analytical Parquets."""
import numpy as np
import pandas as pd

from behavior import behavior_segments, segment_table
from modeling import ROOT, load_dataset, partitions

OUT = ROOT / "outputs/full_history"
TARGETS = ("engagement_10s", "purchase", "product", "retention")


def segment_rows(frame, target, duration_threshold=None):
    dimensions = {"device": frame.device.fillna("Unknown"),
                  "continent": frame.continent.fillna("Unknown"),
                  "medium": frame.medium.fillna("Unknown"),
                  "historical_visit": frame.prior_number.gt(0).map({True: "GA4 returning-visit marker", False: "No GA4 returning-visit marker"}),
                  "behavior": behavior_segments(frame, target)}
    if target == "retention":
        duration_threshold = (partitions(frame)["train"].span_seconds.median()
                              if duration_threshold is None else duration_threshold)
        depth = pd.cut(frame.views, [-1, 1, 4, np.inf], labels=["0–1", "2–4", "5+"])
        duration = np.where(frame.span_seconds.gt(duration_threshold), "long", "short")
        dimensions["depth_duration"] = depth.astype(str) + " / " + duration
    rows = []
    for dimension, labels in dimensions.items():
        stats = segment_table(frame, labels)
        rows.extend(stats.assign(target=target, period="all", dimension=dimension,
                                 duration_threshold=duration_threshold).to_dict("records"))
    return rows


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True, parents=True)
    for target in TARGETS:
        frame = load_dataset(target)
        pd.DataFrame(segment_rows(frame, target)).to_csv(OUT / f"{target}_segments.csv", index=False)
