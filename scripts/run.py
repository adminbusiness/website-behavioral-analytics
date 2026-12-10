"""Run the complete case or resume from an independently runnable stage."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "ga4_events.parquet"
TRENDS_SOURCE = ROOT / "inputs" / "google_trend.csv"

STAGES = {
    "profile": "profile_ga4.py",
    "build": "build_analytical.py",
    "assess": "assess_support.py",
    "behavior": "behavior.py",
    "models": "benchmark.py",
    "full_descriptive": "full_descriptive.py",
    "period_descriptive": "period_descriptive.py",
    "full_history": "full_history.py",
    "trends": "trends_primary.py",
    "robustness": "robustness.py",
    "report": "render_report.py",
}
RAW_STAGES = {"profile", "build", "assess"}


def raw_stages(source):
    """Reuse one staged raw table for profiling, landmark construction and assessment."""
    from assess_support import assess, require_inputs
    from build_analytical import build
    from profile_ga4 import prepare, profile, scratch_database, stage, verify_digest

    digest = verify_digest(source)
    started = perf_counter()
    with scratch_database() as db:
        print("Running profile", flush=True)
        stage(db, source)
        prepare(db)
        profile(db, source)
        print(f"Completed profile in {perf_counter() - started:.1f}s", flush=True)
        started = perf_counter()
        print("Running build", flush=True)
        db.execute("CREATE SCHEMA landmarks")
        db.execute("SET schema='landmarks'")
        build(db, source, staged=True, digest=digest)
        db.execute("SET schema='main'")
        db.execute("DROP SCHEMA landmarks CASCADE")
        print(f"Completed build in {perf_counter() - started:.1f}s", flush=True)
        started = perf_counter()
        print("Running assess", flush=True)
        require_inputs(digest)
        assess(db)
        print(f"Completed assess in {perf_counter() - started:.1f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", nargs="?", choices=("all", "current", *STAGES), default="all")
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--trends", type=Path, default=TRENDS_SOURCE,
                        help="Daily Google Trends CSV for the trends or all stage")
    parser.add_argument("--target", action="append", choices=("product", "retention", "purchase", "engagement", "engagement_10s"))
    args = parser.parse_args()
    if args.target and args.stage not in {"models", "robustness"}:
        parser.error("--target is only available for the models or robustness stage")
    if args.stage == "robustness" and args.target and set(args.target) - {"product", "retention"}:
        parser.error("robustness supports only product and retention")
    source = args.source.resolve()
    trends_source = args.trends.resolve()
    # Raw SQL references the repository's local artifacts. Resolve the user's input first.
    os.chdir(ROOT)
    if args.stage in ("all", "current"):
        raw_stages(source)
        stages = [stage for stage in STAGES if stage not in RAW_STAGES
                  and (args.stage == "all" or stage not in {"models", "robustness"})]
    else:
        stages = [args.stage]
    for stage in stages:
        command = [sys.executable, str(ROOT / "scripts" / STAGES[stage])]
        if stage in RAW_STAGES:
            command.extend(["--source", str(source)])
        if stage == "models":
            for target in args.target or []:
                command.extend(["--target", target])
        if stage == "trends":
            command.extend(["--trends", str(trends_source)])
        if stage == "robustness":
            command.extend(["--trends", str(trends_source)])
            for target in args.target or []:
                command.extend(["--target", target])
            for experiment in ("external", "parameters", "ablation", "lags",
                               "recalibration", "subgroups", "bootstrap"):
                command.extend(["--stage", experiment])
        print(f"Running {stage}", flush=True)
        started = perf_counter()
        subprocess.run(command, cwd=ROOT, check=True)
        print(f"Completed {stage} in {perf_counter() - started:.1f}s", flush=True)


if __name__ == "__main__":
    main()
