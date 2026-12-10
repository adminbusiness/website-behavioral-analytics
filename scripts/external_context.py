"""Optional, point-in-time calendar and Google Trends context."""
from pathlib import Path

import pandas as pd

EVENTS = pd.to_datetime(["2020-11-26", "2020-11-27", "2020-11-30",
                         "2020-12-25", "2021-01-01"])


def load_trends(path):
    """Read the downloaded daily, worldwide Google merch interest index."""
    path = Path(path)
    if not path.is_file():
        return None
    rows = pd.read_csv(path, skiprows=2)
    if list(rows.columns) != ["Day", "Google merch: (Worldwide)"]:
        raise ValueError("Expected daily Google merch, Worldwide Trends export")
    dates = pd.to_datetime(rows.Day, errors="raise")
    if dates.duplicated().any() or not dates.is_monotonic_increasing:
        raise ValueError("Trends dates must be unique and ordered")
    values = pd.to_numeric(rows.iloc[:, 1].replace("<1", 0), errors="coerce")
    if values.isna().any() or not values.between(0, 100).all():
        raise ValueError("Trends interest must be within 0..100; suppressed/missing values need review")
    return pd.Series(values.to_numpy(dtype=float), index=dates, name="google_merch_interest")


def add_context(data, trends=None, lags=(1,), window=2):
    """Join only completed prior dates to the prediction landmark, never labels."""
    result = data.copy()
    dates = pd.to_datetime(result.index_time).dt.normalize()
    distance = pd.concat([(dates - event).dt.days.abs() for event in EVENTS], axis=1).min(axis=1)
    result["shopping_event_window"] = distance.le(window).astype(int)
    signed = pd.concat([(event - dates).dt.days for event in EVENTS], axis=1)
    result["signed_days_to_nearest_shopping_event"] = signed.to_numpy()[range(len(signed)), signed.abs().to_numpy().argmin(axis=1)]
    if trends is not None:
        for lag in lags:
            if lag < 1:
                raise ValueError("Trends must lag the prediction landmark by at least one day")
            result[f"google_merch_interest_lag{lag}"] = (dates - pd.Timedelta(days=lag)).map(trends).to_numpy()
    return result
