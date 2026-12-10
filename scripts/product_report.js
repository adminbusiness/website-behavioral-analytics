"use strict";

// The V2 prototype supplies the component hierarchy and SVG grammar; saved aggregates supply values.
const PRIMARY = {engagement_10s: "legacy_M2", retention: "behavioral", purchase: "legacy_M2", product: "behavioral"};
const LABELS = {engagement_10s: "Engagement 10s", purchase: "Purchase after session entry",
  product: "Purchase after first product view", retention: "Seven-day return"};
const GROUPS = {
  behavior: ["views", "products", "scrolls", "searches", "promos", "carts"],
  history: ["prior_number", "first_marker", "bought"], duration: ["span_seconds", "timed_seconds", "elapsed_seconds"],
  device: ["device"], geography: ["continent"], acquisition: ["medium"], temporal: ["weekday", "hour_block"],
  measurement: ["any_timing_missing", "all_timing_missing"],
};
const MONTH = /^\d{4}-\d{2}$/;
const monthly = (rows, target) => rows.filter(r => r.target === target && MONTH.test(r.month)).sort((a, b) => a.month.localeCompare(b.month));
const effectOR = row => row.feature === "google_merch_interest_lag1" && /10 index point/i.test(row.contrast)
  ? row.adjusted_odds_ratio_10 : row.adjusted_odds_ratio;
const MODEL_NAMES = {M0: "Behavioral Model", M2: "Behavioral + Search Interest"};
const MODEL_COLORS = {M0: "#2865b0", M2: "#087f80"};
const modelName = model => MODEL_NAMES[model];
const modelColor = model => MODEL_COLORS[model];
const effectKey = row => `${row.feature}\u0000${row.contrast}`;
const featureNames = {prior_number: "GA4 returning-visit marker", first_marker: "First-visit event marker",
  bought: "Purchased in first observed session", views: "Page views", products: "Product views",
  scrolls: "Scroll events", searches: "Search events", promos: "Promotion views", carts: "Cart events",
  span_seconds: "First-session duration", elapsed_seconds: "Time to first product view",
  timed_seconds: "Reported engagement time", device: "Device", continent: "Continent",
  medium: "First-acquisition medium", weekday: "Weekday", hour_block: "Four-hour start window",
  any_timing_missing: "Any timing missing", all_timing_missing: "All timing missing",
  google_merch_interest_lag1: "Prior-day search interest"};
const weekdays = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const hourWindow = code => `${String(Number(code)*4).padStart(2,"0")}:00–${String(Number(code)*4+3).padStart(2,"0")}:59`;
function comparisonLabel(row) {
  const raw = row.contrast;
  if(row.feature === "google_merch_interest_lag1")return "10 index points higher";
  if(raw === "doubling (1+x)")return "Doubling of (1 + x)";
  if(raw === "true vs false")return row.feature === "prior_number" ? "Reported returning visit vs no marker" : "Yes vs No";
  if(row.feature === "weekday")return raw.replace(/\d/g, digit => weekdays[Number(digit)]);
  if(row.feature === "hour_block")return raw.replace(/\d/g, digit => hourWindow(digit));
  return raw.replace(/(^|\s)\S/g, c => c.toUpperCase()).replace(" Vs "," vs ").replace(/\bCpc\b/g,"CPC");
}
const effectLabel = row => `${featureNames[row.feature] || row.feature} — ${comparisonLabel(row)}`;
const segmentContribution = (before, after, beforeN, afterN) =>
  (after?.positives || 0)/afterN - (before?.positives || 0)/beforeN;
const evaluationScope = period => period === "december"
  ? {design:"november_development",split:"december_validation",label:"December validation",train:"Mature November",evaluation:"Mature December"}
  : {design:"pre_january",split:"january_holdout",label:"January holdout",train:"Mature pre-January",evaluation:"January"};
const matched = (rows, model, design, split) => rows.filter(r => r.model === model && r.design === design && r.split === split);
const funnelCounts = row => [row.sessions, row.product, row.then_cart, row.then_checkout, row.then_purchase];
if (typeof module !== "undefined") module.exports = {PRIMARY, LABELS, GROUPS, monthly,
  effectOR, effectKey, effectLabel, comparisonLabel, modelName, modelColor, matched, funnelCounts,
  segmentContribution, evaluationScope};

if (typeof document !== "undefined") {
  const data = JSON.parse(document.getElementById("data").textContent);
  const state = {page: "overview", kpi: "product", behavior: "purchase", purchase: "product", model: "full", measure: "rate",
    period: "full", compare: "none", overviewGran: "monthly", trafficKpi: "purchase", trafficFrom: "2020-12", trafficTo: "2021-01",
    journey: "funnel", funnelScope: "months", segmentMode: "full", breakdown: "behavior", segmentFrom: "validation",
    segmentTo: "out_of_time", returnView: "curve", activity: "sessions", trendsModel: "M2", evaluationPeriod: "january",
    granularity: "weekly", evaluation: "gains", factorGroup: "history", orCompare: "selected",
    orScale: "common", appendix: "quality"};
  const palette = {actual: "#263b53", model: "#2865b0", teal: "#087f80", gray: "#a7b5c3", orange: "#a25c44"};
  const months = ["2020-11", "2020-12", "2021-01"];
  const names = {"2020-11": "November", "2020-12": "December", "2021-01": "January", full: "Full period"};
  const short = {"2020-11": "Nov", "2020-12": "Dec", "2021-01": "Jan"};
  const stages = ["Session", "Product view", "Add to cart", "Checkout", "Purchase"];
  const transitions = ["Session to product", "Product to cart", "Cart to checkout", "Checkout to purchase"];
  const dimensions = [["behavior", "Behavior"], ["historical_visit", "Reported visit history"], ["device", "Device"],
    ["continent", "Continent"], ["medium", "Acquisition medium"], ["depth_duration", "Depth × duration"]];
  const repo = "https://github.com/adminbusiness/website-behavioral-analytics/tree/main/";
  const esc = x => String(x ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const fmt = n => Number(n).toLocaleString("en-US", {maximumFractionDigits: 0});
  const exact = n => Number(n).toLocaleString("en-US", {maximumFractionDigits: 2});
  const pct = (n, d=2) => (100*n).toFixed(d) + "%";
  const pp = n => (n >= 0 ? "+" : "") + (100*n).toFixed(2) + " pp";
  const signed = n => (n >= 0 ? "+" : "") + exact(n);
  const ratio = n => Number(n)<.01 ? Number(n).toPrecision(3)+"×" : Number(n).toFixed(3)+"×";
  const rate = (k, p) => {
    const row = data.outcome_rates.find(r => r.target === k && r.month === (p === "full" ? "all" : p));
    if (!row) throw Error(`Missing outcome rate: ${k} ${p}`);
    return {n: row.n, y: row.positives, rate: row.positives/row.n};
  };
  const metric = (k, model, design, split) => matched(data.trends[k].metrics, model, design, split)[0];
  const unit = k => k === "retention" ? "cookies" : "sessions";
  const targetDef = k => ({engagement_10s: "Page view strictly more than 10 seconds after entry, within the same session.",
    purchase: "Purchase strictly after session entry, excluding purchases through entry.",
    product: "Purchase after first product view among sessions still at risk at that landmark.",
    retention: "Next observed session starts after the first observed session ends, within seven days."})[k];
  const landmark = k => k === "retention" ? "End of first observed session" : k === "product" ? "First product view" : "Session entry";
  const kpiShortDef = k => ({engagement_10s:"Later page view >10s after entry",purchase:"Purchase after session entry",
    product:"Purchase after first product view",retention:"Return after first observed session"})[k];

  // These helpers retain the reference prototype's markup, spacing and interaction pattern.
  function select(key, values, label) {
    return `<div class="control"><label for="${key}">${esc(label)}</label><select id="${key}" data-key="${key}">${values.map(([v,t]) =>
      `<option value="${esc(v)}" ${state[key] === v ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div>`;
  }
  function tabs(key, values) {
    return `<div class="tabs" role="tablist">${values.map(([v,t]) => `<button role="tab" aria-selected="${state[key]===v}"
      class="${state[key]===v?"active":""}" data-set="${key}" data-value="${v}">${esc(t)}</button>`).join("")}</div>`;
  }
  function smallTabs(key, values) {
    return `<div class="subtabs" role="tablist">${values.map(([v,t]) => `<button role="tab" aria-selected="${state[key]===v}"
      class="${state[key]===v?"active":""}" data-set="${key}" data-value="${v}">${esc(t)}</button>`).join("")}</div>`;
  }
  function heading(title, sub, controls="") {
    return `<div class="header"><div><h1>${esc(title)}</h1><p class="sub">${esc(sub)}</p></div><div class="controls">${controls}</div></div>`;
  }
  function panel(title, sub, body, controls="", cls="") {
    return `<section class="panel ${cls}"><div class="panel-head"><div><h2>${esc(title)}</h2>${sub?`<p>${esc(sub)}</p>`:""}</div>${controls}</div>${body}</section>`;
  }
  function card(label, value, sub="") {
    return `<div class="kpi"><span class="kpi-name">${esc(label)}</span><span class="kpi-val">${esc(value)}</span><span class="small">${esc(sub)}</span></div>`;
  }
  function legend(items) {
    return `<div class="legend">${items.map(([label,col,dash]) => `<span><i class="swatch" style="background:${dash?`repeating-linear-gradient(90deg,${col} 0 5px,transparent 5px 8px)`:col}"></i>${esc(label)}</span>`).join("")}</div>`;
  }
  function table(headers, rows) {
    return `<div class="tablewrap"><table><thead><tr>${headers.map(v=>`<th>${esc(v)}</th>`).join("")}</tr></thead><tbody>${rows.map(r=>
      `<tr>${r.map(v=>`<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  function lineChart(series, opts={}) {
    const W=opts.width||760,H=opts.height||260,L=opts.square?60:61,R=20,T=opts.square?20:14,B=opts.square?60:42,iw=W-L-R,ih=H-T-B;
    const all=series.flatMap(s=>s.points), xmin=opts.xmin??Math.min(0,...all.map(p=>p[0]));
    const xmax=opts.xmax??Math.max(1,...all.map(p=>p[0]));
    const ymax=opts.ymax??Math.max(.0001,...all.map(p=>p[1]))*1.14, ymin=opts.ymin??0;
    const X=x=>L+(x-xmin)/(xmax-xmin||1)*iw, Y=y=>T+ih-(y-ymin)/(ymax-ymin||1)*ih;
    const format=opts.format||((v)=>pct(v,ymax<.2?1:0));
    let svg=`<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opts.label||"Line chart")}">`;
    if(opts.shade)svg+=`<rect x="${X(opts.shade[0])}" y="${T}" width="${X(opts.shade[1])-X(opts.shade[0])}" height="${ih}" fill="#e9f4f2"/>`;
    for(let i=0;i<=4;i++){let y=ymin+(ymax-ymin)*i/4;svg+=`<line class="tick" x1="${L}" x2="${W-R}" y1="${Y(y)}" y2="${Y(y)}"/><text x="${L-9}" y="${Y(y)+4}" text-anchor="end">${esc(format(y))}</text>`;}
    for(const [x,label] of (opts.xticks||[[xmin,String(xmin)],[xmax,String(xmax)]]))svg+=`<text x="${X(x)}" y="${H-16}" text-anchor="middle">${esc(label)}</text>`;
    if(opts.cutoff!=null)svg+=`<line x1="${X(opts.cutoff)}" x2="${X(opts.cutoff)}" y1="${T}" y2="${H-B}" stroke="#879aab" stroke-dasharray="4 4"/>`;
    if(opts.identity)svg+=`<path d="M${X(0)} ${Y(0)}L${X(Math.min(xmax,ymax))} ${Y(Math.min(xmax,ymax))}" stroke="${palette.gray}" stroke-dasharray="5 5" fill="none"/>`;
    if(opts.axis){const [xLabel,yLabel]=opts.axis.split(" / ");
      svg+=`<text x="${L+iw/2}" y="${H-2}" text-anchor="middle" style="font-size:10px">${esc(xLabel)}</text><text x="12" y="${T+ih/2}" transform="rotate(-90 12 ${T+ih/2})" text-anchor="middle" style="font-size:10px">${esc(yLabel||"")}</text>`;
    }
    for(const item of series){const points=item.points;if(!points.length)continue;
      svg+=`<path d="${points.map((p,i)=>`${i?"L":"M"}${X(p[0]).toFixed(2)} ${Y(p[1]).toFixed(2)}`).join(" ")}" fill="none" stroke="${item.color}" stroke-width="${item.width||2.4}" ${item.dash?'stroke-dasharray="6 5"':''}/>`;
      if(item.dots!==false)for(const p of points)svg+=`<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="3.5" fill="white" stroke="${item.color}" stroke-width="1.7"><title>${esc(item.name)}: ${esc(p[2]||format(p[1]))}</title></circle>`;
    }
    svg+='</svg>';
    return svg+legend(series.map(s=>[s.name,s.color,s.dash]))+(opts.axis?`<p class="note">${esc(opts.axis)}</p>`:"");
  }
  function day(date) {return (Date.parse(date+"T00:00:00Z")-Date.UTC(2020,10,1))/86400000;}
  function observedTrend(k, granularity="monthly") {
    if(granularity==="monthly"){
      const rows=monthly(data.outcome_rates,k);
      return lineChart([{name:"Observed rate",color:palette.model,points:rows.map((r,i)=>[i,r.positives/r.n,
        `${names[r.month]}: ${pct(r.positives/r.n)}, n=${fmt(r.n)}`])}],{xmin:-.15,xmax:2.15,
        xticks:[[0,"Nov"],[1,"Dec"],[2,"Jan"]],width:520,height:220,label:LABELS[k]+" monthly observed rate"});
    }
    const rows=data.full[k].timeseries.filter(r=>r.granularity==="weekly").sort((a,b)=>a.date.localeCompare(b.date));
    return lineChart([{name:"Observed rate",color:palette.model,points:rows.map(r=>[day(r.first_observation),r.actual_count/r.n,
      `${r.first_observation}–${r.last_observation}: ${pct(r.actual_count/r.n)}, n=${fmt(r.n)}`])}],
      {xmin:0,xmax:91,xticks:[[0,"Nov 1"],[30,"Dec 1"],[61,"Jan 1"],[90,"Jan 30"]],height:235,label:LABELS[k]+" weekly observed rate"});
  }
  function findings() {
    const f=data.ordered_funnel, dec=f.find(r=>r.month==="2020-12-01"), jan=f.find(r=>r.month==="2021-01-01");
    const cart=jan.then_cart/jan.product-dec.then_cart/dec.product;
    const depth=data.full.retention.segments.filter(r=>r.dimension==="behavior");
    const deep=depth.find(r=>r.segment.includes("5+")), shallow=depth.find(r=>r.segment.includes("0–1"));
    const prior=data.trends.product.effects.find(r=>r.model==="M2"&&r.feature==="prior_number");
    const values=[
      {title:"Purchase funnel",value:pp(cart),negative:cart<0,sub:"Product-to-cart transition, December to January.",page:"behavior",behavior:"purchase",kpi:"product",journey:"trends"},
      {title:"Return behavior",value:(deep.prevalence/shallow.prevalence).toFixed(2)+"×",negative:false,
        sub:"Deep-browsing non-buyers versus shallow browsers.",page:"behavior",behavior:"retention",kpi:"retention"},
      {title:"Predictive factors",value:Number(prior.adjusted_odds_ratio).toFixed(2)+"× odds",negative:false,
        sub:"GA4 returning-visit marker; matched full-history Behavioral + Search Interest association.",
        page:"models",kpi:"product",model:"full",trendsModel:"M2",factorGroup:"history"}];
    return `<div class="findings">${values.map(r=>
      `<button class="finding" data-go="${r.page}" ${r.behavior?`data-behavior="${r.behavior}"`:""} data-kpi="${r.kpi}" ${r.journey?`data-journey="${r.journey}"`:""} ${r.model?`data-model="${r.model}" data-trends-model="${r.trendsModel}" data-factor-group="${r.factorGroup}"`:""}><div class="finding-top"><span class="finding-title">${esc(r.title)}</span><span class="arrow">→</span></div><strong class="${r.negative?"negative":""}">${esc(r.value)}</strong><p>${esc(r.sub)}</p></button>`).join("")}</div>`;
  }
  function overview() {
    if(state.compare===state.period)state.compare="none";
    const options=[["full","Full period"],...months.map(p=>[p,names[p]])];
    const controls=select("period",options,"Period")+select("compare",[["none","No comparison"],...options.filter(([p])=>p!==state.period)],"Compare with");
    const cards=Object.keys(LABELS).map(k=>{const a=rate(k,state.period),b=state.compare==="none"?null:rate(k,state.compare);
      const delta=b?`<span class="${a.rate<b.rate?"negative":"pos"}">${pp(a.rate-b.rate)}</span> vs ${names[state.compare]}`:
        state.period==="full"?`Latest Jan: ${pct(rate(k,"2021-01").rate)} <span class="negative">${pp(rate(k,"2021-01").rate-rate(k,"2020-12").rate)}</span> vs Dec`:
          names[state.period]+" observed rate";
      return `<button class="kpi clickable ${state.kpi===k?"selected":""}" data-set="kpi" data-value="${k}"><span class="kpi-name">${esc(LABELS[k])}</span><span class="kpi-definition">${esc(kpiShortDef(k))} · ${unit(k)}</span><span class="kpi-val">${pct(a.rate)}</span><div class="small">${fmt(a.n)} eligible ${unit(k)} · ${fmt(a.y)} positive outcomes</div><div class="small" style="margin-top:9px">${delta}</div></button>`;}).join("");
    const body=observedTrend(state.kpi,state.overviewGran)+`<div class="inline-metrics">${months.map(p=>
      `<span>${short[p]} <strong>${pct(rate(state.kpi,p).rate)}</strong></span>`).join("")}</div>`;
    return heading("Overview","Business performance across the observation period.",controls)+
      `<div class="scope-strip"><span><b>Selected scope:</b> ${names[state.period]}${state.compare==="none"?"":" vs "+names[state.compare]}</span><span class="small">Cards follow the selection; trends retain full historical context.</span></div>`+
      `<div class="cards">${cards}</div><div class="grid">${panel(LABELS[state.kpi]+" over time","Select a KPI card to change the trend.",body,
        select("overviewGran",[["monthly","Monthly"],["weekly","Weekly"]],"Frequency"))}${panel("Key findings","Observed patterns across the full study.",findings())}</div>`+
      `<div class="callout"><b>Priority:</b> inspect the product-to-cart transition and verify tracking before interpreting the change.</div>`+
      `<p class="source-note">Each KPI has its own eligible population and denominator; rates are not interchangeable. Cards follow the selected period. The left trend and findings retain full historical context.</p>`;
  }

  function funnelPeriods() {
    return data.ordered_funnel.map(r=>({id:r.month==="2020-11-01"?(r.better_coverage?"nov":"early"):r.month==="2020-12-01"?"dec":"jan",
      label:r.month==="2020-11-01"?(r.better_coverage?"Nov 25–30":"Nov 1–24"):r.month==="2020-12-01"?"December":"January",
      counts:funnelCounts(r),flagged:!r.better_coverage,partial:r.month==="2020-11-01"&&r.better_coverage}));
  }
  function selectedFunnel() {
    const good=funnelPeriods().filter(r=>!r.flagged);
    if(state.funnelScope==="months")return good;
    if(state.funnelScope==="covered")return [{label:"Nov 25–Jan 30",counts:stages.map((_,i)=>good.reduce((s,r)=>s+r.counts[i],0))}];
    return good.filter(r=>r.id===state.funnelScope);
  }
  function funnel() {
    const rows=selectedFunnel(),colors=[palette.gray,palette.teal,palette.model];
    return `<div class="funnel-comparison" style="--fcols:${rows.length}"><div class="funnel-head"><span>Stage</span>${rows.map(r=>
      `<span><b>${esc(r.label)}</b>${r.partial?'<small class="period-tag">Partial month</small>':''}</span>`).join("")}</div>${stages.map((stage,i)=>
      `<div class="funnel-row"><span class="funnel-label">${stage}</span>${rows.map((r,j)=>{
        const n=r.counts[i],start=r.counts[0],conditional=i?n/r.counts[i-1]:1;
        return `<div title="${fmt(n)} sessions; ${pct(n/start)} of starting sessions; ${pct(conditional)} of previous stage"><div class="funnel-number">${fmt(n)}<small>${pct(n/start,1)} of start · ${i?pct(conditional,1)+" from prior":"starting stage"}</small></div><div class="funnel-track"><i style="width:${100*n/start}%;background:${colors[rows.length===1?2:j]}"></i></div></div>`;
      }).join("")}</div>`).join("")}</div><p class="note">Strictly ordered session stages. Bar widths use a common 0–100% scale within each period; conditional rates use the preceding stage as denominator.</p>`;
  }
  function stageTrend() {
    const rows=funnelPeriods().filter(r=>!r.flagged);
    const series=transitions.map((name,i)=>({name,color:[palette.gray,palette.model,palette.teal,palette.orange][i],width:i===1?3.5:2,
      points:rows.map((r,j)=>[j,r.counts[i+1]/r.counts[i],`${r.label}: ${pct(r.counts[i+1]/r.counts[i])} (${fmt(r.counts[i+1])}/${fmt(r.counts[i])})`])}));
    const chart=lineChart(series,{xmin:-.15,xmax:2.15,xticks:[[0,"Nov 25–30*"],[1,"Dec"],[2,"Jan"]],height:245,
      label:"Monthly conditional stage transition rates",axis:"Period / Conditional transition rate"});
    const values=transitions.map((t,i)=>[t,...rows.map(r=>pct(r.counts[i+1]/r.counts[i])),pp(rows[2].counts[i+1]/rows[2].counts[i]-rows[1].counts[i+1]/rows[1].counts[i])]);
    return chart+table(["Transition",...rows.map(r=>r.label),"Jan vs Dec"],values)+
      `<p class="note">* November is a six-day, higher-coverage subset. Rates use aggregate stage counts. This ordered funnel is separate from the primary Entry Purchase KPI.</p>`;
  }
  function cartCoverage() {
    const points=[...data.cart_coverage].sort((a,b)=>a.day.localeCompare(b.day)).map((r,i)=>[i,r.cart_events,`${r.day}: ${fmt(r.cart_events)} recorded cart events`]);
    return lineChart([{name:"Recorded cart events",color:palette.model,dots:false,points}],{xmin:0,xmax:91,format:fmt,shade:[0,24],cutoff:24,
      xticks:[[0,"Nov 1"],[24,"Nov 25"],[30,"Dec 1"],[61,"Jan 1"],[91,"Jan 31"]],height:220,
      label:"Recorded add_to_cart events by day",axis:"Event date / Recorded cart events"})+
      table(["Period","Product-view sessions","Then cart","Transition"],funnelPeriods().map(r=>[r.label+(r.flagged?" (flagged)":""),fmt(r.counts[1]),fmt(r.counts[2]),pct(r.counts[2]/r.counts[1])]))+
      `<p class="note">Early November has numerous zero-cart days. Nov 25 is a coverage cutoff, not proof of perfect tracking. Changes in recording are not evidence of behavioral change.</p>`;
  }
  function journeyPanel() {
    let body=smallTabs("journey",[["funnel","Funnel"],["trends","Conversion over time"],["coverage","Tracking coverage"]]);
    if(state.journey==="funnel")body+=`<div class="comparison-actions">${select("funnelScope",[["months","3 period rates"],["covered","Covered period total"],["nov","Nov 25–30"],["dec","December"],["jan","January"]],"Scope")}</div>`+funnel();
    else if(state.journey==="trends")body+=stageTrend();else body+=cartCoverage();
    return panel("Purchase journey","Ordered steps and measurement-aware comparisons",body+
      `<div class="warning-inline"><b>Coverage:</b> Nov 1–24 has unreliable recorded cart events. Nov 25–30 is a six-day, higher-coverage subset; compare rates, not volume, with full months. January uses eligible interior sessions. Primary purchase outcomes use their own populations.</div>`);
  }
  function waterfall(k, from, to) {
    const a=rate(k,from),b=rate(k,to),saved=data.purchase_decomposition.find(r=>r.target===k&&r.from===from&&r.to===to);
    if(!saved)throw Error(`Missing purchase decomposition: ${k} ${from} → ${to}`);
    const d={volume:saved.traffic_component,conversion:saved.conversion_component,change:saved.purchase_change};
    if(Math.abs(d.volume+d.conversion-d.change)>1e-8||d.change!==b.y-a.y)throw Error("Purchase decomposition does not reconcile");
    const middle=a.y+d.volume;
    const levels=[0,a.y,middle,b.y], min=Math.min(...levels,0), max=Math.max(...levels,1)*1.18;
    const W=570,H=230,L=48,R=14,T=16,B=43,iw=W-L-R,ih=H-T-B,Y=v=>T+ih-(v-min)/(max-min)*ih;
    const labels=[short[from],"Eligible volume","Conversion rate",short[to]], values=[a.y,d.volume,d.conversion,b.y];
    const starts=[0,a.y,middle,0],ends=[a.y,middle,b.y,b.y],colors=[palette.model,d.volume<0?palette.orange:palette.teal,d.conversion<0?palette.orange:palette.teal,palette.model];
    let svg=`<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Outcome count change decomposition">`;
    for(let i=0;i<=4;i++){const tick=min+(max-min)*i/4;svg+=`<line class="tick" x1="${L}" x2="${W-R}" y1="${Y(tick)}" y2="${Y(tick)}"/><text x="${L-8}" y="${Y(tick)+4}" text-anchor="end">${fmt(tick)}</text>`;}
    const cx=i=>L+(i+.5)*iw/4,bw=iw/4*.53;
    for(let i=0;i<4;i++){const top=Math.max(starts[i],ends[i]),h=Math.abs(Y(starts[i])-Y(ends[i]));
      if(i<3)svg+=`<line x1="${cx(i)+bw/2}" x2="${cx(i+1)-bw/2}" y1="${Y(ends[i])}" y2="${Y(ends[i])}" stroke="#a8b4c1" stroke-dasharray="3 3"/>`;
      svg+=`<rect x="${cx(i)-bw/2}" y="${Y(top)}" width="${bw}" height="${Math.max(1,h)}" rx="3" fill="${colors[i]}"><title>${labels[i]}: ${exact(values[i])}</title></rect><text x="${cx(i)}" y="${Y(top)-8}" text-anchor="middle" style="font-size:13px;fill:#172a3d;font-weight:650">${i===0||i===3?fmt(values[i]):signed(values[i])}</text><text x="${cx(i)}" y="${H-16}" text-anchor="middle">${labels[i]}</text>`;
    }
    svg+='</svg>';
    const shares=d.change&&d.volume*d.conversion>=0?`<div class="mini-metrics"><div class="mini-metric"><strong>${pct(d.volume/d.change,1)}</strong>Eligible-volume component</div><div class="mini-metric"><strong>${pct(d.conversion/d.change,1)}</strong>Conversion-rate component</div></div>`:"";
    return svg+shares+`<p class="note">${signed(d.change)} purchasing sessions = ${signed(d.volume)} from eligible volume + ${signed(d.conversion)} from rate. ${d.volume*d.conversion<0?"Components offset; signed shares are omitted. ":""}Exact arithmetic decomposition, not causal attribution.</p>`;
  }
  function trafficPanel() {
    if(state.trafficFrom===state.trafficTo)state.trafficTo=months.find(p=>p!==state.trafficFrom);
    const k=state.trafficKpi,a=rate(k,state.trafficFrom),b=rate(k,state.trafficTo),d=b.y-a.y;
    const controls=`<div class="comparison-actions">${select("trafficKpi",[["purchase","Entry purchase"],["product","Product purchase"]],"Outcome")}${select("trafficFrom",months.map(p=>[p,names[p]]),"From")}${select("trafficTo",months.filter(p=>p!==state.trafficFrom).map(p=>[p,names[p]]),"To")}</div>`;
    return panel("Traffic vs conversion","Separate eligible-volume changes from conversion-rate changes",controls+
      `<div class="compact-cards"><div><span class="small">Purchasing sessions</span><strong>${fmt(a.y)} → ${fmt(b.y)}</strong><span class="small ${d<0?"negative":"pos"}">${signed(d)} · ${(100*d/a.y).toFixed(1)}% relative</span></div><div><span class="small">Observed purchase rate</span><strong>${pct(a.rate)} → ${pct(b.rate)}</strong><span class="small ${b.rate<a.rate?"negative":"pos"}">${pp(b.rate-a.rate)} change</span></div></div><div class="decomp-support">Eligible sessions: <b>${fmt(a.n)} → ${fmt(b.n)}</b> <span class="${b.n<a.n?"negative":"pos"}">(${signed(b.n-a.n)})</span></div>`+
      waterfall(k,state.trafficFrom,state.trafficTo)+`<details><summary>Monthly observation counts and rates</summary>${table(["Period","Eligible sessions","Purchasing sessions","Rate"],months.map(p=>{const r=rate(k,p);return [names[p],fmt(r.n),fmt(r.y),pct(r.rate)];}))}<p class="note">Full monthly analytical populations at the selected prediction landmark.</p></details>`);
  }
  function segmentRows(k, dimension, period="full") {
    if(period==="full")return data.full[k].segments.filter(r=>r.dimension===dimension);
    if(k==="product"||k==="retention")return (data.robustness[k+"_segments"]||[]).filter(r=>r.dimension===dimension&&r.period===period);
    return data.period_segments.filter(r=>r.target===k&&r.dimension===dimension&&r.period===period);
  }
  function segment(k, dimension) {
    const rows=segmentRows(k,dimension),total=rate(k,"full").y;
    if(!rows.length)return `<div class="empty">Unavailable for this population.</div>`;
    const scale=Math.min(1,Math.max(...rows.map(r=>r.positives/r.n))*1.12);
    return `<div class="plot-axis"><span>Observed outcome rate</span><span>0% → ${pct(scale,1)}</span></div>`+
      rows.map(r=>`<div class="bar-row"><div class="bar-label"><span>${esc(r.segment)}${r.n<200?'<span class="sparse-mark"> · low support</span>':''}</span><b>${pct(r.positives/r.n)}</b></div><div class="bar-track"><i style="width:${100*(r.positives/r.n)/scale}%"></i></div><div class="bar-caption"><span>${fmt(r.n)} eligible · ${fmt(r.positives)} positive</span><span>${pct(r.population_share,1)} of population · ${pct(r.positives/total,1)} of outcomes · ${Number(r.lift).toFixed(2)}× lift</span></div></div>`).join("")+
      `<p class="note">Unrestricted full-period descriptive cohort. Bar axis adapts to the displayed rates; lift is segment rate divided by the overall rate. Low support marks n&lt;200 for cautious reading, not a significance threshold. GA4 session number is a reported returning-visit marker; medium is first-acquisition medium.</p>`;
  }
  function periodOptions(k, dimension) {
    return [["train","Nov development"],["validation","Dec validation"],["out_of_time","Jan holdout"]]
      .filter(([period])=>segmentRows(k,dimension,period).length);
  }
  function divergingBars(rows, field, title) {
    const scale=Math.max(.0001,...rows.map(r=>Math.abs(r[field]||0)))*1.1;
    return `<div class="diverging-chart"><div class="plot-axis"><span>${esc(title)}</span><span>±${pct(scale,1)} from zero</span></div>`+
      rows.map(r=>{const value=r[field],missing=value==null,negative=value<0,width=missing?0:Math.min(50,50*Math.abs(value)/scale);
        const sparse=(r.x&&r.x.n<200)||(r.y&&r.y.n<200);
        return `<div class="diverging-row"><span class="diverging-label">${esc(r.label)}${sparse?'<span class="sparse-mark"> · low support</span>':''}</span><div class="diverging-track"><i class="zero-line"></i>${missing?"":`<i class="signed-bar ${negative?"minus":"plus"}" style="width:${width}%"></i>`}</div><b class="${negative?"negative":"pos"}">${missing?"Unavailable":pp(value)}</b></div>`;
      }).join("")+`</div>`;
  }
  function segmentChanges(k, dimension) {
    const available=periodOptions(k,dimension);
    if(available.length<2)return `<div class="empty">Period comparison unavailable for this segment and cohort.</div>`;
    if(!available.some(([p])=>p===state.segmentFrom))state.segmentFrom=available[0][0];
    if(!available.some(([p])=>p===state.segmentTo)||state.segmentTo===state.segmentFrom)state.segmentTo=available.find(([p])=>p!==state.segmentFrom)[0];
    const from=state.segmentFrom,to=state.segmentTo,a=segmentRows(k,dimension,from),b=segmentRows(k,dimension,to);
    const sum=(rows,key)=>rows.reduce((s,r)=>s+r[key],0),na=sum(a,"n"),nb=sum(b,"n"),ya=sum(a,"positives"),yb=sum(b,"positives");
    const keys=[...new Set([...a,...b].map(r=>r.segment))];
    const rows=keys.map(label=>{const x=a.find(r=>r.segment===label),y=b.find(r=>r.segment===label);
      return {label,x,y,change:x&&y?y.positives/y.n-x.positives/x.n:null,
        contribution:segmentContribution(x,y,na,nb)};}).sort((x,y)=>Math.abs(y.contribution)-Math.abs(x.contribution));
    if(Math.abs(rows.reduce((total,row)=>total+row.contribution,0)-(yb/nb-ya/na))>1e-8)
      throw Error("Segment contributions do not reconcile with the overall rate change");
    const support=x=>x?`${pct(x.positives/x.n)}<span class="cell-n">n=${fmt(x.n)} · ${fmt(x.positives)} positives${x.n<200?"*":""}</span>`:"Unavailable";
    return `<div class="comparison-actions">${select("segmentFrom",available,"From")}${select("segmentTo",available.filter(([p])=>p!==from),"To")}</div>`+
      `<div class="scope-strip"><span><b>${esc(available.find(([p])=>p===from)[1])} → ${esc(available.find(([p])=>p===to)[1])}</b></span><span class="rate-label">${pct(ya/na)} → ${pct(yb/nb)} · <b class="${yb/nb<ya/na?"negative":"pos"}">${pp(yb/nb-ya/na)}</b></span></div>`+
      divergingBars(rows,"change","Within-segment outcome-rate change")+
      divergingBars(rows,"contribution","Contribution to overall outcome-rate change")+
      `<details><summary>Exact period comparison values</summary><div class="tablewrap comparison-table"><table><thead><tr><th>Segment</th><th>From rate / n / positives</th><th>To rate / n / positives</th><th>Rate change</th><th>Contribution to overall change</th></tr></thead><tbody>${rows.map(r=>
        `<tr><td>${esc(r.label)}</td><td>${support(r.x)}</td><td>${support(r.y)}</td><td>${r.change==null?"Unavailable":pp(r.change)}</td><td>${pp(r.contribution)}</td></tr>`).join("")}
        <tr><td><b>All eligible</b></td><td>${pct(ya/na)} · n=${fmt(na)}</td><td>${pct(yb/nb)} · n=${fmt(nb)}</td><td><b>${pp(yb/nb-ya/na)}</b></td><td><b>${pp(yb/nb-ya/na)}</b></td></tr></tbody></table></div></details>`+
      `<p class="note">Maturity-restricted development, validation and holdout cohorts differ from unrestricted calendar months. Segment outcome-rate change is within the segment. Contribution = later population share × later rate − earlier population share × earlier rate, so it combines composition and rate changes. Contributions reconcile to the overall rate change. Low support marks n&lt;200, not a significance threshold.</p>`;
  }
  function segmentPanel(k) {
    const change=state.segmentMode==="change";
    const choices=dimensions.filter(([d])=>segmentRows(k,d).length&&(!change||periodOptions(k,d).length>=2));
    if(!choices.some(([d])=>d===state.breakdown))state.breakdown=choices[0][0];
    const body=smallTabs("segmentMode",[["full","Full-period rates"],["change","Period change"]])+
      `<div class="comparison-actions">${select("breakdown",choices,"Breakdown")}</div>`+
      (change?segmentChanges(k,state.breakdown):segment(k,state.breakdown));
    return panel("Outcome by segment",LABELS[k]+(change?" | evaluation cohorts":" | full eligible population"),body);
  }
  function returnCurve() {
    const colors=[palette.gray,palette.teal,palette.model];
    const series=months.map((month,i)=>{const rows=data.return_curve.filter(r=>r.dimension==="month"&&r.cohort===month).sort((a,b)=>a.hours-b.hours);
      return {name:short[month],color:colors[i],points:[[0,0],...rows.map(r=>[r.hours,r.returned/r.n,`Hour ${r.hours}: ${pct(r.returned/r.n)} (${fmt(r.returned)}/${fmt(r.n)})`])]};});
    return lineChart(series,{xmin:0,xmax:168,ymax:.24,xticks:[[0,"0"],[24,"1d"],[48,"2d"],[72,"3d"],[120,"5d"],[168,"7d"]],width:520,height:230,label:"Cumulative seven-day return rate",axis:"Hours since first observed session ended / Cumulative return probability"})+
      `<p class="note">Month cohorts include eligible cookies with complete seven-day follow-up. January's eligible window ends early; its cohort is not a full-month population.</p>`;
  }
  function cohortHeat() {
    const weeks=[...new Set(data.return_curve.filter(r=>r.dimension==="week").map(r=>r.cohort))].sort();
    const headers=["Week starting","Cookies","24 hours","72 hours","7 days"];
    return `<div class="tablewrap cohort-table"><table><thead><tr>${headers.map(x=>`<th>${esc(x)}</th>`).join("")}</tr></thead><tbody>${weeks.map(week=>{
      const rows=data.return_curve.filter(r=>r.dimension==="week"&&r.cohort===week),n=rows[0].n;
      return `<tr><td>${esc(week)}${week==="2020-10-26"?"*":""}</td><td class="count">${fmt(n)}</td>${[24,72,168].map(h=>{const r=rows.find(x=>x.hours===h);if(!r)return '<td>—</td>';
        const v=r.returned/r.n;return `<td title="${fmt(r.returned)} returned / ${fmt(n)}" style="background:rgba(40,101,176,${Math.min(.83,.06+3.1*v)});color:${v>.16?"white":"#172a3d"}">${pct(v,1)}</td>`;}).join("")}</tr>`;
    }).join("")}</tbody></table></div><p class="note">A common blue scale maps zero to higher seven-day return across all rows. Complete-follow-up cookie cohorts; * the first displayed week contains Nov 1 only. January eligibility ends early enough for seven-day labels to mature.</p>`;
  }
  function depthHeat() {
    const rows=segmentRows("retention","depth_duration");
    const threshold=Number(data.robustness.retention_segments.find(r=>r.dimension==="depth_duration").duration_threshold).toFixed(2);
    return `<div class="heat"><span></span><span class="heat-label">≤${threshold} s</span><span class="heat-label">&gt;${threshold} s</span>${["0–1","2–4","5+"].map(depth=>
      `<span class="heat-label">${depth} pages</span>${["short","long"].map(duration=>{const r=rows.find(x=>x.segment===`${depth} / ${duration}`);const v=r.positives/r.n;
        return `<div class="heat-cell" title="${fmt(r.positives)} of ${fmt(r.n)} returned" style="background:${v>.25?"#24587e":v>.19?"#5288af":v>.15?"#b3d0e5":"#e2edf5"};color:${v>.19?"white":"#172a3d"}">${pct(v)}<small>n=${fmt(r.n)}${r.n<200?"*":""}</small></div>`;}).join("")}`).join("")}</div><p class="note">All eligible cookies, including purchasers. *Sparse cell. Duration threshold fixed on mature November data.</p>`;
  }
  function dailyActivity() {
    const fields={sessions:["active_sessions","Active sessions"],cookies:["cookies","Active cookies"],purchases:["purchases","Purchase events"]};
    const [field,label]=fields[state.activity],points=data.daily.map((r,i)=>[i,r[field],`${r.day}: ${fmt(r[field])}`]);
    return panel("Daily activity","Event-date aggregates; not sessions starting that day",lineChart([{name:label,color:palette.model,dots:false,points}],
      {xmin:0,xmax:91,format:fmt,xticks:[[0,"Nov 1"],[30,"Dec 1"],[61,"Jan 1"],[91,"Jan 31"]],height:240,label:label+" by event date"}),
      select("activity",[["sessions","Active sessions"],["cookies","Active cookies"],["purchases","Purchase events"]],"Measure"));
  }
  function behavior() {
    const t=state.behavior,k=t==="purchase"?state.purchase:t==="retention"?"retention":"engagement_10s";
    const h=heading("User Behavior","Investigate the journey, then compare the relevant populations.")+
      tabs("behavior",[["engagement","Engagement"],["purchase","Purchase"],["retention","Retention"]]);
    if(t==="purchase"){
      const f=funnelPeriods(),dec=f.find(r=>r.id==="dec"),jan=f.find(r=>r.id==="jan");
      const nov=f.find(r=>r.id==="nov");
      const entry=rate("purchase","full"),product=rate("product","full");
      const journey=`<div class="journey-map"><div><b>Session entry</b><span>Entry Purchase · ${fmt(entry.n)} eligible sessions · ${pct(entry.rate)} observed</span></div><i aria-hidden="true">→</i><div><b>First product view</b><span>Product Purchase · ${fmt(product.n)} at-risk sessions · ${pct(product.rate)} observed</span></div><i aria-hidden="true">→</i><div><b>Purchase</b><span>Strictly after the selected landmark</span></div></div>`;
      return h+`<div class="callout"><b>Key finding:</b> Product-to-cart transition was ${pct(nov.counts[2]/nov.counts[1])} in the higher-coverage November subset, ${pct(dec.counts[2]/dec.counts[1])} in December and ${pct(jan.counts[2]/jan.counts[1])} in January (${pp(jan.counts[2]/jan.counts[1]-dec.counts[2]/dec.counts[1])} from December). Inspect measurement and product-page friction before attributing causes.</div>`+
        journey+`<p class="scope-note">Entry Purchase starts at session entry; Product Purchase starts at the first product view among sessions still at risk. These rates have different denominators. The ordered funnel below is a separate, stricter sequence.</p>`+
        `<div class="grid equal">${trafficPanel()}${journeyPanel()}</div><details id="purchase-segments"><summary>Explore purchase outcomes and segment changes</summary><div class="comparison-actions">${select("purchase",[["product","Product purchase"],["purchase","Entry purchase"]],"Outcome")}</div><div class="grid equal">${panel(LABELS[k]+" over time",targetDef(k),observedTrend(k))}${segmentPanel(k)}</div></details>`;
    }
    if(t==="retention"){
      const rows=segmentRows(k,"behavior"),deep=rows.find(r=>r.segment.includes("5+")),shallow=rows.find(r=>r.segment.includes("0–1"));
      return h+`<div class="callout"><b>Seven-day return:</b> predict from information through the end of each cookie's first observed session. The next observed session must start later and within seven days. Cookies are not unique people. Among non-buyers, return rises from ${pct(shallow.prevalence)} for 0–1 pages to ${pct(deep.prevalence)} for 5+ pages.</div>`+
        `<div class="grid equal">${panel(state.returnView==="curve"?"Cumulative return probability":"Weekly retention cohorts","Complete seven-day follow-up",smallTabs("returnView",[["curve","Return curves"],["heatmap","Cohort heatmap"]])+(state.returnView==="curve"?returnCurve():cohortHeat()))}${panel("Retention by browsing depth","Full-period non-buyer groups; purchasers shown separately",segment(k,"behavior"))}</div>`+
        `<details id="retention-segments"><summary>Explore depth × duration and segment changes</summary><div class="grid equal">${panel("Depth × duration","Observed seven-day return, all eligible cookies",depthHeat())}${segmentPanel(k)}</div><p class="note">January's eligible window is shortened to allow seven-day outcomes to mature. Cookie labels are not unique people.</p></details>`;
    }
    return h+`<div class="callout"><b>Measurement:</b> Engagement 10s is a page-view event strictly more than 10 seconds after entry, not measured attention or the GA4 engaged-session definition.</div>`+
      `<div class="grid equal">${panel("Engagement over time","Monthly observed outcome rate",observedTrend(k))}${segmentPanel(k)}</div>`+
      `<details id="engagement-activity"><summary>Explore daily activity and measurement diagnostics</summary>${dailyActivity()}<p class="note">The historical engagement definition is a measurement sensitivity, not the primary KPI.</p><button class="primary-link" data-go="appendix" data-appendix="quality">Open measurement diagnostics →</button></details>`;
  }
  function modelSeries(k, design, split, granularity) {
    const rows=data.trends[k].timeseries.filter(r=>r.design===design&&r.split===split&&r.granularity===granularity).sort((a,b)=>a.first_observation.localeCompare(b.first_observation));
    const x=r=>day(r.first_observation), value=(r,field)=>state.measure==="rate"?field==="actual"?r.actual_count/r.n:r.expected_count/r.n:field==="actual"?r.actual_count:r.expected_count;
    const points=(model,field)=>rows.filter(r=>r.model===model).map(r=>[x(r),value(r,field),
      `${r.first_observation}–${r.last_observation}: ${state.measure==="rate"?pct(value(r,field)):exact(value(r,field))}; n=${fmt(r.n)}${r.partial_week?"; partial week":""}`]);
    return {actual:points("M0","actual"),M0:points("M0","predicted"),M2:points("M2","predicted")};
  }
  function seriesFit(k, holdout) {
    const scope=holdout?evaluationScope(state.evaluationPeriod):{design:"full_history",split:"full_history"};
    const selected=modelSeries(k,scope.design,scope.split,state.granularity);
    const rateView=state.measure==="rate";
    const series=[{name:holdout?"Out-of-sample observed":"Observed",color:palette.actual,points:selected.actual},
      {name:(holdout?"Predicted · ":"Fitted · ")+modelName("M0"),color:modelColor("M0"),dash:holdout,points:selected.M0},
      {name:(holdout?"Predicted · ":"Fitted · ")+modelName("M2"),color:modelColor("M2"),dash:holdout,points:selected.M2}];
    if(holdout&&state.evaluationPeriod==="january"){
      const history=modelSeries(k,"pre_january","historical_fit",state.granularity);
      series.unshift({name:"Historical actual",color:palette.actual,points:history.actual});
      series.splice(1,0,{name:"Historical fitted · "+modelName(state.trendsModel),color:modelColor(state.trendsModel),points:history[state.trendsModel]});
    }
    const maximum=rateView?Math.max(.0001,...series.flatMap(s=>s.points.map(p=>p[1])))*1.15:undefined;
    const december=holdout&&state.evaluationPeriod==="december";
    return lineChart(series,{xmin:december?29:0,xmax:december?61:91,ymax:maximum,format:rateView?(v=>pct(v,1)):fmt,
      xticks:december?[[30,"Dec 1"],[45,"Dec 16"],[60,"Dec 31"]]:[[0,"Nov 1"],[30,"Dec 1"],[61,"Jan 1"],[90,"Jan 30"]],
      shade:holdout?[december?30:61,december?61:91]:null,
      cutoff:holdout?(state.evaluationPeriod==="december"?30:61):null,height:285,label:"Actual versus fitted and predicted outcomes",
      axis:`Prediction-landmark date / ${rateView?"Outcome rate (weighted aggregate)":"Positive outcomes and expected positives"}`})+
      `<p class="note">${holdout?"Dashed lines are retrospective out-of-sample predictions; solid historical fitted lines use training data.":"Solid lines are retrospective full-history fits; aggregate agreement is not evidence of temporal predictive accuracy."} Observed count = Σy; expected count = Σp, not thresholded classifications. Rates divide each sum by eligible N. Point details show N and actual bucket dates, including partial weeks. Google Trends was downloaded retrospectively.</p>`;
  }
  function effectGroup(row) {
    if(row.feature==="google_merch_interest_lag1")return "external";
    return Object.entries(GROUPS).find(([,features])=>features.includes(row.feature))?.[0]||"other";
  }
  function odds(k) {
    const all=data.trends[k].effects,selected=all.filter(r=>r.model===state.trendsModel),groups=[
      ["history","Reported visit history"],["behavior","Behavioral signals"],["duration","Duration and timing"],["device","Device"],
      ["geography","Geography"],["acquisition","Acquisition medium"],["temporal","Temporal context"],["measurement","Measurement indicators"],["external","External search interest"]]
      .filter(([id])=>selected.some(r=>effectGroup(r)===id));
    if(!groups.some(([id])=>id===state.factorGroup))state.factorGroup=groups[0][0];
    const rows=selected.filter(r=>effectGroup(r)===state.factorGroup&&Number.isFinite(effectOR(r))&&effectOR(r)>0);
    const controls=`<div class="comparison-actions">${select("factorGroup",groups,"Factor group")}${select("orCompare",[["selected","Selected specification"],["both","Compare both specifications"]],"Compare")}${select("orScale",[["common","Common KPI scale"],["focus","Focus this group"]],"Axis")}</div>`;
    if(!rows.length)return controls+`<div class="empty">No coefficient in this group for this specification.</div>`;
    const shown=state.orCompare==="both"?rows.concat(all.filter(r=>r.model!==state.trendsModel&&effectGroup(r)===state.factorGroup&&!rows.some(x=>effectKey(x)===effectKey(r)))):rows;
    const unique=[...new Map(shown.map(r=>[effectKey(r),r])).values()];
    const scaleRows=state.orScale==="common"?all:shown;
    const values=scaleRows.map(effectOR).filter(v=>Number.isFinite(v)&&v>0),log=Math.log10;
    const min=Math.min(0,...values.map(log))-.08,max=Math.max(0,...values.map(log))+.08;
    const W=1020,L=455,R=155,T=15,step=state.orCompare==="both"?36:30,H=T+unique.length*step+39;
    const X=v=>L+(log(v)-min)/(max-min)*(W-L-R);
    let svg=`<svg class="chart or-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Adjusted odds ratios with log-scale reference at one">`;
    const ticks=[.0001,.001,.01,.1,.25,.5,1,2,4,10,100].filter(v=>log(v)>=min&&log(v)<=max);
    for(const v of ticks)svg+=`<line x1="${X(v)}" x2="${X(v)}" y1="${T}" y2="${H-29}" stroke="${v===1?"#657d92":"#e3eaf0"}" ${v===1?'stroke-dasharray="4 4"':''}/><text x="${X(v)}" y="${H-9}" text-anchor="middle">${v}×</text>`;
    unique.forEach((row,i)=>{
      const y=T+17+i*step,label=effectLabel(row);
      svg+=`<text x="0" y="${y+4}" style="fill:#172a3d;font-size:12px">${esc(label)}</text>`;
      const counterparts=state.orCompare==="both"?["M0","M2"].map(model=>all.find(r=>r.model===model&&effectKey(r)===effectKey(row))).filter(Boolean):[row];
      counterparts.forEach((r,j)=>{const value=effectOR(r),dy=state.orCompare==="both"?(j===0?-5:5):0,color=modelColor(r.model);
        svg+=`<line x1="${X(1)}" x2="${X(value)}" y1="${y+dy}" y2="${y+dy}" stroke="${color}" stroke-width="2"/><circle cx="${X(value)}" cy="${y+dy}" r="5" fill="${color}"><title>${esc(modelName(r.model))} · ${esc(label)}: ${ratio(value)}</title></circle>`;
      });
      svg+=`<text x="${W-5}" y="${y+4}" text-anchor="end" style="fill:#172a3d;font-size:11px">${counterparts.map(r=>`${r.model}: ${ratio(effectOR(r))}`).join(" · ")}</text>`;
    });
    svg+='</svg>';
    const categories=[...new Set(rows.filter(r=>["device","medium","continent","weekday","hour_block"].includes(r.feature)).map(r=>r.feature))];
    const reference=categories.map(feature=>{const refs=[...new Set(rows.filter(r=>r.feature===feature).map(r=>r.contrast.split(" vs ")[1]))];
      return refs.length===1?`${featureNames[feature]} — reference: ${comparisonLabel({feature,contrast:refs[0]+" vs "+refs[0]}).split(" vs ")[0]}`:"";
    }).filter(Boolean).join(" · ");
    return controls+(reference?`<p class="note">${esc(reference)}</p>`:"")+`<div class="or-scroll">${svg}</div><p class="small mobile-scroll-hint">Scroll horizontally to inspect every comparison and value.</p>`+
      legend([[modelName("M0"),modelColor("M0")],[modelName("M2"),modelColor("M2")]])+
      `<p class="note">Logarithmic odds-ratio axis; 1× means no estimated conditional association. Above 1× indicates higher odds and below 1× lower odds, not a probability change. These regularized associations are not causal; no coefficient confidence intervals are saved. Doubling of (1+x) means x=2 becomes x=5. Search interest uses the saved ten-index-point contrast exactly once.</p>`+
      `<details><summary>Complete effects and comparisons</summary>${table(["Model","Feature","Comparison","Adjusted odds ratio"],all.filter(r=>r.model===state.trendsModel).map(r=>[
        modelName(r.model),featureNames[r.feature]||r.feature,comparisonLabel(r),ratio(effectOR(r))]))}</details>`;
  }
  function ablation(k) {
    const rows=data.trends[k].ablation.filter(r=>r.model==="M2"&&r.split==="december_validation").sort((a,b)=>b.delta_log_loss-a.delta_log_loss);
    if(!rows.length)return `<div class="empty">December ablation unavailable.</div>`;
    const scale=Math.max(.00005,...rows.flatMap(r=>[Math.abs(r.ci_low),Math.abs(r.ci_high),Math.abs(r.delta_log_loss)]))*1.12;
    const W=820,L=230,R=130,T=12,step=34,H=T+rows.length*step+35,X=v=>L+(v+scale)/(2*scale)*(W-L-R);
    let svg=`<svg class="chart ablation-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Signed change in December validation log loss by removed feature group">`;
    svg+=`<line x1="${X(0)}" x2="${X(0)}" y1="${T}" y2="${H-28}" stroke="#62778c" stroke-dasharray="4 4"/>`;
    for(const tick of [-scale,0,scale])svg+=`<text x="${X(tick)}" y="${H-8}" text-anchor="middle">${tick.toFixed(4)}</text>`;
    rows.forEach((r,i)=>{const y=T+18+i*step,v=r.delta_log_loss,col=v>=0?palette.teal:palette.orange;
      svg+=`<text x="0" y="${y+4}" style="font-size:12px;fill:#172a3d">${esc(r.group)}</text><line x1="${X(0)}" x2="${X(v)}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="8" opacity=".55"/><line x1="${X(r.ci_low)}" x2="${X(r.ci_high)}" y1="${y}" y2="${y}" stroke="#273d54" stroke-width="2"/><circle cx="${X(v)}" cy="${y}" r="5" fill="${col}"><title>${esc(r.group)}: ${v.toFixed(5)}; interval ${r.ci_low.toFixed(5)} to ${r.ci_high.toFixed(5)}</title></circle><text x="${W-4}" y="${y+4}" text-anchor="end" style="fill:#172a3d">${v>=0?"+":""}${v.toFixed(5)}</text>`;
    });
    svg+="</svg>";
    return `<div class="or-scroll">${svg}</div><p class="note">Independent mature-November training → December validation experiment on ${modelName("M2")}; it is not recalculated for the selected period or Behavioral Model. Δ Log Loss = reduced − full. Positive favors retaining the group; negative means removal improved validation loss. Each reduced model is refit on the same training cohort and tested on the same December cohort. Intervals are saved normal approximations with cookie-clustered residuals. This is conditional predictive usefulness, not causal importance or additive contribution.</p>`+
      `<details><summary>Removed predictors and exact intervals</summary>${table(["Feature group","Removed predictors","Δ Log Loss","Interval low","Interval high"],rows.map(r=>[
        r.group,JSON.parse(r.removed).map(f=>featureNames[f]||f).join(", "),(r.delta_log_loss>=0?"+":"")+r.delta_log_loss.toFixed(6),r.ci_low.toFixed(6),r.ci_high.toFixed(6)]))}</details>`;
  }
  function evaluationOptions() {
    return [["gains","Cumulative gains"],["lift","Lift"],["calibration","Calibration"],["roc","ROC"],["precision_recall","Precision–recall"]];
  }
  function evalChart(k) {
    const options=evaluationOptions();if(!options.some(([v])=>v===state.evaluation))state.evaluation="gains";
    const {design,split,label}=evaluationScope(state.evaluationPeriod);
    const type=state.evaluation==="gains"||state.evaluation==="lift"?"ranking":state.evaluation;
    const focal=metric(k,state.trendsModel,design,split);
    const series=["M0","M2"].map(model=>{const rows=matched(data.trends[k].curves,model,design,split).filter(r=>r.curve===type);
      const points=rows.map(r=>type==="calibration"?[r.predicted,r.observed,`Predicted ${pct(r.predicted)}, observed ${pct(r.observed)}; n=${fmt(r.n)}`]:
        type==="ranking"?[r.coverage,state.evaluation==="lift"?r.lift:r.gains,`${pct(r.coverage)} selected; ${state.evaluation==="lift"?r.lift.toFixed(2)+"× lift":pct(r.gains)+" captured"}`]:
          [r.x,r.value,`${r.x.toFixed(3)}, ${r.value.toFixed(3)}`]);
      return {name:modelName(model),color:modelColor(model),points};});
    if(state.evaluation==="gains")series.unshift({name:"Random selection",color:palette.gray,dash:true,dots:false,points:[[0,0],[1,1]]});
    if(state.evaluation==="lift")series.unshift({name:"Random selection",color:palette.gray,dash:true,dots:false,points:[[0,1],[1,1]]});
    if(["calibration","roc"].includes(type))series.unshift({name:type==="calibration"?"Perfect calibration":"Random selection",color:palette.gray,dash:true,dots:false,points:[[0,0],[1,1]]});
    if(type==="precision_recall")series.unshift({name:"Observed prevalence",color:palette.gray,dash:true,dots:false,points:[[0,focal.prevalence],[1,focal.prevalence]]});
    const axis={gains:"Selected population share / Captured positive outcomes",lift:"Selected population share / Lift versus random",
      calibration:"Predicted probability / Observed outcome rate",roc:"False Positive Rate / True Positive Rate",
      precision_recall:"Recall / Precision"}[state.evaluation];
    const calibrationMax=type==="calibration"?Math.min(1,Math.max(...series.slice(1).flatMap(s=>s.points.flatMap(p=>[p[0],p[1]])))*1.15):1;
    if(type==="calibration")series[0].points=[[0,0],[calibrationMax,calibrationMax]];
    const upper=state.evaluation==="lift"?Math.max(1,...series.flatMap(s=>s.points.map(p=>p[1])))*1.08:calibrationMax;
    const ticks=type==="calibration"?[[0,"0%"],[calibrationMax/2,pct(calibrationMax/2,1)],[calibrationMax,pct(calibrationMax,1)]]:
      [[0,"0%"],[.25,"25%"],[.5,"50%"],[.75,"75%"],[1,"100%"]];
    const calRows=type==="calibration"?matched(data.trends[k].curves,state.trendsModel,design,split).filter(r=>r.curve==="calibration"):[];
    const detail=type==="calibration"?`<details><summary>Calibration-bin support</summary>${table(["Mean predicted","Observed rate","Eligible observations","Positive outcomes"],calRows.map(r=>[pct(r.predicted),pct(r.observed),fmt(r.n),fmt(r.positives)]))}</details>`:"";
    const interpretation={gains:"Above the diagonal means more positive outcomes captured than random selection at the same coverage.",
      lift:"Above 1× means more positive outcomes per selected observation than random selection.",
      calibration:"Points on the diagonal match predicted and observed rates; bins summarize eligible observations.",
      roc:"Above the diagonal indicates better positive-negative ranking than random selection.",
      precision_recall:"The horizontal baseline is observed prevalence in the selected evaluation cohort."}[state.evaluation];
    return lineChart(series,{xmin:0,xmax:type==="calibration"?calibrationMax:1,ymax:upper,
      xticks:ticks,width:type==="calibration"?420:760,height:type==="calibration"?420:265,square:type==="calibration",
      label:axis,format:state.evaluation==="lift"?(v=>v.toFixed(1)+"×"):(v=>pct(v,0)),axis})+
      `<p class="note">${esc(interpretation)} ${label}; matched populations and period. Search interest is retrospectively normalized, not verified point-in-time available. Propensity ranking does not identify incremental treatment effects.</p>`+detail;
  }
  function modelDefinition(k, holdout) {
    const meta=data.trends[k].metadata,spec=meta.specifications[state.trendsModel];
    const scope=holdout?evaluationScope(state.evaluationPeriod):{design:"full_history",split:"full_history",label:"Full-history fit",train:"Nov–Jan",evaluation:"Retrospective fit"};
    const m=metric(k,state.trendsModel,scope.design,scope.split);
    const series=data.trends[k].timeseries.filter(r=>r.model===state.trendsModel&&r.design===scope.design&&r.split===scope.split&&r.granularity==="daily");
    const first=series.map(r=>r.first_observation).sort()[0],last=series.map(r=>r.last_observation).sort().at(-1);
    const groups=[
      ["Context",spec.context],["Behavior and duration",spec.counts],["Flags",spec.flags],["External",spec.external]
    ].filter(([,features])=>features.length);
    const featureList=groups.map(([group,features])=>`<p><b>${esc(group)}:</b> ${features.map(f=>esc(featureNames[f]||f)).join(", ")}</p>`).join("");
    const exactList=groups.map(([group,features])=>[group,features.join(", ")]);
    return `<section class="model-spec"><div><span class="spec-label">What is predicted?</span><strong>${esc(LABELS[k])}</strong><p>${esc(targetDef(k))}</p><small>${esc(landmark(k))} · ${unit(k)} · ${fmt(m.n)} eligible in selected scope</small></div>
      <div><span class="spec-label">Which information?</span><strong>${esc(modelName(state.trendsModel))}</strong><p>Fixed L2 logistic regression, C=${esc(meta.hyperparameters.C)}. ${state.trendsModel==="M2"?"Adds prior-calendar-day search interest.":"Uses KPI-specific behavioral and contextual inputs."}</p><small>${groups.map(([group])=>group).join(" · ")}</small></div>
      <div><span class="spec-label">When is it evaluated?</span><strong>${esc(scope.label)}</strong><p>${esc(scope.train)} → ${esc(scope.evaluation)}. ${fmt(m.train_n)} training observations (${fmt(m.train_positives)} positive); ${fmt(m.n)} evaluated (${fmt(m.positives)} positive).</p><small>Observed evaluation dates ${esc(first)}–${esc(last)} · mature labels only</small></div>
      <details class="spec-details"><summary>Exact inputs and preprocessing</summary>${featureList}${table(["Group","Persisted feature names"],exactList)}<p class="note">Numeric counts: ${esc(spec.transform)}. Missing numeric values: ${esc(spec.missing)}. Categorical inputs use one-hot encoding; preprocessing is fitted on training rows. Both matched specifications refit all coefficients. M2 here is not the archived legacy_M2 engagement/purchase identifier.</p></details></section>`+
      `<div class="model-timeline"><span class="${!holdout?"active":""}">Full history · retrospective fit</span><span class="${holdout&&state.evaluationPeriod==="december"?"active":""}">Mature November → December validation</span><span class="${holdout&&state.evaluationPeriod==="january"?"active":""}">Mature pre-January → January holdout</span></div>`;
  }
  function modelComparison(k, scope) {
    const a=metric(k,"M0",scope.design,scope.split),b=metric(k,"M2",scope.design,scope.split);
    if(a.n!==b.n||a.positives!==b.positives)throw Error("Matched model populations differ");
    const accuracy=model=>data.trends[k].temporal_accuracy.find(r=>r.model===model&&r.split===scope.split&&r.granularity===state.granularity);
    const aa=accuracy("M0"),bb=accuracy("M2"),paired=data.trends[k].paired.find(r=>r.design===scope.design&&r.split===scope.split);
    const change=(x,y,digits=4)=>`${y-x>=0?"+":""}${(y-x).toFixed(digits)}`;
    const rateChange=(x,y)=>pp(y-x);
    const cells=[
      ["Observed rate",pct(a.positives/a.n),pct(b.positives/b.n),"Same cohort"],
      ["Mean predicted rate",pct(a.predicted),pct(b.predicted),rateChange(a.predicted,b.predicted)],
      ["ROC AUC · higher better",a.roc_auc.toFixed(3),b.roc_auc.toFixed(3),change(a.roc_auc,b.roc_auc,3)],
      ["Log Loss · lower better",a.log_loss.toFixed(5),b.log_loss.toFixed(5),change(a.log_loss,b.log_loss,5)],
      ["Brier score · lower better",a.brier.toFixed(5),b.brier.toFixed(5),change(a.brier,b.brier,5)],
      ["Average precision · higher better",pct(a.average_precision),pct(b.average_precision),rateChange(a.average_precision,b.average_precision)],
      ["Calibration bias · toward zero",pp(a.calibration_bias),pp(b.calibration_bias),rateChange(a.calibration_bias,b.calibration_bias)],
      [`${state.granularity==="daily"?"Daily":"Weekly"} weighted rate RMSE · lower better`,pct(aa.weighted_rate_rmse),pct(bb.weighted_rate_rmse),rateChange(aa.weighted_rate_rmse,bb.weighted_rate_rmse)],
      ["Top-decile precision · higher better",pct(a.top_precision),pct(b.top_precision),rateChange(a.top_precision,b.top_precision)],
      ["Top-decile lift · higher better",a.top_lift.toFixed(2)+"×",b.top_lift.toFixed(2)+"×",change(a.top_lift,b.top_lift,2)+"×"],
      ["Top-decile outcomes captured",pct(a.top_gains),pct(b.top_gains),rateChange(a.top_gains,b.top_gains)]
    ];
    const peerRows=cells.map(([label,baseline,extended,delta])=>`<tr><td>${esc(label)}</td><td>${esc(baseline)}</td><td>${esc(extended)}</td><td>${esc(delta)}</td></tr>`).join("");
    const interval=paired?`<p class="comparison-result"><b>Paired Log Loss improvement:</b> ${paired.loss_improvement>=0?"+":""}${paired.loss_improvement.toFixed(5)} (cookie-clustered normal interval ${paired.ci_low.toFixed(5)} to ${paired.ci_high.toFixed(5)}). Positive favors ${modelName("M2")}; the interval ${paired.ci_low<=0&&paired.ci_high>=0?"spans":"does not span"} zero.</p>`:
      `<p class="comparison-result">Full-history fit is in-sample; paired temporal improvement is reported only for December and January.</p>`;
    const baseline=`<p class="note">Constant-probability benchmark Log Loss: ${a.baseline_log_loss.toFixed(5)}. This uses training prevalence and is distinct from the Behavioral Model.</p>`;
    const summary=`<div class="comparison-summary">Same ${fmt(a.n)} eligible ${unit(k)} and ${fmt(a.positives)} positive outcomes for both separately fitted specifications. ${scope.label}. The selected ${state.granularity} RMSE is weighted by bucket population; unweighted RMSE is ${pct(aa.rate_rmse)} vs ${pct(bb.rate_rmse)}.</div>`;
    return panel("Matched model comparison","Same outcome, population and evaluation period",summary+
      `<div class="tablewrap"><table class="model-compare"><thead><tr><th>Measure</th><th><i class="swatch" style="background:${modelColor("M0")}"></i> ${modelName("M0")}</th><th><i class="swatch" style="background:${modelColor("M2")}"></i> ${modelName("M2")}</th><th>Change with search interest</th></tr></thead><tbody>${peerRows}</tbody></table></div>`+interval+
      `<details><summary>How to read these measures</summary><p>ROC AUC describes ranking. Log Loss and Brier measure probability quality. Calibration bias is mean predicted minus observed rate. Bucket rate RMSE describes temporal aggregate error. Lift is positive-outcome concentration among the top-ranked 10%; none of these measures treatment effect.</p>${baseline}<p>Top-decile coverage is 10% of ${fmt(a.n)} eligible observations; saved ranking counts can be fractional at tied-score boundaries. Captured outcomes equal ${exact(a.top_gains*a.positives)} vs ${exact(b.top_gains*b.positives)} equivalent positive outcomes.</p></details>`,"","full");
  }
  function models() {
    const k=state.kpi,hold=state.model==="holdout",design=hold?(state.evaluationPeriod==="december"?"november_development":"pre_january"):"full_history";
    const split=hold?(state.evaluationPeriod==="december"?"december_validation":"january_holdout"):"full_history";
    const m=metric(k,state.trendsModel,design,split),scope={design,split,label:hold?evaluationScope(state.evaluationPeriod).label:"Full-history retrospective fit"};
    if(!m)throw Error(`Missing matched metric: ${k} ${state.trendsModel} ${design} ${split}`);
    const controls=select("kpi",Object.entries(LABELS),"KPI")+select("trendsModel",[["M0",modelName("M0")],["M2",modelName("M2")]],"Specification")+
      (hold?select("evaluationPeriod",[["december","December"],["january","January"]],"Validation"):"");
    const h=heading("Predictive Models","Separate retrospective explanation from temporal generalization.",controls)+
      tabs("model",[["full","Full-data Analysis"],["holdout","Out-of-sample Validation"]])+modelDefinition(k,hold);
    const main=panel(hold?"Actual vs predicted":"Actual vs fitted",hold?"Matched retrospective validation · "+(state.evaluationPeriod==="december"?"December":"January"):"Matched full-history logistic regression",seriesFit(k,hold),
      select("granularity",[["weekly","Weekly"],["daily","Daily"]],"Aggregation")+select("measure",[["rate","Rate"],["volume","Expected positives"]],"View"),"full");
    const comparison=modelComparison(k,scope);
    const ablationPanel=`<details id="model-ablation"><summary>Which feature groups add predictive value? · Separate December experiment</summary>${panel("Feature-group ablation","Behavioral + Search Interest · mature November training → December validation",ablation(k))}</details>`;
    if(!hold)return h+comparison+main+panel("Adjusted associations","Odds ratios · matched full-history fit",odds(k),"","full")+ablationPanel+
      `<p class="note">Full-history fits and adjusted associations are retrospective. Use Out-of-sample Validation to judge temporal generalization.</p>`;
    const evaluation=panel("Predictive utility and reliability",(state.evaluationPeriod==="december"?"December validation":"January holdout")+" · one diagnostic at a time",
      evalChart(k),select("evaluation",evaluationOptions(),"Chart"),"full");
    return h+comparison+main+evaluation+ablationPanel+
      `<p class="note">Both specifications are separately fitted on identical cohorts. January is a retrospective temporal holdout, not a prospective production forecast. The Google Trends series was downloaded retrospectively.</p>`;
  }
  function sourceLinks(paths) {
    return `<div class="appendix-links">${paths.map(p=>`<div class="appendix-item"><a href="${repo+esc(p)}" target="_blank" rel="noopener">${esc(p)} ↗</a><p class="small tight">Published source and aggregate results</p></div>`).join("")}</div>`;
  }
  function appendix() {
    const h=heading("Technical Appendix","Supporting evidence for methodological review, not the main presentation.")+
      tabs("appendix",[["quality","Data & measurement"],["method","Model design"],["robust","Robustness"],["external","External context"]]);
    if(state.appendix==="quality"){
      const summary=data.overview[0],integrity=data.session_integrity[0];
      const revised=monthly(data.outcome_rates,"engagement_10s");
      const monthlyHistorical=monthly(data.outcome_rates,"engagement").map(r=>r.positives/r.n);
      return h+`<div class="cards">${card("Events",fmt(summary.events),"Raw GA4 event rows")}${card("Sessions",fmt(integrity.sessions),"Reconstructed sessions")}${card("Cookies",fmt(summary.cookies),"Observed identifiers")}${card("Observation window",fmt(summary.dates)+" days","Nov 1 – Jan 31")}</div>`+
        `<div class="grid equal">${panel("Engagement definition sensitivity","Monthly observed rates",lineChart([
          {name:"Historical engagement indicator",color:palette.gray,points:monthlyHistorical.map((v,i)=>[i,v])},
          {name:"Engagement 10s",color:palette.model,points:revised.map((r,i)=>[i,r.positives/r.n])}],
          {xmin:-.1,xmax:2.1,ymax:1,xticks:[[0,"Nov"],[1,"Dec"],[2,"Jan"]],height:255,label:"Monthly engagement definition sensitivity"}))}${panel("Data quality limitations","Interpretation guardrails",
          `<p>Event and session grains differ. Cookie identifiers do not establish unique individuals.</p><p>${fmt(data.calendar_integrity[0].days_without_cart)} dates lacked recorded cart events, concentrated in early November.</p><p>Purchase events are not settled orders. Masked acquisition fields and timestamp ties limit attribution.</p><p class="note">Historical engagement is a measurement diagnostic; Engagement 10s is the primary outcome.</p>`)}</div>`+
        panel("Analytical cohort reconciliation","All eligible observations",table(["Outcome","Observations","Positives","Rate"],Object.keys(LABELS).map(k=>{const r=rate(k,"full");return [LABELS[k],fmt(r.n),fmt(r.y),pct(r.rate)];})),"","full")+
        `<details><summary>Measurement validity and source checks</summary>${table(["Construct","Operational definition","Interpretation limit"],data.measurement_validity.map(r=>[r.construct,r.operational_definition,r.interpretation_limit]))}${table(["Source check","Result"],[["Reference commit",data.source_verification[0].reference_commit],["Matching checks",data.source_verification[0].matching_checks]])}</details>`+sourceLinks(["outputs/data_profile","outputs/assessment"]);
    }
    if(state.appendix==="method")return h+panel("Modeling architecture","Shared features available at prediction landmarks",
      `<div class="timeline"><div style="flex:1">Raw events → sessions</div><div style="flex:1">Landmark cohorts</div><div style="flex:1">Logistic regression</div></div>`+
      table(["Outcome","Landmark","Primary specification"],Object.keys(LABELS).map(k=>[LABELS[k],landmark(k),PRIMARY[k]]))+
      `<p class="note">Categorical one-hot encoding, log1p numeric transforms and train-only preprocessing. The two matched specifications are fixed L2 logistic regressions. ${modelName("M2")} adds prior-calendar-day Google Trends; both specifications use the same KPI-specific cohort and refit every coefficient.</p>`+
      `<div class="timeline"><div style="flex:1">Nov: train</div><div style="flex:1">Dec: validate</div><div style="flex:1">Jan: holdout</div></div><p class="note">Labels mature before each evaluation boundary. Full-history models describe retrospective associations and are not validation results.</p>`,"","full")+
      panel("Illustrative experiment design","Assumed improvement, not an observed causal effect",table(["Baseline","Target","Alpha","Power","Cookies per arm"],data.experiment_size.map(r=>[pct(r.control_rate),pct(r.treatment_rate),r.alpha,pct(r.power),fmt(r.cookies_per_arm)])),"","full")+
      `<details><summary>Statistical definitions and arithmetic</summary><p><b>Logistic regression:</b> Behavioral Model: logit(p)=α+βᵀx. Behavioral + Search Interest: logit(p)=α+βᵀx+γz. x is processed KPI-specific behavioral and contextual information; z is processed prior-day search interest. Both models refit all coefficients.</p><p><b>Probability aggregation:</b> expected outcomes=Σp; predicted rate=Σp/N; observed rate=Σy/N. <b>Adjusted odds ratio:</b> exp(β×contrast), conditional on other included predictors; it is not a probability ratio.</p><p><b>Log Loss:</b> mean[−y log(p)−(1−y)log(1−p)]. <b>ROC AUC:</b> probability a randomly drawn positive ranks above a negative, with ties handled in the saved implementation. <b>Calibration bias:</b> mean(p)−mean(y), shown in percentage points. <b>Rate RMSE:</b> square root of the mean squared bucket-rate errors; the dashboard labels weighted and unweighted variants separately.</p><p><b>Feature-group ablation:</b> validation Log Loss after removing and refitting a group minus full-model Log Loss. <b>Purchase-volume change:</b> (N₁−N₀)(r₀+r₁)/2 + (r₁−r₀)(N₀+N₁)/2 = N₁r₁−N₀r₀.</p></details>`+
      `<details><summary>Feature definitions and population limitations</summary><p>${esc(targetDef("engagement_10s"))}</p><p>${esc(targetDef("purchase"))}</p><p>${esc(targetDef("product"))}</p><p>${esc(targetDef("retention"))}</p><p>GA4 session number supplies the reported returning-visit marker, not verified prior history in this extract. First observed session means first in this extract, not necessarily first ever. The January retention cohort is shortened for seven-day label maturity.</p></details>`+sourceLinks(["scripts","outputs/full_history","outputs/temporal_validation"]);
    if(state.appendix==="robust"){
      const benchmark=[];
      for(const k of ["product","retention"]){const rows=data.models[k].metrics.filter(r=>r.period==="out_of_time"&&["behavioral","boosting"].includes(r.model));
        rows.forEach(r=>benchmark.push([LABELS[k],r.model==="boosting"?"XGBoost":"Logistic regression",fmt(r.n),Number(r.roc_auc).toFixed(3),Number(r.log_loss).toFixed(5)]));}
      const calibration=["product","retention"].flatMap(k=>data.robustness[k+"_recalibration"].map(r=>[LABELS[k],r.model,
        pct(r.prevalence),pct(r.predicted),Number(r.log_loss).toFixed(5)]));
      return h+`<div class="grid equal">${panel("Historical benchmark comparisons","Frozen January experiments; separate from current matched M0/M2",table(["Outcome","Algorithm","Eligible n","AUC","Log Loss"],benchmark)+
        `<p class="note">Historical experiments use their saved populations and specifications. Compare algorithms only within the same outcome and period.</p>`)}${panel("Calibration transfer","Frozen November → December recalibration → January",table(["Outcome","Specification","Observed","Predicted","Log Loss"],calibration))}</div>`+
        `<details><summary>Exploratory coefficient stability</summary><p>Ten-replicate cookie bootstrap ranges are exploratory stability ranges, not confidence intervals.</p>${table(["Outcome","Feature","Median OR","Replicate range"],["product","retention"].flatMap(k=>{
          const rows=data.robustness[k+"_bootstrap"].filter(r=>r.status==="ok"),keys=[...new Set(rows.map(effectKey))];
          return keys.map(key=>{const effect=rows.find(r=>effectKey(r)===key),vals=rows.filter(r=>effectKey(r)===key).map(r=>r.adjusted_odds_ratio).sort((a,b)=>a-b);return [LABELS[k],effectLabel(effect),ratio(vals[Math.floor(vals.length/2)]),`${ratio(vals[0])}–${ratio(vals.at(-1))}`];});}))}</details>`+
        `<details><summary>Historical business-rule selection</summary><p>Archived January holdout rules use their own saved behavioral populations. Gains are captured positives divided by all positives; precision is positive outcomes among selected observations. These are propensity-selection comparisons, not treatment-effect estimates, and are separate from current matched Google Trends evaluation.</p>${table(["Outcome","Rule","Top share","Selected positives","Captured positives","Precision"],["product","retention"].flatMap(k=>data.temporal[k].utility.filter(r=>r.split==="january_holdout"&&Math.abs(r.coverage-.1)<1e-8).map(r=>[LABELS[k],r.rule,pct(r.coverage,0),fmt(r.expected_positives),pct(r.gains),pct(r.precision)])))}</details>`+
        `<details><summary>Other frozen robustness experiments</summary><p>Recalibration, lag sensitivity, subgroups, and historical algorithm comparisons are retained in published aggregate files. Their evaluation scopes differ from matched Google Trends results.</p></details>`+sourceLinks(["outputs/robustness","outputs/models"]);
    }
    const comparisons=[];
    for(const k of Object.keys(LABELS))for(const period of [["november_development","december_validation","December"],["pre_january","january_holdout","January"]]){
      const a=metric(k,"M0",period[0],period[1]),b=metric(k,"M2",period[0],period[1]);
      comparisons.push([LABELS[k],period[2],fmt(a.n),pct(a.prevalence),Number(a.log_loss).toFixed(5),Number(b.log_loss).toFixed(5),
        (a.log_loss-b.log_loss).toFixed(5)]);
    }
    const trendPoints=data.trend_index.map(r=>[day(r.date),r.interest,`${r.date}: index ${r.interest}; product cohort n=${fmt(r.n)}`]);
    return h+panel("Saved Google Trends series","Worldwide search interest for “Google merch” · normalized index 0–100",
      lineChart([{name:"Prior-day input index (saved product dates)",color:palette.teal,points:trendPoints}],
        {xmin:0,xmax:91,ymin:0,ymax:100,xticks:[[0,"Nov 1"],[30,"Dec 1"],[61,"Jan 1"],[91,"Jan 31"]],format:v=>v.toFixed(0),height:225,
          label:"Saved daily Google Trends index",axis:"Matched product landmark date / Normalized index (0–100)"})+
      `<p class="note">The saved matched product series covers ${fmt(trendPoints.length)} dates. Each plotted index is the prior calendar day's worldwide Google Trends value, normalized 0–100, not search volume. November 1 lacks a prior-day observation. The source series was downloaded retrospectively; its normalization and historical point-in-time availability cannot be verified from these aggregates.</p>`,"","full")+
      panel("Search interest and calendar","Matched-population prior-day Google Trends experiments",
      table(["Outcome","Evaluation","Eligible n","Observed","Without Trends loss","With Trends loss","Improvement"],comparisons)+
      `<p class="note">All comparisons use matched M0/M2 cohorts. The normalized Google Trends history was downloaded retrospectively and may not match the value available at the time. This is not a prospective forecast.</p>`,"","full")+
      `<details><summary>Lag sensitivity and external data provenance</summary><p>Lag, calendar and external-context sensitivity experiments are frozen historical results. Dashboard-only regeneration reads repository-persisted aggregate files, not the raw Google Trends CSV.</p></details>`+sourceLinks(["outputs/trends_primary","outputs/robustness"]);
  }
  function render() {
    document.querySelectorAll("#nav button").forEach(button=>{
      button.classList.toggle("active",button.dataset.page===state.page);
      button.setAttribute("aria-current",button.dataset.page===state.page?"page":"false");
    });
    const titles={overview:"Overview",behavior:"User Behavior",models:"Predictive Models",appendix:"Technical Appendix"};
    document.getElementById("crumb").textContent="Analytics / "+titles[state.page];
    document.getElementById("app").innerHTML=({overview,behavior,models,appendix})[state.page]();
  }
  function rerenderKeepingDetails() {
    const open=[...document.querySelectorAll("details")].map((element,i)=>({id:element.id||i,open:element.open}));
    render();
    [...document.querySelectorAll("details")].forEach((element,i)=>{element.open=!!open.find(x=>x.id===(element.id||i))?.open;});
  }
  document.addEventListener("click",event=>{
    const button=event.target.closest("button");if(!button)return;
    if(button.dataset.page||button.dataset.go){
      state.page=button.dataset.page||button.dataset.go;
      for(const key of ["behavior","kpi","model","appendix","journey","trendsModel","factorGroup"])if(button.dataset[key])state[key]=button.dataset[key];
      if(button.dataset.behavior==="purchase"&&button.dataset.kpi)state.purchase=button.dataset.kpi;
      render();window.scrollTo(0,0);
    }else if(button.dataset.set){
      state[button.dataset.set]=button.dataset.value;
      if(button.dataset.set==="behavior")state.breakdown="behavior";
      rerenderKeepingDetails();
    }
  });
  document.addEventListener("change",event=>{
    if(event.target.dataset.key){state[event.target.dataset.key]=event.target.value;rerenderKeepingDetails();}
  });
  render();
}
