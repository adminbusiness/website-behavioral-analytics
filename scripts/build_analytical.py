"""Build local landmark tables and aggregate funnel evidence with DuckDB."""
from pathlib import Path
import argparse
import csv
from profile_ga4 import REFERENCE, SOURCE, compare_fingerprint, save_query, scratch_database, verify_digest, write_csv

LOCAL = Path("data/analytical")
OUT = Path("outputs/assessment")


def build(db, source=SOURCE, local=LOCAL, out=OUT, verify=True, staged=False, digest=None):
    local.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    if verify and digest is None:
        digest = verify_digest(source)
    if staged:
        db.execute("""
        CREATE TABLE events AS SELECT
          uid,sid,snum,et AS ms,location,ts,name,ft,
          device_type AS device,medium,continent
        FROM main.ev
        """)
    else:
        db.execute("""CREATE TABLE events AS SELECT
          nullif(trim(user_pseudo_id),'') AS uid,
          p['ga_session_id'].int_value AS sid,p['ga_session_number'].int_value AS snum,
          p['engagement_time_msec'].int_value AS ms,
          p['page_location'].string_value AS location,
          event_timestamp AS ts,event_name AS name,user_first_touch_timestamp AS ft,
          device.category AS device,traffic_source.medium AS medium,geo.continent AS continent
          FROM (SELECT *,map_from_entries(event_params) AS p FROM read_parquet(?))""", [str(source)])
    if verify:
        verify_source(db, source, out, digest)
    db.execute("DELETE FROM events WHERE uid IS NULL OR sid IS NULL OR ts IS NULL")
    db.execute("""
        CREATE TABLE spans AS SELECT uid,sid,min(ts) AS start_ts,max(ts) AS end_ts,
          min(ts) FILTER(name='purchase') AS first_buy,max(ts) FILTER(name='page_view') AS last_view,
          min(ts) FILTER(name='view_item') AS first_item
        FROM events GROUP BY uid,sid
    """)
    db.execute("""
        CREATE TABLE visits AS SELECT *,
          dense_rank() OVER (ORDER BY uid) AS cookie_key,
          row_number() OVER w AS visit_number,lead(start_ts) OVER w AS next_start
        FROM spans WINDOW w AS (PARTITION BY uid ORDER BY start_ts,sid)
    """)
    db.execute("""
        CREATE TABLE boundaries AS SELECT make_timestamp(min(start_ts))::DATE AS lo,
          make_timestamp(max(end_ts))::DATE AS hi,max(end_ts) AS last_ts FROM spans
    """)
    # Resolve disagreeing contexts within an entry group without picking a row.
    def context(col):
        return f"""CASE WHEN count(DISTINCT {col})>1 THEN 'mixed'
             ELSE coalesce(min({col}), 'missing') END AS {col}"""
    db.execute(f"""
        CREATE TABLE entry AS SELECT uid,sid,{','.join(map(context,['device','medium','continent']))},
          max(snum)>1 AS prior_number,countif(name='first_visit')>0 AS first_marker,
          countif(name='page_view') AS views,countif(name='view_item') AS products,
          countif(name='scroll') AS scrolls,countif(name='view_search_results') AS searches,
          countif(name='view_promotion') AS promos,
          sum(ms) FILTER(name<>'add_to_cart')/1000.0 AS timed_seconds,
          countif(name<>'add_to_cart' AND ms IS NULL)>0 AS any_timing_missing
        FROM events JOIN spans USING(uid,sid) WHERE ts=start_ts GROUP BY uid,sid
    """)
    db.execute("""
        CREATE TABLE session_behavior AS SELECT uid,sid,
          countif(name='page_view') AS views,countif(name='view_item') AS products,
          countif(name='scroll') AS scrolls,countif(name='view_search_results') AS searches,
          countif(name='view_promotion') AS promos,countif(name='add_to_cart') AS carts,
          sum(ms) FILTER(name<>'add_to_cart')/1000.0 AS timed_seconds,
          countif(name<>'add_to_cart' AND ms IS NULL)>0 AS any_timing_missing,
          countif(name='purchase')>0 AS bought,
          countif(name='first_visit')=1 AND min(snum)=1 AND min(ft)=min(ts) AS acquisition_proxy
        FROM events GROUP BY uid,sid
    """)
    db.execute("""
        CREATE VIEW interior AS SELECT v.* FROM visits v,boundaries
        WHERE make_timestamp(start_ts)::DATE>lo AND make_timestamp(end_ts)::DATE<hi
    """)
    common = """v.cookie_key,v.visit_number,e.device,e.medium,e.continent,e.prior_number,e.first_marker,
                dayofweek(make_timestamp(v.start_ts))::VARCHAR AS weekday,
                (hour(make_timestamp(v.start_ts))//4)::VARCHAR AS hour_block"""
    for target, label, condition in [
        ("engagement", "v.last_view>v.start_ts", "true"),
        ("purchase", "v.first_buy>v.start_ts", "(v.first_buy IS NULL OR v.first_buy>v.start_ts)"),
    ]:
        db.execute(f"""CREATE TABLE {target} AS SELECT {common},
            v.start_ts AS index_ts,v.end_ts AS mature_ts,
            e.views,e.products,e.scrolls,e.searches,e.promos,e.timed_seconds,e.timed_seconds IS NULL AS all_timing_missing,e.any_timing_missing,
            coalesce(v.last_view>v.start_ts+10000000,false)::INT AS y_after_10s,
            coalesce({label},false)::INT AS y FROM interior v
            JOIN entry e USING(uid,sid) WHERE {condition}""")
    db.execute(f"""CREATE TABLE retention AS SELECT {common},v.end_ts AS index_ts,
        v.end_ts+604800000000 AS mature_ts,
        s.views,s.products,s.scrolls,s.searches,s.promos,s.timed_seconds,s.timed_seconds IS NULL AS all_timing_missing,s.any_timing_missing,s.bought,
        (v.end_ts-v.start_ts)/1000000.0 AS span_seconds,s.carts,
        coalesce(s.acquisition_proxy,false) AS acquisition_proxy,
        CASE WHEN v.next_start<=v.end_ts+604800000000 THEN (v.next_start-v.end_ts)/3600000000.0 END AS return_hours,
        coalesce(v.next_start<=v.end_ts+604800000000,false)::INT AS y
        FROM visits v JOIN entry e USING(uid,sid) JOIN session_behavior s USING(uid,sid),boundaries
        WHERE v.visit_number=1 AND v.end_ts+604800000000<=last_ts
        AND (v.next_start IS NULL OR v.next_start>v.end_ts)""")
    db.execute(f"""CREATE TABLE product AS SELECT {common},
        v.first_item AS index_ts,v.end_ts AS mature_ts,
        (v.first_item-v.start_ts)/1000000.0 AS elapsed_seconds,
        countif(p.name='page_view') AS views,countif(p.name='view_item') AS products,
        countif(p.name='scroll') AS scrolls,countif(p.name='view_search_results') AS searches,
        countif(p.name='view_promotion') AS promos,
        sum(p.ms) FILTER(p.name<>'add_to_cart')/1000.0 AS timed_seconds,
        count(p.ms) FILTER(p.name<>'add_to_cart')=0 AS all_timing_missing,
        countif(p.name<>'add_to_cart' AND p.ms IS NULL)>0 AS any_timing_missing,
        (v.first_buy IS NOT NULL)::INT AS y
        FROM interior v JOIN entry e USING(uid,sid) JOIN events p USING(uid,sid)
        WHERE v.first_item IS NOT NULL AND (v.first_buy IS NULL OR v.first_buy>v.first_item)
          AND p.ts<=v.first_item GROUP BY ALL""")
    targets = ("retention", "engagement", "purchase", "product")
    for target in targets:
        assert db.execute(f"""SELECT count(*)=count(DISTINCT (cookie_key,visit_number))
            AND coalesce(bool_and(mature_ts>=index_ts AND y IN (0,1)),true)
            AND count(*)=count(y) FROM {target}""").fetchone()[0], target
        db.execute(f"COPY (SELECT * FROM {target}) TO ? (FORMAT PARQUET)",
                   [str(local / f"{target}.parquet")])
    if verify:
        reconcile(db, out, targets)
    save_query(db, out, "joint_outcomes", """
        WITH later AS (
          SELECT r.cookie_key, true AS later_purchase
          FROM retention r JOIN visits v USING(cookie_key)
          WHERE NOT r.bought AND v.start_ts>r.index_ts AND v.first_buy<=r.mature_ts
          GROUP BY r.cookie_key
        )
        SELECT bought AS first_purchase, y AS returned, count(*) AS cookies,
               count(later_purchase) AS later_purchasers
        FROM retention LEFT JOIN later USING(cookie_key) GROUP BY ALL ORDER BY ALL
    """)
    save_query(db, out, "page_families", """
        WITH pages AS (
          SELECT lower(regexp_replace(split_part(split_part(location,'?',1),'#',1),
                       '^https?://[^/]+','')) AS path
          FROM events WHERE name='page_view'
        )
        SELECT CASE WHEN path IS NULL THEN 'Missing'
                    WHEN path IN ('','/','/home') THEN 'Home'
                    WHEN regexp_matches(path,'^/(basket|cart)([./]|$)') THEN 'Cart'
                    WHEN regexp_matches(path,'^/(checkout|payment|yourinfo|revieworder|ordercompleted)([./]|$)')
                         THEN 'Checkout or confirmation'
                    WHEN regexp_matches(path,'^/(asearch|search)([./]|$)') THEN 'Search'
                    WHEN regexp_matches(path,'^/(myaccount|signin|register|registersuccess|forgot_password|resetpassword)([./]|$)')
                         THEN 'Account or sign-in'
                    WHEN regexp_matches(path,'^/(google[+ ](rmg[+ ])?redesign|store|storeitem|shop)([./]|$)')
                         THEN 'Storefront or catalog'
                    ELSE 'Other paths' END AS family,
               count(*) AS page_views FROM pages GROUP BY ALL ORDER BY page_views DESC
    """)
    save_query(db,out,"page_timing_audit","""
        SELECT date_trunc('month',make_timestamp(v.start_ts))::DATE AS month,count(*) AS sessions,
          countif(e.views>0) AS page_at_entry,countif(s.views>=2) AS multiple_page_events,
          countif(v.last_view>v.start_ts) AS later_page,
          countif(e.views=0 AND s.views=1 AND v.last_view>v.start_ts) AS sole_page_after_entry,
          countif(v.last_view>v.start_ts+1000000) AS page_after_one_second,
          countif(v.last_view>v.start_ts+10000000) AS page_after_ten_seconds
        FROM interior v JOIN entry e USING(uid,sid) JOIN session_behavior s USING(uid,sid)
        GROUP BY month ORDER BY month
    """)
    save_query(db, out, "product_landmark", """
        SELECT date_trunc('month',make_timestamp(start_ts))::DATE AS month,count(*) AS interior_sessions,
          count(first_item) AS product_view_sessions,
          countif(first_buy<=first_item) AS purchased_by_landmark,
          countif(first_item IS NOT NULL AND (first_buy IS NULL OR first_buy>first_item)) AS at_risk,
          countif(first_buy>first_item) AS subsequent_purchases
        FROM interior GROUP BY month ORDER BY month
    """)
    db.execute("""
        CREATE TABLE funnel AS WITH cart AS (
          SELECT i.uid,i.sid,min(e.ts) AS cart_ts FROM interior i JOIN events e USING(uid,sid)
          WHERE e.name='add_to_cart' AND e.ts>i.first_item GROUP BY i.uid,i.sid
        ), checkout AS (
          SELECT c.uid,c.sid,min(e.ts) AS checkout_ts FROM cart c JOIN events e USING(uid,sid)
          WHERE e.name='begin_checkout' AND e.ts>c.cart_ts GROUP BY c.uid,c.sid
        ), purchased AS (
          SELECT c.uid,c.sid,min(e.ts) AS ordered_buy FROM checkout c JOIN events e USING(uid,sid)
          WHERE e.name='purchase' AND e.ts>c.checkout_ts GROUP BY c.uid,c.sid
        )
        SELECT i.cookie_key,i.start_ts,i.end_ts,i.first_item,c.cart_ts,k.checkout_ts,p.ordered_buy
        FROM interior i LEFT JOIN cart c USING(uid,sid) LEFT JOIN checkout k USING(uid,sid)
        LEFT JOIN purchased p USING(uid,sid)
    """)
    save_query(db,out,"ordered_funnel","""
        SELECT date_trunc('month',make_timestamp(start_ts))::DATE AS month,
          make_timestamp(start_ts)::DATE>=DATE '2020-11-25' AS better_coverage,
          count(*) AS sessions,count(first_item) AS product,count(cart_ts) AS then_cart,
          count(checkout_ts) AS then_checkout,count(ordered_buy) AS then_purchase
        FROM funnel GROUP BY ALL ORDER BY month,better_coverage
    """)
    save_query(db,out,"cart_coverage","""
        SELECT make_timestamp(ts)::DATE AS day,count(*) AS events,countif(name='add_to_cart') AS cart_events
        FROM events GROUP BY day ORDER BY day
    """)


def verify_source(db, source, out, digest):
    checks = [
        ("file_metadata", """SELECT created_by,num_rows,num_row_groups,format_version,file_size_bytes,footer_size
                               FROM parquet_file_metadata(?)""", [str(source)]),
        ("schema", "DESCRIBE SELECT * FROM read_parquet(?)", [str(source)]),
        ("daily_events", """SELECT make_timestamp(ts)::DATE AS day,name,count(*) AS events,count(DISTINCT uid) AS cookies
                             FROM events GROUP BY ALL""", []),
    ]
    for name, query, params in checks:
        compare_fingerprint(db, query, params, name)
    with (REFERENCE / "source_verification.csv").open(newline="") as file:
        snapshot = next(csv.DictReader(file))["reference_commit"]
    write_csv(out, "source_verification", ["sha256", "reference_commit", "matching_checks"], [
        (digest, snapshot, "physical metadata; logical schema; exact daily event counts")])


def reconcile(db, out, targets):
    expected = [(250514,38532), (354655,207009), (354654,4816), (75886,4643)]
    rows = []
    for target, (n_ref, k_ref) in zip(targets, expected):
        n, k = db.execute(f"SELECT count(*),sum(y) FROM {target}").fetchone()
        rows.append((target,n,k,n_ref,k_ref,n==n_ref and k==k_ref))
    write_csv(out, "cohort_reconciliation",
              ["target","observations","positives","reference_n","reference_positives","matches"], rows)
    if not all(row[-1] for row in rows):
        raise ValueError(f"Investigate cohort discrepancies in {out / 'cohort_reconciliation.csv'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    args = parser.parse_args()
    with scratch_database() as db:
        build(db, args.source)


if __name__ == "__main__":
    main()
