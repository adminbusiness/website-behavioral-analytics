"""Reconcile analytical landmarks and measure how item quantities affect totals."""
from pathlib import Path
import pandas as pd
from profile_ga4 import save_query


def check(db,out):
    save_query(db,out,"item_quantities","""WITH lines AS (
      SELECT event_name,substr(event_date,1,6) AS month,unnest(items) AS i FROM raw)
      SELECT month,event_name,count(*) AS lines,count(i.quantity) AS populated,
      countif(i.quantity<0) AS negative,countif(i.quantity>2147483647) AS above_int32,
      sum(i.quantity) AS reported_sum,sum(i.quantity) FILTER(i.quantity BETWEEN 0 AND 2147483647) AS sensitivity_sum,
      median(i.quantity) AS median,max(i.quantity) AS maximum FROM lines GROUP BY ALL ORDER BY month,event_name""")
    db.execute("""CREATE TEMP TABLE prefix AS
      SELECT a.cookie_key,a.visit,landmark,
        countif(e.name='page_view') AS views,countif(e.name='view_item') AS products,countif(e.name='scroll') AS scrolls,
        countif(e.name='view_promotion') AS promos,countif(e.name='view_search_results') AS searches,
        sum(e.et) FILTER(e.name<>'add_to_cart')/1000.0 AS timed_seconds,
        count(e.et) FILTER(e.name<>'add_to_cart')=0 AS all_timing_missing,
        countif(e.name<>'add_to_cart' AND e.et IS NULL)>0 AS any_timing_missing,
        countif(e.name='purchase')>0 AS bought,
        countif(e.name='first_visit' AND e.ts=a.start_ts)>0 AS first_marker,
        max(e.snum) FILTER(e.ts=a.start_ts)>1 AS prior_number,
        CASE WHEN count(DISTINCT e.device_type) FILTER(e.ts=a.start_ts)>1 THEN 'mixed'
             ELSE coalesce(min(e.device_type) FILTER(e.ts=a.start_ts),'missing') END AS device,
        CASE WHEN count(DISTINCT r.traffic_source.medium) FILTER(e.ts=a.start_ts)>1 THEN 'mixed'
             ELSE coalesce(min(r.traffic_source.medium) FILTER(e.ts=a.start_ts),'missing') END AS medium,
        CASE WHEN count(DISTINCT r.geo.continent) FILTER(e.ts=a.start_ts)>1 THEN 'mixed'
             ELSE coalesce(min(r.geo.continent) FILTER(e.ts=a.start_ts),'missing') END AS continent
      FROM ev e JOIN audit a USING(uid,sid) JOIN raw r ON r.file_row_number=e.rn
      CROSS JOIN (VALUES ('entry'),('end'),('product')) t(landmark)
      WHERE e.ts<=CASE landmark WHEN 'entry' THEN a.start_ts WHEN 'end' THEN a.end_ts ELSE a.item_ts END
      GROUP BY a.cookie_key,a.visit,landmark""")
    rows = []
    interior = "a.date>DATE '2020-11-01' AND a.end_date<DATE '2021-01-31'"
    specs = [
        ("retention", "retention", "end", "end_ts", "end_ts+604800000000", "y",
         "next_start<=end_ts+604800000000", """a.visit=1 AND a.end_ts+604800000000<=(SELECT max(ts) FROM ev)
         AND (next_start IS NULL OR next_start>end_ts)""",
         " OR d.span_seconds IS DISTINCT FROM (a.end_ts-a.start_ts)/1e6"),
        ("purchase", "purchase", "entry", "start_ts", "end_ts", "y",
         "first_buy>start_ts", interior + " AND (first_buy IS NULL OR first_buy>start_ts)", ""),
        ("engagement", "engagement", "entry", "start_ts", "end_ts", "y", "last_page>start_ts", interior, ""),
        ("engagement_10s", "engagement", "entry", "start_ts", "end_ts", "y_after_10s",
         "last_page>start_ts+10000000", interior, ""),
        ("product", "product", "product", "item_ts", "end_ts", "y", "first_buy>item_ts",
         interior + " AND item_ts IS NOT NULL AND (first_buy IS NULL OR first_buy>item_ts)",
         " OR d.elapsed_seconds IS DISTINCT FROM (a.item_ts-a.start_ts)/1e6"),
    ]
    for target, table, cut, index, maturity, outcome, label, population, extra in specs:
        cols = ("device medium continent views products scrolls promos searches timed_seconds "
                "first_marker prior_number all_timing_missing any_timing_missing").split()
        if target == "retention":
            cols.append("bought")
        mismatch = " OR ".join(f"d.{c} IS DISTINCT FROM p.{c}" for c in cols)
        row = db.execute(f"""WITH expected AS (SELECT * FROM audit a WHERE {population})
          SELECT count(*) n,countif(d.cookie_key IS NULL OR a.cookie_key IS NULL OR p.cookie_key IS NULL) missing_keys,
          countif(({mismatch}) OR weekday IS DISTINCT FROM dayofweek(make_timestamp(start_ts))::varchar
             OR hour_block IS DISTINCT FROM (hour(make_timestamp(start_ts))//4)::varchar {extra}) feature_mismatch,
          countif(d.{outcome} IS DISTINCT FROM coalesce({label},false)::INT
             OR d.index_ts IS DISTINCT FROM {index} OR d.mature_ts IS DISTINCT FROM {maturity}) label_clock_mismatch
          FROM expected a FULL JOIN read_parquet('data/analytical/{table}.parquet') d
            ON a.cookie_key=d.cookie_key AND a.visit=d.visit_number
          LEFT JOIN prefix p ON p.cookie_key=a.cookie_key AND p.visit=a.visit AND p.landmark=?""",
          [cut]).fetchone()
        assert row[1:] == (0,0,0), (target,row)
        rows.append((target,*row))
    pd.DataFrame(rows,columns="target rows missing_keys feature_mismatch label_clock_mismatch".split()).to_csv(out/"landmark_checks.csv",index=False)


def reconcile(out):
    """Check that the reported partitions add back to the original event-time populations."""
    root=Path("outputs")
    support=pd.read_csv(out/"statistical_support.csv")
    totals=support[support.dimension=="all"].groupby("outcome")[["observations","positives"]].sum()
    checks=pd.read_csv(out/"landmark_checks.csv").set_index("target")
    expected=pd.read_csv(root/"data_profile"/"entry_outcomes.csv").iloc[0]
    ret=pd.read_csv(root/"data_profile"/"retention_eligibility.csv").query("horizon_days==7").iloc[0]
    product=pd.read_csv(out/"product_landmark.csv").sum(numeric_only=True)
    for target,pair in {"retention":(ret.eligible,ret.returned),
                        "purchase":(expected.at_risk_purchase_sessions,expected.later_purchase_sessions),
                        "engagement":(expected.interior_sessions,expected.later_pageview_sessions),
                        "product_purchase":(product.at_risk,product.subsequent_purchases)}.items():
        assert tuple(totals.loc[target])==pair,target
        check_target = "product" if target == "product_purchase" else target
        assert checks.loc[check_target, "rows"] == pair[0]
        groups=support[support.outcome==target].groupby("dimension")[["observations","positives"]].sum()
        assert (groups.to_numpy()==pair).all(),target
    funnel=pd.read_csv(out/"ordered_funnel.csv").sum(numeric_only=True)
    for label,before,after in [("entry to product","sessions","product"),("product to cart","product","then_cart"),
                               ("cart to checkout","then_cart","then_checkout"),("checkout to purchase","then_checkout","then_purchase")]:
        stage=support[support.outcome==label].groupby("dimension")[["observations","positives"]].sum()
        assert (len(stage)==2 and (stage.to_numpy()==[funnel[before],funnel[after]]).all()),label
    assert (support.observations==support.positives+support.negatives).all()
    assert (support.cookies<=support.observations).all()
    issues=pd.read_csv(out/"anomaly_slices.csv")
    for issue,g in issues.groupby("issue"):
        overall=g[g.month=="all"].iloc[0]
        for dimension in ["device","medium","depth"]:
            for col in ["eligible_sessions","affected_sessions"]:
                assert g.loc[g[dimension]!="all",col].sum()==overall[col],(issue,dimension,col)
    grains = pd.read_csv(out / "warehouse_grains.csv").iloc[0]
    params = pd.read_csv(root / "data_profile" / "parameter_keys.csv")
    events = pd.read_csv(root / "data_profile" / "overview.csv").iloc[0].events
    arrays = pd.read_csv(root / "data_profile" / "identity.csv").iloc[0]
    assert grains.event_rows == events
    assert grains.parameter_elements == params.entries.sum()
    assert grains.empty_params == arrays.empty_params
    assert grains.null_items + grains.empty_items + arrays.nonempty_items == events
    assert grains.null_properties + grains.empty_properties + arrays.nonempty_user_properties == events
    dictionary=pd.read_csv(out/"data_dictionary.csv")
    assert dictionary.variable.is_unique
    check_evidence_references(out)


def check_evidence_references(out):
    """Validate every path, including semicolon-separated evidence lists."""
    for p in out.glob("*.csv"):
        df = pd.read_csv(p)
        for col in ("evidence", "empirical_support", "available_evidence", "distribution", "sensitivity"):
            if col in df:
                for cell in df[col].dropna().unique():
                    for ref in cell.split(";"):
                        ref = ref.strip()
                        assert Path(ref).is_file(), (p, ref)
