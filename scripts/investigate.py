"""Small in-memory entry points for the technical notebook."""
from pathlib import Path
import tempfile

import duckdb
import pandas as pd

from build_analytical import build
from profile_ga4 import prepare, stage, summarize
from modeling import fit_model, predict_proba, prepare_dataset, remove_group
from evaluation import evaluate, paired


def open_events(source):
    if not Path(source).is_file():
        raise FileNotFoundError(f"Raw export missing at {source}. Set SOURCE in the notebook.")
    db = duckdb.connect(config={"threads": 1, "memory_limit": "5GB"})
    db.read_parquet(str(source)).create_view("events")
    return db


def raw_diagnostics(db, source):
    """Reuse the complete profiling SQL on one staged source, returning compact tables."""
    if not db.execute("SELECT count(*) FROM information_schema.tables WHERE table_name='raw'").fetchone()[0]:
        stage(db, source)
        prepare(db)
    with tempfile.TemporaryDirectory(prefix="ga4-explore-") as directory:
        destination = Path(directory)
        summarize(db, source, destination)
        return {p.stem: pd.read_csv(p) for p in destination.glob("*.csv")}


def build_dataset(db, source, target):
    """Build the existing point-in-time cohorts once and return the selected table."""
    if target not in {"retention", "purchase", "product", "engagement", "engagement_10s"}:
        raise ValueError(f"Unknown target: {target}")
    if not db.execute("SELECT count(*) FROM information_schema.schemata WHERE schema_name='analysis'").fetchone()[0]:
        db.execute("CREATE SCHEMA analysis")
        db.execute("SET schema='analysis'")
        try:
            with tempfile.TemporaryDirectory(prefix="ga4-cohorts-") as directory:
                path = Path(directory)
                staged = bool(db.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='main' AND table_name='raw'").fetchone()[0])
                build(db, source, local=path, out=path, staged=staged)
        except Exception:
            db.execute("SET schema='main'")
            db.execute("DROP SCHEMA analysis CASCADE")
            raise
        db.execute("SET schema='main'")
    table = "engagement" if target == "engagement_10s" else target
    df = db.sql(f"SELECT * FROM analysis.{table}").df()
    return prepare_dataset(df, target)


def evaluate_predictions(data, probabilities, baseline):
    metrics, curves = evaluate(data, probabilities, baseline, diagnostics=True)
    return pd.DataFrame([metrics]), {name: pd.DataFrame(rows) for name, rows in curves.items()}


def ablate(train, validation, spec, groups, **hyperparameters):
    full = predict_proba(fit_model(train, spec, **hyperparameters), validation)
    rows = []
    for name, removed in groups.items():
        reduced = remove_group(spec, removed)
        p = predict_proba(fit_model(train, reduced, **hyperparameters), validation)
        comparison = paired(validation, p, full)
        rows.append(dict(group=name, delta_log_loss=comparison.pop("loss_improvement"), **comparison))
    return pd.DataFrame(rows)
