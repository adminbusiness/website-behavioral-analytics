"""Generate a field-level assessment from the actual typed export and its parameter inventory."""
import csv
from profile_ga4 import write_csv

MASK = "('','<other>','(not set)','(data deleted)')"
PARAMS = {
    "ga_session_id": "Export session identifier; pair with cookie",
    "ga_session_number":"Reported ordinal of session for cookie; audit resets and gaps",
    "page_location":"Recorded page URL; reduce to a coarse route locally",
    "page_referrer":"Recorded referring page; empty values do not establish direct navigation",
    "page_title":"Recorded title; mutable, with no stable content taxonomy",
    "engaged_session_event":"Engagement instrumentation flag; constant among present values",
    "session_engaged":"Session engagement classification; both string and integer encodings",
    "engagement_time_msec":"Reported incremental engagement duration; cannot verify attention",
    "entrances":"Reported entry marker; use minimum session timestamp for landmark",
    "percent_scrolled":"Reported scroll threshold; a single observed level",
    "payment_type":"Recorded payment classification; downstream of entry",
    "shipping_tier":"Recorded delivery classification; downstream of entry",
    "tax":"Reported tax amount; check currency and order reconciliation",
    "value":"Reported event value; financial settlement is unobserved",
    "transaction_id":"Parameter order reference; normalize string/integer before linkage",
    "currency":"Reported currency code","coupon":"Coupon label attached to event; assignment unknown",
    "promotion_name":"Promotion label recorded on event; exposure process unknown",
    "search_term":"Logged search text; aggregate without publishing queries",
    "unique_search_term":"Search instrumentation indicator; uniqueness rule undocumented",
    "campaign":"Campaign label on event","source":"Source label on event","medium":"Medium label on event",
    "term":"Campaign term label","gclid":"Advertising click identifier field",
    "dclid":"Display click identifier field","gclsrc":"Advertising click source field",
    "link_domain":"Domain of recorded link","link_url":"Recorded link destination",
    "link_classes":"Recorded link element classes","outbound":"Recorded outbound-link indicator",
    "debug_mode":"Debug instrumentation flag; production filtering requires provenance",
    "all_data":"Custom payload key; no observed typed values","clean_event":"Custom event label; generation rule undocumented"}
EVENTS = {
    "page_view":"Page-view signal","user_engagement":"Engagement instrumentation event",
    "scroll":"Recorded scroll-threshold crossing","view_item":"Product detail view signal",
    "session_start":"Exported session start marker","first_visit":"Exported first-visit marker",
    "view_promotion":"Promotion view signal","add_to_cart":"Cart addition signal",
    "begin_checkout":"Checkout entry signal","select_item":"Product selection signal",
    "view_search_results":"Search results view signal","add_shipping_info":"Shipping information step",
    "add_payment_info":"Payment information step","select_promotion":"Promotion selection signal",
    "purchase":"Purchase logging event","click":"Recorded click signal","view_item_list":"Product-list view signal"}
CORE={
    "event_date":"GA4 registered-timezone event date (YYYYMMDD)","event_timestamp":"GA4 receipt timestamp in UTC microseconds. Same-request events can tie.",
    "event_name":"Export event type","event_previous_timestamp":"Export previous-event clock",
    "event_value_in_usd":"Event-level reported value in USD","event_bundle_sequence_id":"Uploaded bundle sequence identifier. Within-bundle order is unavailable.",
    "event_server_timestamp_offset":"Exported server-time offset","user_id":"Logged-in identity field",
    "user_pseudo_id":"GA4 pseudonymous identifier used here as a web-cookie proxy","user_first_touch_timestamp":"Reported first-touch clock in microseconds UTC",
    "stream_id":"Export stream identifier","platform":"Event platform","event_params":"Event key/value list",
    "user_properties":"List of cookie property key/value records","items":"Product lines attached to an event"}
FAMILIES={
    "geo":("Geographic context","Broad location segments","Location method and precision unknown"),
    "device":("Device context","Device and browser segments","Cookie can change device category; categories may be masked"),
    "traffic_source":("First-acquisition context","First-acquisition segmentation","Exposure history and spend unavailable"),
    "ecommerce":("Order summary","Journey diagnostics and reconciliation","ID disagreement, incomplete local amounts and no ledger"),
    "items":("Attached product-line attribute","Describe recorded product mix","Line is nested in an event; catalog and settlement unverified"),
    "privacy_info":("Privacy signal","Audit recorded collection context","Consent history and unseen traffic unavailable"),
    "event_dimensions":("Export event context","Technical coverage","Hostname field unavailable here"),
    "app_info":("App context","Technical coverage","Single web stream"),
    "user_properties":("Custom property field","Schema audit","No usable property keys"),
    "user_ltv":("Exported lifetime value","Descriptive audit only","As-of construction and lifetime coverage unknown")}
DERIVED={
    "cookie_key":"Local surrogate for cookie; grouping and cluster audit only","visit_number":"Rank sessions within cookie by start time; audit only",
    "index_ts":"Entry, first product view, or first observed session end","mature_ts":"Last session event or end plus seven days; eligibility only",
    "y":"Strictly later page view/purchase in session, or next distinct session within seven days",
    "return_hours":"Hours to next session within horizon; outcome only","acquisition_proxy":"One marker, ordinal one, first touch at start; sensitivity only",
    "views":"Page-view count","products":"Product-view count","scrolls":"Scroll count","searches":"Search-results count",
    "promos":"Promotion-view count","span_seconds":"Last minus first session timestamp in seconds","carts":"Cart-event count; covered-period sensitivity",
    "bought":"Any recorded purchase in index session","prior_number":"Reported session ordinal above one",
    "first_marker":"First-visit marker at entry","timed_seconds":"Sum of observed non-cart timing milliseconds divided by 1000",
    "all_timing_missing":"No contributing non-cart timing value",
    "any_timing_missing":"At least one non-cart event lacks a timing increment",
    "elapsed_seconds":"Time from entry to the first product-view group",
    "y_after_10s":"Page view strictly more than ten seconds after entry","device":"Entry device category","medium":"Entry first-acquisition medium",
    "continent":"Entry continent","weekday":"UTC weekday at entry","hour_block":"Four-hour UTC block at entry"}


def unit(name):
    name=name.removesuffix("]")
    if name in ["index_ts","mature_ts"]: return "microseconds UTC"
    if name=="return_hours": return "hours"
    if name.endswith("_in_usd") or name=="event_value_in_usd": return "USD"
    if "timestamp" in name and "sequence" not in name: return "microseconds (export clock/offset)"
    if name.endswith("msec"): return "milliseconds"
    if name.endswith("seconds"): return "seconds"
    if name.endswith("ga_session_number"): return "reported session ordinal"
    if name.endswith("percent_scrolled"): return "percent"
    if any(w in name for w in ["price","revenue","refund","shipping_value","tax_value"]) or name in ["value","tax"]: return "reported currency units"
    if "quantity" in name or "unique_items" in name: return "items"
    return "as encoded"


def dictionary(db,out):
    result=[]
    def add(path,definition,business,grain,dtype,units,base,missing,masked,distinct,lo,hi,availability,reliability,use,limit,kind,source):
        result.append((path,definition,business,grain,dtype,units,base,missing,masked,distinct,lo,hi,availability,reliability,use,limit,kind,source))
    def profile(relation,prefix,grain):
        rel=db.sql(f"SELECT * FROM {relation}")
        leaves=[]
        def walk(path,t):
            leaves.append((path,t))
            if t.id=="struct":
                for child,ct in t.children: walk(path+"."+child,ct)
        for k,t in zip(rel.columns,rel.types):
            if k!="file_row_number": walk(k,t)
        for start in range(0,len(leaves),8):
            group=leaves[start:start+8]
            expr=["count(*)"]
            for field,t in group:
                seq=t.id in ["struct","list"]
                expr.extend([f"count(*)-count({field})",f"count(*) FILTER(lower(trim({field})) IN {MASK})" if t.id=="varchar" else "NULL",
                    "NULL" if seq else f"count(distinct {field})"])
                numeric=t.id in ["bigint","double","integer"] and not any(s in field for s in ["_id","sequence"])
                for fn in ["min","max"]:
                    expr.append(f"{fn}({field})" if numeric else "NULL")
            counts=db.execute("select "+",".join(expr)+" from "+relation).fetchone()
            for j,(f,t) in enumerate(group):
                path=prefix+f
                family=path.split(".")[0].replace("[]","")
                description,use,limit=FAMILIES.get(family,("Export event field","Event/session integrity and descriptive analysis","Observed in this sample; export rules may change"))
                n=counts[0]; missing,masked,d,low,high=counts[1+j*5:6+j*5]
                reliable="unavailable" if missing==n else ("wholly masked where present" if masked==n-missing else "recorded; see coverage")
                definition=CORE.get(path,description+" / "+f.split(".")[-1].replace("_"," "))
                add(path,definition,description,grain,str(t),unit(path),n,missing,masked,d,low,high,
                    "attached to exported event; delivery delay unknown",reliable,use,limit,"recorded","scripts/assess_support.py")
    profile("raw","","event")
    for name in ["items","user_properties"]:
        db.execute(f"CREATE TEMP VIEW {name}_rows AS SELECT v.* FROM (SELECT unnest({name}) AS v FROM raw)")
        profile(name+"_rows",name+"[].","attached list element")

    q="""WITH a AS (SELECT unnest(event_params) p FROM raw)
      SELECT p.key,count(DISTINCT p.value) FILTER(coalesce(p.value.string_value,p.value.int_value::varchar,
      p.value.double_value::varchar,p.value.float_value::varchar) IS NOT NULL),
      min(coalesce(p.value.int_value,p.value.double_value,p.value.float_value)),
      max(coalesce(p.value.int_value,p.value.double_value,p.value.float_value))
      FROM a GROUP BY p.key"""
    stats={key:(d,lo,hi) for key,d,lo,hi in db.execute(q).fetchall()}
    with open("outputs/data_profile/parameter_keys.csv") as f:
        for r in csv.DictReader(f):
            k=r["key"];d,lo,hi=stats[k]
            if "id" in k: lo=hi=None
            absent=int(r["events_without_key"]); empty=int(r["empty_values"])
            types="/".join({"string":"VARCHAR","int":"BIGINT","double":"DOUBLE (double slot)","float":"DOUBLE (float slot)"}[t] for t in ["string","int","double","float"] if int(r[t+"_slots"])) or "no populated slot"
            add("event_params["+k+"]",PARAMS[k],PARAMS[k].split(";")[0],"event parameter",types,unit(k),
                int(r["events_with_key"])+absent,absent+empty,r["placeholder_strings"] or 0,d,lo,hi,
                "event timestamp group","typed entry" if d else "unavailable",
                "event context or instrumentation audit","Absence and present-empty separately inventoried in parameter_keys.csv",
                "recorded","outputs/data_profile/parameter_keys.csv")
    with open("outputs/data_profile/events.csv") as f:
        for r in csv.DictReader(f):
            add("event_name="+r["name"],EVENTS[r["name"]],"Recorded site interaction or marker","event","VARCHAR","event",
                r["events"],0,0,1,None,None,"event timestamp group","sample log occurrence","count events or distinct keyed sessions",
                "Tied group has no within-group order; physical action unvalidated","recorded","outputs/data_profile/events.csv")
    with open("outputs/data_profile/parameter_keys.csv") as f:
        keys=list(csv.DictReader(f))
    total=sum(int(r["entries"]) for r in keys)
    for slot,typ in [("key","VARCHAR"),("value","STRUCT"),("value.string_value","VARCHAR"),
                     ("value.int_value","BIGINT"),("value.float_value","DOUBLE"),("value.double_value","DOUBLE")]:
        missing=0 if slot=="key" else None
        if slot.startswith("value."):
            missing=total-sum(int(r[slot[6:].split("_")[0]+"_slots"]) for r in keys)
        add("event_params[]."+slot,"Parameter "+slot,"Typed event attribute storage","parameter entry",
            typ,"per key",total,missing,None,len(keys) if slot=="key" else None,None,None,"event timestamp group",
            "audited by key","decode observed slot","Empty payload and absent key have different meanings",
            "recorded","outputs/data_profile/parameter_keys.csv")
    for f,kind,desc in [
        ("customer_identity","latent","Persistent person identity across browsers"),
        ("active_attention","latent","Time intentionally attending to content"),
        ("purchase_intent","latent","Pre-existing motivation to buy"),
        ("net_margin","unobserved","Realized receipts after refunds and costs"),
        ("Y(offer)-Y(control)","counterfactual","Individual incremental response to a defined randomized offer")]:
        add(f,desc,desc,"person or eligible decision unit","unobserved","depends on estimand",None,None,None,None,None,None,
            "unavailable","unidentified","design additional measurement","No observed field directly measures this quantity",
            kind,"outputs/assessment/measurement_validity.csv")
    for target in ["retention","purchase","engagement","product"]:
        rel=f"read_parquet('data/analytical/{target}.parquet')"
        cols=db.sql("select * from "+rel)
        n, *counts = db.execute("SELECT count(*)," + ",".join(
            f"count(*)-count({f}),count(distinct {f})" for f in cols.columns) + " FROM " + rel).fetchone()
        for f,t,miss,d in zip(cols.columns,cols.types,counts[::2],counts[1::2]):
            when = {"retention":"session end","product":"first product-view group"}.get(target, "entry group")
            if f in ["y","y_after_10s","mature_ts","return_hours"]: when="label ascertainment"
            elif f in ["cookie_key","visit_number"]: when="offline bookkeeping"
            elif f in ["medium","device","continent","weekday","hour_block","first_marker","prior_number"]: when="entry group"
            add(target+"."+f,DERIVED[f],DERIVED[f],target+" index",str(t),unit(f),n,miss,None,d,None,None,when,
                "derived from observed export","audit/outcome" if f in ["y","y_after_10s","return_hours","mature_ts","cookie_key","visit_number","index_ts","acquisition_proxy"] else "landmark covariate or sensitivity",
                "Instrumented behavior and cookie identity only","derived","scripts/build_analytical.py")
    write_csv(out,"data_dictionary","variable definition business_interpretation grain type unit denominator missing_or_empty masked distinct_nonnull numeric_min numeric_max availability reliability analytical_use limitations class evidence".split(),result)
