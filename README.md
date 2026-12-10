# Website behavioral analytics

This case investigates website behavior, engagement, purchases, and seven-day return using anonymized Google Merchandise Store GA4 events from November 2020 through January 2021. It asks how observed performance changed, which measured behaviors and visit history are associated with outcomes, and whether predictive relationships generalize to later months. Descriptive patterns and predictive associations motivate product hypotheses; intervention effects require experiments.

Download the [standalone dashboard](outputs/report.html) and open it in a web browser to explore the results without installing Python. On GitHub, use the file's Download raw file option. The source GA4 export is not included in Git.

## Supplementary documentation

[Statistical methodology (PDF)](docs/methodology.pdf)

Detailed mathematical formulations, analytical design,
model validation, robustness analysis, and discussion.

## Data and measurement

The supplied nested export contains **4,295,584 events**, from which the workflow reconstructs **360,129 sessions** and **270,154 observed cookies**. A cookie is not a verified person. Timestamp ties limit ordering within a timestamp. Engagement timing is incomplete and inconsistent; the primary ten-second outcome therefore uses a later page view more than ten seconds after entry, not GA4's standard engaged-session flag. Early November cart tracking is unreliable. Ordered-funnel analysis excludes November 1–24 from the comparable periods; November 25–30 is a six-day, higher-coverage subset. The principal comparison is December versus January. Transaction IDs and purchase amounts do not support settled-order or revenue claims. The return cohort requires complete seven-day follow-up. Acquisition fields indicate first acquisition, not every marketing exposure. None of these observational associations identifies a causal effect.

The input file's SHA-256 checksum, structural reference checks, and comparison with public source aggregates are documented in [outputs/reference/README.md](outputs/reference/README.md). The tracked [Google Trends input](inputs/google_trend.csv) is a retrospective, worldwide daily index for “Google merch,” normalized to 0–100; its download date and historical point-in-time availability are unknown.

## Analytical approach

1. **Check and reconstruct:** profile nested fields, duplicates, identities, event order and timing, purchases, and coverage; reconstruct sessions and validate cohort totals against source fingerprints.
2. **Define outcomes at explicit landmarks:** entry engagement and later session purchase use interior sessions at entry; product purchase uses sessions still at risk at the first product view; return uses the end of the first observed session with a mature seven-day window. These four denominators are distinct.
3. **Describe behavior:** compare observed rates, segments, lift, and outcome concentration; decompose traffic versus conversion and population composition versus within-segment rate change; inspect strictly ordered funnels, cumulative return curves, cohorts, browsing depth, and duration. The ordered funnel is a diagnostic separate from the primary entry-purchase KPI.
4. **Fit and validate:** select features available at each landmark, screen near-constant candidate predictors for product purchase and retention on training data only, transform skewed counts, encode categories, and use L2-regularized Logistic Regression as the primary interpretable model. Mature November fits are checked in December; mature pre-January refits are checked on January. The current behavioral model **M0** is compared with **M2**, which adds the prior-calendar-day Google Trends index on the same eligible cohort. `legacy_M2` is an older benchmark identifier and is not the current Trends model. The regularization choice is specified, not claimed to result from exhaustive tuning.
5. **Interpret and stress-test:** inspect discrimination, Log Loss, calibration, top-decile ranking, daily and weekly rate accuracy, adjusted odds ratios, and refitted feature-group ablation. Supplementary evidence includes historical XGBoost comparisons, parameter and lag sensitivity, temporal recalibration, subgroups, and cookie-bootstrap coefficient stability ranges. Bootstrap ranges are not confidence intervals.

| Outcome | Prediction landmark | Eligible / positive observations, full period |
|---|---|---:|
| Engagement 10s | Session entry | 354,655 / 131,790 |
| Purchase after entry | Session entry | 354,654 / 4,816 |
| Purchase after product view | First product view | 75,886 / 4,643 |
| Seven-day return | End of first observed session | 250,514 / 38,532 |

## Findings and interpretation

- Entry purchasing fell from **1.586%** in December to **0.950%** in January. In the exact symmetric count decomposition, the conversion component is **792 of 1,018 fewer purchasing sessions (77.8%)**; the traffic component is 226. This is accounting, not causal attribution.
- In the comparable ordered funnel, the product-to-cart transition fell from **8,057 / 27,971 (28.81%)** in December to **4,128 / 22,531 (18.32%)** in January, the largest adjacent-stage deterioration. These are tracked event transitions, not settled orders.
- Among non-buyers in the complete-follow-up retention cohort, observed seven-day return is **10.32%** after 0–1 page views and **30.69%** after 5+ views. More pages are associated with return; adding page views need not cause it.
- Visit history and behavioral counts contribute predictive information for purchase and return. In the full-period product-purchase M0 fit, the returning-visit marker has an adjusted odds ratio of **3.54** versus the reference, conditional on included covariates. It is an association, not an intervention effect.
- Engagement definitions disagree over time: the any-later-page-view rate rises from **42.00%** in December to **89.76%** in January, while the stricter ten-second rate falls from **36.30%** to **32.75%**. The ten-second January model has limited individual discrimination (**ROC-AUC 0.579** with M2).
- On matched January cohorts, M2 improves Log Loss and aggregate rate accuracy for all four outcomes, while individual ROC-AUC falls slightly versus M0. The retrospective Trends index may not have been available in the same form at prediction time.

**January temporal holdout, Behavioral + Search Interest (M2)**

| Outcome | N | Observed | Predicted | ROC-AUC | Log Loss | Top-decile lift |
|---|---:|---:|---:|---:|---:|---:|
| Engagement 10s | 115,528 | 32.747% | 37.487% | 0.579 | 0.625515 | 1.503× |
| Purchase after entry | 115,528 | 0.950% | 1.134% | 0.705 | 0.050486 | 3.345× |
| Purchase after product view | 22,527 | 4.674% | 4.952% | 0.743 | 0.173327 | 2.602× |
| Seven-day return | 71,583 | 12.708% | 13.439% | 0.710 | 0.351959 | 2.491× |

January is **retrospective temporal validation**, not untouched prospective production evaluation. The above M0/M2 comparisons use matched populations; the full-period counts above describe each complete analytical cohort.

## Decisions to test

Improve engagement timing, cart, and transaction tracking before using them as operational targets. Investigate product discovery and the product-to-cart deterioration by device and acquisition segment, then test specific product changes. Study high-quality browsing and visit-history differences without treating observed depth or duration as causal levers. Monitor outcome rates and model calibration over time; validate candidate interventions with randomized experiments.

## Repository map

```text
inputs/                 Tracked external Google Trends CSV
notebooks/analysis.ipynb  Review and interactive exploration
scripts/                Raw assessment, modeling, evaluation, experiments, report
outputs/                Saved aggregate results, reference evidence, dashboard
tests/                  Regression and workflow checks
requirements*.txt       Core and optional Notebook dependencies
```

`modeling.py` holds cohort preparation, feature specifications, and fitting; `evaluation.py` holds predictive metrics. `run.py` orchestrates the local workflow. `benchmark.py` preserves historical model-selection experiments, while `trends_primary.py` produces current matched M0/M2 evidence. `robustness.py` produces supplementary aggregates. The renderer combines saved evidence into a standalone HTML file.

## Getting started

The workflow was tested with Python 3.11 and the dependencies pinned in `requirements.txt`. Use the original supplied GA4 Parquet file, placed at `data/ga4_events.parquet`, or specify its absolute path. This case-specific reproduction checks the exact file checksum, schema, physical metadata, daily event counts, and analytical cohort totals. A different export may require new reference checks. Allow about 10 minutes for the complete local workflow; 16 GB of RAM and several GB of free disk space are recommended.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python scripts/run.py current --source data/ga4_events.parquet
```

The generated dashboard is `outputs/report.html`. Download or open the local HTML file directly in a browser.

### Reproducibility

| Command | Purpose |
|---|---|
| `python scripts/run.py current --source PATH` | Rebuild primary data, descriptive and model outputs, retaining the submitted supplementary experiment results. |
| `python scripts/run.py models` | Refit the historical benchmark specifications. |
| `python scripts/run.py robustness --trends inputs/google_trend.csv` | Rerun all seven supplementary experiment groups. |
| `python scripts/run.py all --source PATH` | Run primary and supplementary analyses, then regenerate the dashboard. |
| `python scripts/run.py report` | Regenerate the dashboard using saved output tables. |

The individual model and robustness stages require the analytical datasets generated by the main workflow. The tracked Trends CSV is used by default. Public BigQuery reconciliation is an independent optional source audit requiring additional dependencies and credentials; the local workflow does not require cloud access.

In the documented clean Python 3.11 run, all local stages completed in approximately 10 minutes, and current descriptive and matched Trends outputs reconciled byte for byte with the published baseline. The submitted benchmark and robustness aggregates preserve the originally published results; historical refits showed numerical differences under Python 3.11. Exact equality of every supplementary refit is therefore not asserted. Use `current` to preserve the published supplementary results, or run `all` in a separate working copy when comparing new refits with the submission. Reference files and externally obtained source checks are retained rather than regenerated.

### Notebook and tests

The [Notebook](notebooks/analysis.ipynb) defaults to review mode and product purchase. It reads saved evidence without requiring the raw GA4 file. Install its optional dependencies and verify execution:

```sh
python -m pip install -r requirements-notebook.txt
python scripts/verify_notebook.py --mode review
```

Open the Notebook in a Jupyter-compatible editor using the project Python environment. Interactive mode allows in-memory exploration of the raw input, candidate features, model specifications, and hyperparameters. It does not publish official results.

```sh
GA4_SOURCE=/absolute/path/to/ga4_events.parquet python scripts/verify_notebook.py --mode interactive
```

Full Notebook mode calls the complete local workflow and writes generated outputs.

After running `current` to construct the analytical datasets, execute the Python integration and regression tests. The dashboard tests require Node.js and the saved HTML.

```sh
PYTHONPATH=scripts python -m unittest discover -s tests -v
node --test tests/test_report.cjs
```

## Use of AI tools

ChatGPT and Codex assisted with implementation, debugging, refactoring, analysis review, and documentation. The analytical claims are tied to the saved outputs and the reproducibility checks reported for this submission.
