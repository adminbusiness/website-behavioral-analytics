"""Audit support locally. Run after profile_ga4.py and build_analytical.py from project root."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from profile_ga4 import SOURCE, scratch_database, verify_digest, stage, prepare, save_query
from assessment_dictionary import dictionary
from assessment_checks import check, reconcile
from assessment_register import register

OUT = Path("outputs/assessment")
PROFILE = Path("outputs/data_profile")


def session_audit(db):
    db.execute("""
        CREATE TEMP TABLE audit AS
        WITH detailed AS (
          SELECT e.*, v.start_ts, v.views, r.traffic_source.medium AS medium,
            map_from_entries(r.event_params) AS p, r.items
          FROM ev e JOIN visits v USING(uid,sid) JOIN raw r ON e.rn=r.file_row_number
        ), summary AS (
          SELECT uid,sid,min(device_type) FILTER(ts=start_ts) AS device,
            min(medium) FILTER(ts=start_ts) AS medium,
            min(ts) FILTER(name='view_item') AS item_ts,
            max(ts) FILTER(name='page_view') AS last_page,
            bool_or(ts=start_ts AND coalesce(flag_s,flag_i::VARCHAR)='1') AS entry_flag,
            bool_or(name='purchase' AND usd=0 AND revenue IS NULL) AS zero_amount,
            bool_or(name='purchase' AND p['transaction_id'] IS NULL) AS absent_order,
            bool_or(name='purchase' AND tx IS NOT NULL AND p['transaction_id'].string_value IS NOT NULL
              AND lower(trim(tx)) NOT IN ('','(not set)','(data deleted)','<other>')
              AND tx<>p['transaction_id'].string_value) AS conflicting_order,
            count(DISTINCT ts)<count(*) AS tied,
            bool_or(p['debug_mode'].int_value=1) AS debug_flag,
            bool_or(p['page_referrer'] IS NOT NULL AND p['page_referrer'].string_value IS NULL) AS empty_referrer,
            bool_or(ft>ts) AS future_touch,
            countif(name='add_to_cart') AS carts,
            min(CASE WHEN ts=start_ts AND name='page_view' THEN
              lower(regexp_extract(p['page_location'].string_value,'^https?://[^/]+/([^/?#]*)',1)) END) AS entry_path
          FROM detailed GROUP BY uid,sid
        )
        SELECT v.*,s.* EXCLUDE(uid,sid),dense_rank() OVER(ORDER BY v.uid) AS cookie_key,
          make_timestamp(start_ts)::DATE AS date,make_timestamp(end_ts)::DATE AS end_date
        FROM summary s JOIN visits v USING(uid,sid)
    """)
    db.execute("""CREATE TEMP TABLE levels AS
      SELECT uid,sid,i.item_category AS category,i.item_id AS product,i.item_name AS product_name
      FROM (SELECT e.uid,e.sid,unnest(r.items) AS i FROM raw r JOIN ev e ON e.rn=r.file_row_number
      JOIN audit a ON e.uid=a.uid AND e.sid=a.sid WHERE e.name='view_item' AND e.ts=a.item_ts)""")
    # Keep one landmark per session even when the first event names several items.
    db.execute("""CREATE TEMP VIEW landmarks AS SELECT a.*,coalesce(l.category,'missing list/category') AS category
      FROM audit a LEFT JOIN (SELECT uid,sid,CASE WHEN count(DISTINCT category)>1 THEN 'multiple categories'
          ELSE min(category) END AS category FROM levels GROUP BY uid,sid) l USING(uid,sid)
      WHERE date>DATE '2020-11-01' AND end_date<DATE '2021-01-31'""")
    save_query(db,OUT,"product_integrity","""WITH ids AS (
      SELECT product,count(DISTINCT category) AS categories,count(DISTINCT product_name) AS names,
      count(DISTINCT category) FILTER(lower(trim(category)) NOT IN ('','<other>','(not set)','(data deleted)')) AS usable_categories FROM levels
      WHERE lower(trim(product)) NOT IN ('','<other>','(not set)','(data deleted)') GROUP BY product)
      SELECT (SELECT count(*) FROM levels) AS first_view_item_rows,count(*) AS named_ids,
      countif(names>1) AS ids_multiple_names,countif(categories>1) AS ids_multiple_categories,countif(usable_categories>1) AS ids_multiple_usable_categories FROM ids""")
    save_query(db,OUT,"identity_history","""SELECT count(*) AS cookies,max(n) AS max_sessions,
      countif(n=1) AS single_session,countif(n>1 AND b=0) AS repeat_never_purchased,
      countif(n>1 AND b=n) AS repeat_always_purchased,countif(b>0 AND b<n) AS cookies_with_both_purchase_outcomes
      FROM (SELECT uid,count(*) n,countif(buys>0) b FROM visits GROUP BY uid)""")
    # Boolean NULL marks a session outside the issue's denominator.
    issues = {
        "no_start":"starts=0","multiple_starts":"starts>1","shared_sid":"shared",
        "first_marker_disagreement":"(firsts>0)<>(visit=1) OR firsts>1",
        "number_anomaly":"CASE WHEN next_num IS NOT NULL THEN next_num<>num+1 END",
        "overlap":"CASE WHEN next_start IS NOT NULL THEN next_start<=end_ts END",
        "future_touch":"coalesce(future_touch,false)","timestamp_tie":"tied",
        "timing_missing":"timed=0","timer_exceeds_span":"CASE WHEN timed>0 THEN ms>(end_ts-start_ts)/1000. END",
        "positive_entry_flag":"coalesce(entry_flag,false)","masked_medium":"lower(medium) IN ('(data deleted)','<other>','(not set)','')",
        "mixed_device_cookie":"mixed_device","cart_gap_date":"gap_day","rapid_last_page":"CASE WHEN last_page>start_ts THEN last_page<=start_ts+10000000 END",
        "conflicting_order":"CASE WHEN buys>0 THEN coalesce(conflicting_order,false) END",
        "missing_order":"CASE WHEN buys>0 THEN absent_order END","zero_usd_missing_local":"CASE WHEN buys>0 THEN zero_amount END"}
    db.execute("""CREATE TEMP VIEW purchase_quality AS
      WITH orders AS (SELECT uid,sid,usd,
        CASE WHEN lower(trim(tx)) NOT IN ('','<other>','(not set)','(data deleted)') THEN tx END AS order_id,
        coalesce(tx_param_s,tx_param_i::varchar) AS param_id
        FROM ev WHERE name='purchase'),
      flags AS (SELECT *,count(*) OVER(PARTITION BY order_id) AS struct_rows,
        count(*) OVER(PARTITION BY param_id) AS param_rows FROM orders)
      SELECT uid,sid,bool_or(order_id IS NOT NULL AND struct_rows>1) AS repeated_struct,
        bool_or(param_id IS NOT NULL AND param_rows>1) AS repeated_param FROM flags GROUP BY uid,sid""")
    db.execute("""CREATE TEMP VIEW quantity_flags AS SELECT uid,sid,
      bool_or(list_max(list_transform(r.items,i->i.quantity))>2147483647 OR
        list_min(list_transform(r.items,i->i.quantity))<0) AS quantity_extreme
      FROM raw r JOIN ev ON ev.rn=r.file_row_number WHERE len(r.items)>0 GROUP BY uid,sid""")
    issues.update({
        "extreme_quantity":"CASE WHEN line_present THEN coalesce(quantity_extreme,false) END",
        "repeated_struct_order":"CASE WHEN buys>0 THEN repeated_struct END",
        "repeated_param_order":"CASE WHEN buys>0 THEN repeated_param END",
        "immature_week":"CASE WHEN visit=1 THEN end_ts+604800000000>(SELECT max(ts) FROM ev) END",
        "missing_first_touch":"touch IS NULL",
        "debug_marker":"coalesce(debug_flag,false)","empty_referrer":"coalesce(empty_referrer,false)",
        "no_view_category":"CASE WHEN item_ts IS NOT NULL THEN category_count IS NULL OR category_count=0 END",
        "multi_view_category":"CASE WHEN item_ts IS NOT NULL THEN coalesce(category_count>1,false) END"})
    db.execute("""CREATE TEMP VIEW issue_base AS SELECT a.*,
       count(*) OVER(PARTITION BY sid)>1 AS shared,d.mixed_device, c.cart_events=0 AS gap_day,
       q.uid IS NOT NULL AS line_present,q.quantity_extreme,o.repeated_struct,o.repeated_param,cat.category_count
       FROM audit a JOIN (SELECT uid,count(DISTINCT device_type)>1 AS mixed_device FROM ev GROUP BY uid) d USING(uid)
       LEFT JOIN (SELECT uid,sid,count(DISTINCT category) AS category_count FROM levels GROUP BY uid,sid) cat USING(uid,sid)
       LEFT JOIN quantity_flags q USING(uid,sid) LEFT JOIN purchase_quality o USING(uid,sid)
       JOIN read_csv_auto('outputs/assessment/cart_coverage.csv') c ON a.date=c.day""")
    names=",".join(f"'{k}'" for k in issues)
    vals=",".join(issues.values())
    query=f"""WITH tags AS (SELECT uid,date,device,medium,views,unnest([{names}]) AS issue,
      unnest([{vals}]) AS affected FROM issue_base)
      SELECT issue,coalesce(month,'all') AS month,coalesce(device,'all') AS device,
      coalesce(medium,'all') AS medium,coalesce(depth,'all') AS depth,
      count(affected) AS eligible_sessions,countif(affected) AS affected_sessions,
      count(DISTINCT uid) FILTER(affected IS NOT NULL) AS eligible_cookies,
      count(DISTINCT uid) FILTER(affected) AS affected_cookies
      FROM (SELECT *,strftime(date,'%Y-%m') AS month,CASE WHEN views>=5 THEN '5+' ELSE '0-4' END AS depth FROM tags)
      GROUP BY GROUPING SETS ((issue),(issue,month,device),(issue,month,medium),(issue,month,depth))
      ORDER BY issue,month,device,medium,depth"""
    save_query(db,OUT,"anomaly_slices",query)
    save_query(db,OUT,"anomaly_sensitivity",f"""WITH t AS (
      SELECT unnest([{names}]) AS issue,unnest([{vals}]) AS affected,
        CASE WHEN visit=1 AND end_ts+604800000000<=(SELECT max(ts) FROM ev)
          AND (next_start IS NULL OR next_start>end_ts) THEN coalesce(next_start<=end_ts+604800000000,false)::INT END AS ret,
        CASE WHEN date>DATE '2020-11-01' AND end_date<DATE '2021-01-31' THEN
          coalesce(last_page>start_ts,false)::INT END AS browse,
        CASE WHEN date>DATE '2020-11-01' AND end_date<DATE '2021-01-31' AND
          (first_buy IS NULL OR first_buy>start_ts) THEN coalesce(first_buy>start_ts,false)::INT END AS buy
      FROM issue_base)
      SELECT issue,affected,count(ret) AS return_n,sum(ret) AS returns,count(browse) AS browsing_n,sum(browse) AS later_views,
      count(buy) AS purchase_n,sum(buy) AS purchases FROM t WHERE affected IS NOT NULL GROUP BY ALL ORDER BY issue,affected""")


def interval(k,n):
    z=1.96
    p=k/n
    center=(p+z*z/(2*n))/(1+z*z/n)
    width=z*np.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    return max(0,center-width),min(1,center+width)


def support(db):
    results=[]
    features=[]
    associations=[]
    def summarize(df,target,dimension,columns):
        for keys,g in df.groupby(["month",*columns],dropna=False,observed=True):
            month,*vals=keys
            n=len(g); k=int(g.y.sum()); p=k/n
            sums=(g.y-p).groupby(g.cookie_key).sum()
            m=len(sums)
            se=np.sqrt((sums**2).sum()*m/(m-1))/n if m>1 and 0<k<n else np.nan
            lo,hi=interval(k,n)
            results.append((target,dimension,month," | ".join(map(str,vals)) or "all",n,m,k,n-k,p,
                g.date.nunique(),g.date.min(),g.date.max(),n-m,g.timed_seconds.isna().sum() if not target.endswith((" to product"," to cart"," to checkout"," to purchase")) else None,
                lo,hi,max(0,p-1.96*se) if np.isfinite(se) else None,min(1,p+1.96*se) if np.isfinite(se) else None))
    for target in ["retention","engagement","purchase"]:
        frame=db.execute(f"""SELECT *,make_timestamp(index_ts)::DATE AS date
          FROM read_parquet('data/analytical/{target}.parquet')""").df()
        frame["month"]=frame.date.dt.strftime("%Y-%m")
        frame["depth"]=np.where(frame.views>=5,"5+","0-4")
        frame["entry_item"]=np.where(frame.products>0,"product","no product")
        summarize(frame,target,"all",[])
        summarize(frame,target,"device x medium",["device","medium"])
        if target=="retention":
            frame["timer"]=np.select([frame.timed_seconds.isna(),frame.timed_seconds>=120],["missing","120+"],default="<120")
            summarize(frame,target,"page count x reported seconds",["depth","timer"])
        else:
            summarize(frame,target,"entry product x reported history",["entry_item","prior_number"])
            summarize(frame,target,"device x entry product x medium",["device","entry_item","medium"])
        for month,g in frame.groupby("month"):
            cols=["views","products","scrolls","searches","promos","timed_seconds","first_marker","prior_number"]
            if target=="retention": cols+=["span_seconds","bought"]
            for col in cols+["device","medium","continent","weekday","hour_block"]:
                v=g[col]; counts=v.value_counts(dropna=False)
                features.append((target,month,col,len(g),v.isna().sum(),v.nunique(),str(counts.index[0]),counts.iloc[0]/len(g),
                    (v==0).sum() if col in cols else None,
                    float(v.astype(float).median()) if col in cols else None))
            cor=g[cols].astype(float).corr(method="spearman")
            for i,a in enumerate(cols):
                for b in cols[:i]:
                    associations.append((target,month,a,b,g[[a,b]].dropna().shape[0],cor.loc[a,b]))
    # Choose broad path and item labels by November volume alone. Never export raw URLs or product IDs.
    db.execute("""CREATE TEMP TABLE stage_times AS SELECT uid,sid,
      sum(et) FILTER(ts=start_ts AND name<>'add_to_cart')/1000.0 AS entry_seconds,
      sum(et) FILTER(ts<=item_ts AND name<>'add_to_cart')/1000.0 AS product_seconds
      FROM ev JOIN landmarks USING(uid,sid) GROUP BY uid,sid""")
    for target,landmark,dimension,condition in [
        ("purchase","start_ts","entry path","first_buy IS NULL OR first_buy>start_ts"),
        ("product_purchase","item_ts","product category","item_ts IS NOT NULL AND (first_buy IS NULL OR first_buy>item_ts)")]:
        key="entry_path" if dimension=="entry path" else "category"
        timer="entry_seconds" if landmark=="start_ts" else "product_seconds"
        data=db.execute(f"""SELECT cookie_key,make_timestamp({landmark})::DATE AS date,device,num>1 AS history,
            {key} AS label,coalesce(first_buy>{landmark},false)::INT AS y,
            {timer} AS timed_seconds FROM landmarks JOIN stage_times USING(uid,sid) WHERE {condition}""").df()
        data["month"]=data.date.dt.strftime("%Y-%m")
        if dimension=="entry path":
            data["label"]=data.label.fillna("no entry page").replace("","root or unparsed")
            # Whitelist syntax before emitting coarse path components.
            data.loc[~data.label.str.fullmatch(r"[a-z -]{1,28}"),"label"]="other"
        common=data.loc[data.month=="2020-11","label"].value_counts().head(6).index
        data["label"]=data.label.where(data.label.isin(common),"other")
        summarize(data,target,dimension,["label"])
        if target=="product_purchase":
            summarize(data,target,"device x product stage x history",["device","history"])
            summarize(data,target,"all",[])
    # Stage denominators replicate the strict Phase 2 path. All four steps retain cookie clusters.
    stage_rows=db.execute("""
        WITH path AS (SELECT l.cookie_key,l.visit,l.uid,l.sid,l.date,l.device,l.num>1 AS history,l.item_ts,
          min(ts) FILTER(name='add_to_cart' AND ts>item_ts) AS cart_ts FROM landmarks l JOIN ev USING(uid,sid)
          GROUP BY ALL), checkout AS (SELECT path.*,min(ts) FILTER(name='begin_checkout' AND ts>cart_ts) AS checkout_ts
          FROM path JOIN ev USING(uid,sid) GROUP BY ALL), finish AS (SELECT checkout.*,
          min(ts) FILTER(name='purchase' AND ts>checkout_ts) AS ordered_buy FROM checkout JOIN ev USING(uid,sid) GROUP BY ALL)
        SELECT cookie_key,date,device,history,stage,stage_ts,next_ts FROM finish,
        LATERAL (VALUES ('entry to product',epoch_us(date::timestamp),item_ts),
        ('product to cart',item_ts,cart_ts),('cart to checkout',cart_ts,checkout_ts),
        ('checkout to purchase',checkout_ts,ordered_buy)) st(stage,stage_ts,next_ts)
        WHERE stage_ts IS NOT NULL""").df()
    stage_rows["month"]=stage_rows.date.dt.strftime("%Y-%m")
    stage_rows["coverage"]=np.where(stage_rows.date<pd.Timestamp("2020-11-25"),"early","better")
    stage_rows["y"]=stage_rows.next_ts.notna().astype(int)
    # Timing measurements are outside the definition of these transition counts.
    stage_rows["timed_seconds"]=np.nan
    for stage_name,g in stage_rows.groupby("stage"):
        summarize(g,stage_name,"ordered stage by coverage",["coverage"])
        summarize(g,stage_name,"ordered stage x coverage x device x history",["coverage","device","history"])
    pd.DataFrame(results,columns="outcome dimension month segment observations cookies positives negatives prevalence active_dates first_date last_date repeat_rows missing_timer wilson_low wilson_high cluster_low cluster_high".split()).to_csv(OUT/"statistical_support.csv",index=False)
    pd.DataFrame(features,columns="target month feature n missing distinct modal_value modal_share zero_n median".split()).to_csv(OUT/"feature_variation.csv",index=False)
    pd.DataFrame(associations,columns="target month feature_a feature_b complete_pairs spearman".split()).to_csv(OUT/"feature_dependence.csv",index=False)


def assess(db):
    OUT.mkdir(exist_ok=True,parents=True)
    save_query(db, OUT, 'warehouse_grains', Path(__file__).with_name('warehouse_grains.sql').read_text())
    session_audit(db)
    check(db,OUT)
    support(db)
    dictionary(db,OUT)
    register(OUT)
    reconcile(OUT)


def require_inputs(digest):
    paths = [PROFILE / f"{name}.csv" for name in ("overview", "entry_outcomes", "retention_eligibility",
                                                   "parameter_keys", "daily_events", "identity", "events")]
    paths += [OUT / f"{name}.csv" for name in ("source_verification", "ordered_funnel", "product_landmark", "cart_coverage")]
    paths += [Path("data/analytical") / f"{name}.parquet" for name in ("retention", "engagement", "purchase", "product")]
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError("Run the profile and build stages before assess. Missing: " + ", ".join(missing))
    if pd.read_csv(OUT / "source_verification.csv").iloc[0].sha256 != digest:
        raise ValueError("The build output belongs to a different source. Run the build stage again.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    args = parser.parse_args()
    digest = verify_digest(args.source)
    require_inputs(digest)
    with scratch_database() as db:
        stage(db, args.source)
        prepare(db)
        assess(db)


if __name__=="__main__":
    main()
