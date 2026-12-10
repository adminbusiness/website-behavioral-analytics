-- Each named statement returns aggregates only. All timestamps use UTC.
-- @ overview
SELECT count(*) AS events, count(DISTINCT uid) AS cookies,
       count(DISTINCT name) AS event_names, count(DISTINCT day) AS dates,
       min(day) AS first_date,max(day) AS last_date,
       make_timestamp(min(ts)) AS first_utc,make_timestamp(max(ts)) AS last_utc,
       countif(day IS NULL) AS invalid_event_date,countif(ts IS NULL) AS missing_ts,
       countif(uid IS NULL) AS missing_cookie,countif(sid IS NULL) AS missing_sid,
       countif(snum IS NULL) AS missing_session_number,
       countif(sid<=0) AS nonpositive_sid,countif(snum<=0) AS nonpositive_number,
       countif(uid IS NULL OR sid IS NULL) AS unkeyed_events,
       countif(day<>make_timestamp(ts)::DATE) AS date_differs_from_utc,
       countif(prev IS NOT NULL) AS previous_ts_present,
       countif(prev>ts) AS previous_ts_in_future,countif(ft>ts) AS first_touch_in_future
FROM ev;

-- @ events
SELECT name,count(*) AS events,count(DISTINCT uid) AS cookies,
       count(DISTINCT (uid,sid)) FILTER (uid IS NOT NULL AND sid IS NOT NULL) AS sessions,
       min(day) AS first_date,max(day) AS last_date,count(DISTINCT day) AS active_dates,
       countif(uid IS NULL OR sid IS NULL) AS unkeyed_events
FROM ev GROUP BY name ORDER BY events DESC,name;

-- @ daily_events
SELECT day,name,count(*) AS events,count(DISTINCT uid) AS cookies
FROM ev GROUP BY day,name ORDER BY day,name;

-- @ daily
SELECT day,count(*) AS events,count(DISTINCT uid) AS cookies,
       count(DISTINCT (uid,sid)) FILTER (uid IS NOT NULL AND sid IS NOT NULL) AS active_sessions,
       countif(name='purchase') AS purchases
FROM ev GROUP BY day ORDER BY day;

-- @ utc_hour
SELECT hour(make_timestamp(ts)) AS utc_hour,count(*) AS events,countif(name='purchase') AS purchases
FROM ev GROUP BY ALL ORDER BY utc_hour;

-- @ date_alignment
SELECT date_diff('day', day, make_timestamp(ts)::DATE) AS utc_minus_export_days,count(*) AS events
FROM ev GROUP BY ALL ORDER BY utc_minus_export_days;

-- @ contexts
WITH c AS (SELECT unnest(['platform','device.category','traffic_source.medium']) AS field,
                  unnest([platform,device.category,traffic_source.medium]) AS category FROM raw)
SELECT field,category,count(*) AS events FROM c GROUP BY ALL ORDER BY field,events DESC,category;

-- @ parameter_keys
WITH entries AS (
    SELECT unnest(event_params) AS p FROM raw
), slots AS (
    SELECT p.key AS key,p.value.string_value AS s,p.value.int_value AS i,
           p.value.float_value AS f,p.value.double_value AS d FROM entries
), duplicates AS (
    SELECT key,sum(n-1) AS excess,count(*) AS events_with_repeated_key FROM (
        SELECT rn,p.key AS key,count(*) AS n FROM (
            SELECT file_row_number AS rn,unnest(event_params) AS p FROM raw
            WHERE len(event_params)>len(list_distinct(list_transform(event_params,x->x.key)))
        ) GROUP BY rn,p.key HAVING count(*)>1
    ) GROUP BY key
), counts AS (
    SELECT key,count(*) AS entries,count(s) AS string_slots,count(i) AS int_slots,
           count(f) AS float_slots,count(d) AS double_slots,
           countif(s IS NULL AND i IS NULL AND f IS NULL AND d IS NULL) AS empty_values,
           countif((s IS NOT NULL)::INT+(i IS NOT NULL)::INT+(f IS NOT NULL)::INT+(d IS NOT NULL)::INT>1) AS multi_slot_values,
           countif(lower(trim(s)) IN ('','(not set)','<other>','(data deleted)')) AS placeholder_strings
    FROM slots GROUP BY key
)
SELECT counts.*,coalesce(events_with_repeated_key,0) AS events_with_repeated_key,
       entries-coalesce(excess,0) AS events_with_key,
       (SELECT count(*) FROM ev)-(entries-coalesce(excess,0)) AS events_without_key
FROM counts LEFT JOIN duplicates USING(key) ORDER BY entries DESC,key;

-- @ identity
SELECT count(user_id) AS user_id_nonnull,count(nullif(trim(user_id),'')) AS user_id_nonblank,
       count(DISTINCT nullif(trim(user_id),'')) AS distinct_login_ids,
       countif(lower(trim(user_pseudo_id)) IN ('(not set)','<other>','(data deleted)')) AS cookie_placeholders,
       count(DISTINCT stream_id) AS streams,count(DISTINCT platform) AS platforms,
       countif(len(user_properties)>0) AS nonempty_user_properties,
       countif(len(items)>0) AS nonempty_items,countif(len(event_params)=0) AS empty_params
FROM raw;

-- @ session_ids
WITH ids AS (SELECT sid,count(*) AS cookies FROM sessions GROUP BY sid)
SELECT count(*) AS distinct_ids,countif(cookies>1) AS ids_shared_across_cookies,
       sum(cookies) FILTER (cookies>1) AS sessions_on_shared_ids,max(cookies) AS max_cookies_per_id FROM ids;

-- @ session_integrity
SELECT count(*) AS sessions,count(DISTINCT uid) AS cookies,
       countif(starts=0) AS no_start,countif(starts>1) AS multiple_starts,
       countif(firsts>0) AS with_first_visit,countif(firsts>1) AS repeated_first_visit,
       countif(num IS NULL) AS missing_number,countif(num<>max_num) AS conflicting_numbers,
       countif(numbered<events) AS incomplete_numbers,countif(days>1) AS multi_date,
       countif(touches>1) AS conflicting_first_touch,
       countif(prior_end>start_ts) AS overlap_prior_session,
       countif(next_start=start_ts) AS simultaneous_starts,
       countif(next_num<num) AS next_number_decreases,
       countif(next_num=num) AS next_number_same,
       countif(next_num>num+1) AS next_number_skips,
       count(next_num) AS transitions_to_numbered_session,
       countif(events=1) AS one_event,
       quantile_disc(events,[0.5,0.9,0.99]) AS events_p50_p90_p99,
       quantile_disc((end_ts-start_ts)/1e6,[0.5,0.9,0.99]) AS span_seconds_p50_p90_p99
FROM visits;

-- @ first_visit
WITH u AS (
 SELECT uid,min(ts) AS start_ts,min(ft) AS first_touch,count(DISTINCT ft) AS touches,
        countif(name='first_visit') AS fv,min(ts) FILTER(name='first_visit') AS first_marker FROM ev
 WHERE uid IS NOT NULL GROUP BY uid
)
SELECT count(*) AS cookies,countif(fv=0) AS no_marker,countif(fv=1) AS one_marker,
       countif(fv>1) AS multiple_markers,countif(first_marker>start_ts) AS marker_after_first_event,
       countif(touches=0) AS no_touch,countif(touches>1) AS inconsistent_touch,
       countif(first_touch<start_ts) AS touch_before_first_event,
       countif(first_touch < (SELECT min(ts) FROM ev)) AS touch_before_extract,
       countif(first_touch=start_ts) AS touch_matches_first_event,
       countif(first_touch>start_ts) AS touch_after_first_event
FROM u;

-- @ number_marker
SELECT visit=1 AS first_observed_session,
       CASE WHEN num IS NULL THEN 'missing' WHEN num=1 THEN '1' ELSE 'other' END AS min_session_number,
       firsts>0 AS has_first_visit,count(*) AS sessions
FROM visits GROUP BY ALL ORDER BY 1 DESC,2,3;

-- @ engagement_events
SELECT name,count(*) AS events,count(et) AS timed,countif(et=0) AS zero_ms,
       countif(et<0) AS negative_ms, min(et) AS min_ms,max(et) AS max_ms,
       quantile_disc(et,[0.5,0.9,0.99]) AS timed_ms_p50_p90_p99,
       count(flag_s) AS string_flags,count(flag_i) AS int_flags FROM ev GROUP BY name ORDER BY events DESC;

-- @ engagement_flags
SELECT flag_s AS string_flag,flag_i AS int_flag,count(*) AS events
FROM ev GROUP BY ALL ORDER BY events DESC;

-- @ engagement_sessions
SELECT count(*) AS sessions,countif(timed>0) AS any_timing,countif(eng_events>0) AS any_engagement_event,
       countif(flags>0) AS any_flag,countif(flagged) AS ever_flagged,
       countif(flagged AND eng_events=0) AS flagged_without_engagement_event,
       countif(eng_events>0 AND NOT coalesce(flagged,false)) AS engagement_event_without_positive_flag,
       countif(views>=2) AS two_plus_pageviews,countif(end_ts=start_ts) AS zero_span,
       countif(timed>0 AND ms>(end_ts-start_ts)/1000.) AS timed_ms_exceeds_observed_span,
       quantile_disc(ms,[0.5,0.9,0.99]) AS timed_session_ms_p50_p90_p99 FROM sessions;

-- @ commerce_events
SELECT name,count(*) AS events,countif(item_count>0) AS with_items,
       count(tx) AS struct_tx_nonnull,count(*) FILTER (clean_tx IS NOT NULL) AS usable_struct_tx,
       count(tx_param) AS param_tx_populated,count(usd) AS with_usd,count(revenue) AS with_local_revenue,
       count(event_usd) AS with_event_usd,countif(usd=0) AS zero_usd,countif(usd<0) AS negative_usd,
       sum(usd) AS raw_usd_sum,min(usd) AS min_usd,max(usd) AS max_usd,
       countif(abs(usd-event_usd)>0.01) AS mismatched_event_usd,
       countif(abs(usd-revenue)>0.01) AS usd_differs_from_local
FROM commerce GROUP BY name ORDER BY events DESC;

-- @ purchase_transactions
WITH txs AS (
    SELECT uid,sid,usd,unnest(['ecommerce','event_params']) AS source,
           unnest([clean_tx,tx_param]) AS id FROM commerce WHERE name='purchase'
), ids AS (
    SELECT source,id,count(*) AS n,count(DISTINCT uid) AS cookies,
           count(DISTINCT (uid,sid)) AS sessions,count(DISTINCT usd) AS amounts FROM txs
    WHERE id IS NOT NULL GROUP BY source,id
)
SELECT source,count(*) AS distinct_usable_tx,sum(n) AS purchase_rows_with_tx,
       countif(n>1) AS repeated_ids,sum(n-1) AS excess_tx_rows,
       countif(cookies>1) AS shared_across_cookies,countif(sessions>1) AS shared_across_sessions,
       countif(amounts>1) AS conflicting_usd_amounts FROM ids GROUP BY source ORDER BY source;

-- @ purchase_fields
SELECT currency,count(*) AS purchases,countif(tx IS NULL) AS null_struct_tx,
       countif(tx IS NOT NULL AND clean_tx IS NULL) AS placeholder_struct_tx,
       count(tx_param_s) AS string_param_tx,count(tx_param_i) AS int_param_tx,
       countif(clean_tx IS NOT NULL AND tx_param IS NOT NULL) AS both_ids,
       countif(coalesce(clean_tx,tx_param) IS NULL) AS neither_id,
       countif(tx_param=clean_tx) AS equal_literal_ids,
       countif(try_cast(tx_param AS DECIMAL(38,0))=try_cast(clean_tx AS DECIMAL(38,0))) AS equal_numeric_ids,
       countif(usd=0 AND revenue IS NULL) AS zero_usd_missing_local,
       countif(uid IS NULL OR sid IS NULL) AS unkeyed,
       quantile_disc(usd,[0.5,0.9,0.99]) AS usd_p50_p90_p99
FROM commerce WHERE name='purchase' GROUP BY currency ORDER BY purchases DESC;

-- @ purchase_support
SELECT count(*) AS sessions,count(DISTINCT uid) AS cookies,sum(buys) AS purchase_events,
       countif(buys>0) AS purchase_sessions,count(DISTINCT uid) FILTER (buys>0) AS purchasing_cookies,
       countif(buys>1) AS multi_purchase_sessions,
       countif(first_buy=start_ts) AS purchase_at_session_start,
       countif(first_buy>start_ts) AS sessions_with_strictly_prior_event
FROM sessions;

-- @ event_ties
WITH times AS (
 SELECT uid,sid,ts,count(*) AS n,count(DISTINCT name) AS names,
        countif(name='purchase') AS buys FROM ev WHERE uid IS NOT NULL AND sid IS NOT NULL GROUP BY uid,sid,ts
)
SELECT countif(n>1) AS tied_groups,coalesce(sum(n) FILTER(n>1),0) AS tied_events,
       countif(names>1) AS ties_mixing_event_names,countif(n>1 AND buys>0) AS purchase_tie_groups FROM times;

-- @ candidate_duplicates
WITH g AS (SELECT uid,sid,ts,name,count(*) AS n FROM ev GROUP BY ALL HAVING count(*)>1)
SELECT count(*) AS repeated_event_keys,coalesce(sum(n-1),0) AS excess_rows_on_key,
       coalesce(sum(n),0) AS rows_on_repeated_keys FROM g;

-- @ exact_duplicates
-- Full-row equality (ordered lists), verified only for candidate subject/time/name/session keys.
WITH keys AS (SELECT uid,sid,ts,name FROM ev GROUP BY ALL HAVING count(*)>1),
candidates AS (
 SELECT rn FROM ev SEMI JOIN keys ON ev.uid IS NOT DISTINCT FROM keys.uid
 AND ev.sid IS NOT DISTINCT FROM keys.sid AND ev.ts IS NOT DISTINCT FROM keys.ts
 AND ev.name IS NOT DISTINCT FROM keys.name
), payloads AS (
 SELECT * EXCLUDE(file_row_number) FROM raw SEMI JOIN candidates ON file_row_number=rn
), repeats AS (SELECT count(*) AS n FROM payloads GROUP BY payloads HAVING count(*)>1)
SELECT count(*) AS identical_groups,coalesce(sum(n-1),0) AS exact_excess_rows,
       coalesce(sum(n),0) AS identical_group_rows FROM repeats;

-- @ ordering
WITH ordered AS (
 SELECT ts,prev,lag(ts) OVER (PARTITION BY uid,sid ORDER BY rn) AS prior_file_ts
 FROM ev WHERE uid IS NOT NULL AND sid IS NOT NULL
)
SELECT countif(ts<prior_file_ts) AS backward_steps_in_file_order,count(prior_file_ts) AS within_session_steps,
       countif(prev=ts) AS previous_equals_current FROM ordered;

-- @ visits_per_cookie
WITH u AS (SELECT uid,count(*) AS n FROM sessions GROUP BY uid)
SELECT n AS observed_sessions,count(*) AS cookies FROM u GROUP BY n ORDER BY n;

-- @ return_gaps
WITH gaps AS (
 SELECT (next_start-end_ts)/86400000000. AS gap FROM visits WHERE next_start IS NOT NULL
)
SELECT count(*) AS transitions,countif(gap<=0) AS overlapping_or_touching,
       countif(gap>0 AND gap<=1) AS up_to_1d,countif(gap>1 AND gap<=7) AS over_1_to_7d,
       countif(gap>7 AND gap<=30) AS over_7_to_30d,countif(gap>30) AS over_30d,
       quantile_cont(gap,[0.25,0.5,0.75,0.9]) AS gap_days_p25_p50_p75_p90 FROM gaps;

-- @ retention_eligibility
-- Index at first observed keyed session end. Drop overlaps/touching next starts as ambiguous.
WITH bounds AS (SELECT max(ts) AS last_ts FROM ev)
SELECT h AS horizon_days,count(*) AS first_sessions,
       countif(end_ts+h*86400000000>last_ts) AS insufficient_followup,
       countif(end_ts+h*86400000000<=last_ts AND next_start<=end_ts) AS ambiguous_in_mature_cohort,
       countif(end_ts+h*86400000000<=last_ts AND (next_start IS NULL OR next_start>end_ts)) AS eligible,
       countif(end_ts+h*86400000000<=last_ts AND next_start>end_ts AND next_start<=end_ts+h*86400000000) AS returned
FROM visits CROSS JOIN bounds CROSS JOIN (VALUES (7::BIGINT),(30::BIGINT)) horizons(h)
WHERE visit=1 GROUP BY h ORDER BY h;

-- @ entry_outcomes
-- Illustrative entry landmark. Features can only use events through the first timestamp.
-- Exclude sessions touching either boundary of the export-date series.
WITH s AS (
    SELECT uid,sid,min(ts) AS start_ts,max(ts) FILTER (name='page_view') AS last_view,
           min(ts) FILTER (name='purchase') AS first_buy,
           min(day) AS first_day,max(day) AS last_day
    FROM ev WHERE uid IS NOT NULL AND sid IS NOT NULL GROUP BY uid,sid
), bounds AS (SELECT min(day) AS lo,max(day) AS hi FROM ev)
SELECT count(*) AS interior_sessions,
       countif(last_view>start_ts) AS later_pageview_sessions,
       countif(first_buy=start_ts) AS already_purchased_at_entry,
       countif(first_buy IS NULL OR first_buy>start_ts) AS at_risk_purchase_sessions,
       countif(first_buy>start_ts) AS later_purchase_sessions
FROM s,bounds WHERE first_day>lo AND last_day<hi;

-- @ monthly
SELECT date_trunc('month',day)::DATE AS month,count(*) AS events,count(DISTINCT day) AS dates,
       count(DISTINCT uid) AS active_cookies,countif(name='purchase') AS purchase_events,
       countif(name='user_engagement') AS engagement_events
FROM ev GROUP BY month ORDER BY month;

-- @ tracking_values
WITH a AS (SELECT unnest(event_params) AS p FROM raw)
SELECT p.key AS field,p.value.int_value AS integer_value,count(*) AS events FROM a
WHERE p.key IN ('engaged_session_event','debug_mode','percent_scrolled')
GROUP BY ALL ORDER BY field,events DESC;

-- @ entry_flags
WITH s AS (
 SELECT e.uid,e.sid,bool_or(coalesce(e.flag_s,e.flag_i::VARCHAR)='1') FILTER (e.ts=s.start_ts) AS positive_at_entry,
        bool_or(coalesce(e.flag_s,e.flag_i::VARCHAR)='1') FILTER (e.name='first_visit') AS positive_on_first_visit,
        s.events,s.views,s.end_ts=s.start_ts AS zero_span FROM ev e JOIN sessions s USING(uid,sid)
 GROUP BY e.uid,e.sid,s.events,s.views,s.end_ts,s.start_ts
)
SELECT countif(positive_at_entry) AS positive_at_entry,
       countif(positive_on_first_visit) AS positive_on_first_visit,
       countif(positive_at_entry AND zero_span) AS positive_at_entry_and_zero_span FROM s;

-- @ context_integrity
WITH c AS (SELECT uid,count(DISTINCT device_type) AS devices FROM ev GROUP BY uid)
SELECT (SELECT countif(devices>1) FROM c) AS cookies_with_multiple_device_categories,
       count(DISTINCT user_ltv.revenue) AS distinct_ltv_values,
       countif(user_ltv.revenue<>0) AS nonzero_ltv_events,
       countif(list_count(list_transform(user_properties,x->x.key))>0) AS events_with_populated_user_property_key
FROM raw;

-- @ calendar_integrity
WITH d AS (
 SELECT day,count(*) AS events,countif(name='purchase') AS buys,countif(name='add_to_cart') AS carts FROM ev GROUP BY day
)
SELECT min(events) AS min_daily_events,max(events) AS max_daily_events,countif(carts=0) AS days_without_cart,
       min(day) FILTER(carts=0) AS first_day_without_cart,max(day) FILTER(carts=0) AS last_day_without_cart,
       sum(buys) FILTER(carts=0) AS purchases_on_days_without_cart FROM d;

-- @ timing_context
WITH g AS (
 SELECT e.uid,e.sid,e.ts,count(*) AS n,count(DISTINCT r.event_bundle_sequence_id) AS bundles
 FROM ev e JOIN raw r ON e.rn=r.file_row_number GROUP BY e.uid,e.sid,e.ts
)
SELECT countif(n>1 AND bundles<n) AS tied_groups_with_repeated_bundle_sequence,
       countif(n>1 AND bundles=n) AS tied_groups_with_distinct_bundle_sequences FROM g;

-- @ purchase_items
WITH p AS (SELECT unnest(items) AS i FROM raw WHERE event_name='purchase')
SELECT count(*) AS item_rows,count(i.quantity) AS populated_quantities,
       count(i.item_revenue_in_usd) AS populated_item_usd,
       countif(lower(trim(i.item_id)) IN ('','(not set)','<other>','(data deleted)')) AS placeholder_item_ids FROM p;

-- @ sample_summary
WITH u AS (SELECT uid,count(*) AS n FROM sessions GROUP BY uid)
SELECT (SELECT count(*) FROM (DESCRIBE SELECT * EXCLUDE(file_row_number) FROM raw)) AS top_level_fields,
       (SELECT count(DISTINCT p.key) FROM (SELECT unnest(event_params) AS p FROM raw)) AS parameter_keys,
       countif(n>1) AS repeat_cookies,max(n) AS max_observed_sessions,
       100.0*countif(n>1)/count(*) AS crude_repeat_pct FROM u;

-- @ retention_sensitivity
-- Same seven-day definition under a stricter acquisition proxy and time stratification.
WITH b AS (SELECT max(ts) AS last_ts FROM ev), eligible AS (
 SELECT date_trunc('month',make_timestamp(start_ts))::DATE AS cohort_month,
        firsts=1 AND num=1 AND touch=start_ts AS confirmed_proxy,
        next_start>end_ts AND next_start<=end_ts+604800000000 AS returned
 FROM visits,b WHERE visit=1 AND end_ts+604800000000<=last_ts
 AND (next_start IS NULL OR next_start>end_ts)
)
SELECT cohort_month,coalesce(confirmed_proxy,false) AS acquisition_proxy,
       count(*) AS eligible,count(*) FILTER(returned) AS returned FROM eligible
GROUP BY ALL ORDER BY cohort_month,acquisition_proxy;
