"""Join interpretation and treatment decisions to measured anomaly denominators."""
import pandas as pd

# Labels refer to boolean predicates in assess_support.session_audit.
POLICY = {
    "debug_marker": ("At least one debug_mode=1 event","retain","No provenance for filtering this marker; exclusion selects sessions","tracking_values"),
    "empty_referrer": ("At least one present referrer parameter lacks a string value","flag","Keep missing distinct from direct acquisition; exposure unverified","parameter_keys"),
    "no_view_category": ("First product timestamp lacks recorded category among product-view sessions","retain unknown group","Show missing list/category separately; category-selected rates differ","commerce_events"),
    "multi_view_category": ("First product timestamp contains more than one category label","pool multiple labels","One stage observation per session; a single SKU-to-category join can multiply rows","commerce_events"),
    "shared_sid": ("Same bare session ID under multiple cookies","correct key","Group by cookie and session ID","session_ids"),
    "no_start": ("Keyed session has no session_start","retain","Use first observed timestamp; a marker-only rule loses sessions","session_integrity"),
    "multiple_starts": ("Repeated session_start within key","retain","Count one keyed session; splitting at every marker inflates visits","session_integrity"),
    "number_anomaly": ("Next observed ordinal fails to advance exactly one","flag","Order distinct keys by time; never manufacture missed visits","session_integrity"),
    "first_marker_disagreement": ("First-visit presence disagrees with observed first session or repeats within session","restrict scope","Use first observed; compare acquisition-proxy cohort","retention_sensitivity"),
    "future_touch": ("At least one first-touch stamp later than its event","flag","Exclude affected touch stamps from tenure calculations","first_visit"),
    "missing_first_touch": ("Session has no observed first-touch value","flag","Separate unknown tenure; avoid inferring new cookie","first_visit"),
    "mixed_device_cookie": ("Cookie has several recorded device classes across all its events","restrict scope","Use event/entry context; this retrospective audit flag is unsuitable for scoring","context_integrity"),
    "masked_medium": ("Entry acquisition medium is a known mask","retain as category","Compare masked cells; no imputed channel or attribution","contexts"),
    "timestamp_tie": ("Multiple events in one session share a timestamp","group ties","Use strictly later groups; sequence inside group unidentified","event_ties"),
    "overlap": ("Next session starts by current session end","exclude ambiguous return index","Apply exclusion only to mature first-session retention; retain event census","retention_eligibility"),
    "immature_week": ("First observed session lacks seven full days","exclude from binary label","Use mature cohort or censor in a duration analysis","retention_eligibility"),
    "timing_missing": ("Session contains zero populated timing increments","retain missing","Keep missing indicator; compare below/above thresholds only where recorded","engagement_sessions"),
    "timer_exceeds_span": ("Timing sum exceeds observed span among timed sessions","restrict scope","Use timer as reported; compare depth and span; no attention estimate","engagement_sessions"),
    "positive_entry_flag": ("Positive session_engaged at earliest timestamp","exclude predictor","Preserve raw flags for audits; compare later activity as endpoint","entry_flags"),
    "rapid_last_page": ("Last later page view within ten seconds of entry among sessions with a later view","test alternative definition","Compare strict and delayed endpoints by month before interpreting engagement","entry_outcomes"),
    "cart_gap_date": ("Session starts on an export date with zero carts","restrict funnel","Retain visits; compare covered-period cart count added to same baseline","calendar_integrity"),
    "conflicting_order": ("At least one usable struct and string parameter order ID disagree","restrict scope","Count purchasing sessions; compare ID-specific uniqueness","purchase_fields"),
    "missing_order": ("At least one purchase lacks a parameter ID","flag","Retain purchase-event occurrence; report unattributable order rows","purchase_fields"),
    "zero_usd_missing_local": ("At least one zero-USD purchase lacks a local amount","restrict scope","Report gross logged values only; require external settlement data","purchase_fields"),
    "repeated_struct_order": ("Purchase struct ID appears on multiple purchase rows","sensitivity","Compare joins by the two representations; avoid global deduplication","purchase_transactions"),
    "repeated_param_order": ("Normalized parameter ID appears on multiple purchase rows","sensitivity","Compare identified-order counts and purchase-session endpoints","purchase_transactions"),
    "extreme_quantity": ("Attached quantity negative or above signed 32-bit maximum among sessions with item lists","flag","Keep raw quantity; inspect event-specific totals with and without flagged values","purchase_items")}


def register(out):
    slices=pd.read_csv(out/"anomaly_slices.csv")
    totals=slices[slices.month=="all"].copy()
    assert set(totals.issue)==set(POLICY)
    for i,r in totals.iterrows():
        meaning,action,treatment,source=POLICY[r.issue]
        totals.loc[i,["verified_condition","action","impact_and_treatment","evidence"]]=[meaning,action,treatment,"outputs/data_profile/"+source+".csv"]
    totals["distribution"]="outputs/assessment/anomaly_slices.csv"
    totals["sensitivity"]="outputs/assessment/anomaly_sensitivity.csv"
    totals["sensitivity_interpretation"]="Compare affected and unaffected label-eligible strata within issue denominator. Descriptive exclusion sensitivity; no treatment effect."
    # Categories describe the evidence for the observation, not an inferred logging cause.
    origins = {
        "timestamp_tie": ("expected GA4 characteristic / historical schema",
                          "Same-request events can tie. The sample lacks the modern batch keys. The cause of any particular tie is unknown."),
        "shared_sid": ("identifier semantics", "Bare session identifiers can recur across cookies. The composite key is required."),
        "immature_week": ("observation boundary", "The end of the supplied export truncates the seven-day horizon."),
        "overlap": ("unresolved clock relationship", "Observed session intervals overlap or touch. Clock, identity and session-generation causes remain unknown."),
        "masked_medium": ("placeholder category", "The recorded mask pools unknown acquisition values. Its case-specific assignment rule is unknown."),
        "empty_referrer": ("present key with missing payload", "The typed slots are empty. Navigation, suppression and upstream conversion are unresolved."),
        "timing_missing": ("missing measurement", "No increment recorded. Neither attention nor the reason for missingness is observed."),
        "cart_gap_date": ("temporal coverage change", "The same zero-cart dates occur in the public BigQuery census. The original-site behavior, source tagging and obfuscation contributions are unknown."),
        "rapid_last_page": ("recorded temporal pattern", "Short gaps are observed. Batching, page tagging, traffic changes and obfuscation cannot be separated."),
        "mixed_device_cookie": ("identity consistency unresolved", "Device labels vary within a pseudonym. The true browser and identity mapping are unavailable."),
        "first_marker_disagreement": ("observation boundary or unresolved identity", "Left truncation can separate first observed from true acquisition. Other causes remain unresolved."),
        "conflicting_order": ("unresolved transaction linkage", "The fields disagree in this extract. Neither an obfuscation rule nor the actual order identifier has been established."),
        "positive_entry_flag": ("derived flag availability", "The classification is present at the first exported clock group. Its live computation and delivery time are unknown.")
    }
    default = ("unresolved origin", "Verified in the extract. Source event generation, obfuscation and upstream conversion have not been independently distinguished.")
    totals["evidence_class"] = [origins.get(issue, default)[0] for issue in totals.issue]
    totals["origin"] = [origins.get(issue, default)[1] for issue in totals.issue]
    totals.drop(columns=["month","device","medium","depth"]).to_csv(out/"anomaly_register.csv",index=False)
