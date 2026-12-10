const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const {PRIMARY, LABELS, GROUPS, monthly, effectOR, effectKey, effectLabel, comparisonLabel,
  modelName, modelColor, segmentContribution, evaluationScope, matched, funnelCounts} = require("../scripts/product_report.js");
const symmetric = (a,b) => ({volume:(b.n-a.n)*(a.rate+b.rate)/2,
  conversion:(b.rate-a.rate)*(a.n+b.n)/2,change:b.y-a.y});
const root = path.join(__dirname, "../outputs");
const html = fs.readFileSync(path.join(root, "report.html"), "utf8");
const data = JSON.parse(html.match(/<script id="data" type="application\/json">(.*?)<\/script>/s)[1]);
const frontend = fs.readFileSync(path.join(__dirname, "../scripts/product_report.js"), "utf8");
const template = fs.readFileSync(path.join(__dirname, "../scripts/product_template.html"), "utf8");
const archivedRows = (target, table) => {
  const [header, ...lines] = fs.readFileSync(path.join(root,"models",`${target}_${table}.csv`),"utf8").trim().split("\n");
  const names=header.split(",");
  return lines.map(line=>Object.fromEntries(line.split(",").map((value,i)=>[names[i],value])));
};
function modelScope(data, target, model, period) {
  const bundle=data.models[target];
  const samePopulation=row=>row.target===target&&row.period===period&&row.population==="all";
  const sameModel=row=>samePopulation(row)&&row.model===model;
  const focal=bundle.metrics.find(sameModel);
  if(!focal)return null;
  const restrict=name=>bundle[name].filter(sameModel);
  return {focal,curves:restrict("curves"),slices:restrict("slices"),effects:restrict("effects"),
    utility:restrict("utility"),peers:bundle.metrics.filter(samePopulation),
    challenges:bundle.challenges.filter(row=>samePopulation(row)&&[row.model,row.reference].includes(model))};
}

// The active HTML is rebuilt from saved aggregate files, including historical experiments.
test("standalone output embeds saved aggregates and V2 navigation", () => {
  assert.equal((template.match(/data-page="/g)||[]).length, 4);
  assert.match(template, /<svg viewBox="0 0 24 24">/);
  assert.doesNotMatch(html, /<script[^>]*\ssrc=/);
  assert.equal(data.trend_index.length, fs.readFileSync(path.join(root,"robustness/product_timeseries.csv"),"utf8").trim().split("\n").length-1);
  assert.ok(data.trend_index.every(r=>Number.isFinite(r.n)&&r.n>0));
  assert.deepEqual(Object.keys(data.models),["product","retention"]);
  assert.deepEqual(Object.keys(data.robustness).sort(),["product_bootstrap","product_recalibration","product_segments",
    "retention_bootstrap","retention_recalibration","retention_segments"]);
  assert.ok(data.full.product.timeseries.every(r=>r.granularity==="weekly"));
  assert.ok(data.period_segments.length>0);
  for(const k of ["product","retention"])assert.ok(data.robustness[k+"_segments"].length>0);
  assert.doesNotMatch(fs.readFileSync(path.join(__dirname,"../scripts/render_report.py"),"utf8"), /load_trends\(/);
});

test("primary tasks keep historical logistic specifications", () => {
  assert.deepEqual(Object.keys(PRIMARY),["engagement_10s","retention","purchase","product"]);
  assert.equal(PRIMARY.engagement_10s,"legacy_M2");
  assert.equal(PRIMARY.purchase,"legacy_M2");
  assert.equal(PRIMARY.retention,"behavioral");
  assert.equal(PRIMARY.product,"behavioral");
  assert.equal(Object.keys(LABELS).length,4);
});

test("monthly trend excludes the all-period row and complete contrasts remain available", () => {
  for(const k of Object.keys(LABELS)){
    assert.deepEqual(monthly(data.outcome_rates,k).map(r=>r.month),["2020-11","2020-12","2021-01"]);
    const effects=archivedRows(k,"effects");
    assert.ok(effects.length>0);
    assert.deepEqual([...new Set(effects.map(r=>r.feature).filter(f=>!Object.values(GROUPS).flat().includes(f)))],[]);
  }
  assert.doesNotMatch(frontend,/slice\(0,24\)/);
});

test("symmetric purchase decomposition covers both outcomes and all ordered month pairs", () => {
  assert.equal(data.purchase_decomposition.length,12);
  for(const k of ["purchase","product"]){
    const rows=data.purchase_decomposition.filter(r=>r.target===k);
    assert.deepEqual(rows.map(r=>[r.from,r.to]),[["2020-11","2020-12"],["2020-11","2021-01"],
      ["2020-12","2020-11"],["2020-12","2021-01"],["2021-01","2020-11"],["2021-01","2020-12"]]);
    for(const r of rows){
      const a=data.outcome_rates.find(x=>x.target===k&&x.month===r.from),b=data.outcome_rates.find(x=>x.target===k&&x.month===r.to);
      const d=symmetric({n:a.n,y:a.positives,rate:a.positives/a.n},{n:b.n,y:b.positives,rate:b.positives/b.n});
      assert.ok(Math.abs(d.volume-r.traffic_component)<1e-8);
      assert.ok(Math.abs(d.conversion-r.conversion_component)<1e-8);
      assert.ok(Math.abs(d.volume+d.conversion-r.purchase_change)<1e-8);
    }
  }
  const r=data.purchase_decomposition.find(x=>x.target==="purchase"&&x.from==="2020-12"&&x.to==="2021-01");
  assert.equal(r.purchase_change,-1018);
  assert.ok(Math.abs(r.traffic_component+225.959388)<1e-6);
  assert.ok(Math.abs(r.conversion_component+792.040612)<1e-6);
});

test("ordered funnel counts are monotonic and stage denominators remain separate", () => {
  for(const row of data.ordered_funnel){
    const counts=funnelCounts(row);
    assert.equal(counts.length,5);
    for(let i=1;i<counts.length;i++){assert.ok(counts[i]<=counts[i-1]);assert.ok(counts[i]/counts[0]<=1);}
  }
  assert.match(frontend,/function stageTrend\(/);
  assert.match(frontend,/Monthly conditional stage transition rates/);
  assert.doesNotMatch(frontend,/barmode:\s*"group"/);
});

test("segment dimensions switch across full and maturity-restricted populations", () => {
  for(const k of Object.keys(LABELS)){
    const dims=new Set(data.full[k].segments.map(r=>r.dimension));
    for(const d of ["behavior","historical_visit","device","continent","medium"])assert.ok(dims.has(d),`${k} ${d}`);
  }
  for(const k of ["product","retention"]){
    for(const [period,design,split] of [["validation","november_development","december_validation"],["out_of_time","pre_january","january_holdout"]]){
      const rows=data.robustness[k+"_segments"].filter(r=>r.period===period&&r.dimension==="device");
      const m=matched(data.trends[k].metrics,"M0",design,split)[0];
      assert.equal(rows.reduce((n,r)=>n+r.n,0),m.n);
      assert.equal(rows.reduce((n,r)=>n+r.positives,0),m.positives);
    }
  }
  for(const k of ["purchase","engagement_10s"]){
    for(const period of ["train","validation","out_of_time"]){
      const rows=data.period_segments.filter(r=>r.target===k&&r.period===period&&r.dimension==="device");
      assert.ok(rows.length>0);
      const total=rows.reduce((n,r)=>n+r.n,0);
      assert.ok(total>0&&total<=data.outcome_rates.find(r=>r.target===k&&r.month==="all").n);
    }
  }
  assert.match(frontend,/GA4 session number supplies the reported returning-visit marker/);
});

test("Google Trends ten-point odds ratio is consistent for chart and table", () => {
  for(const k of Object.keys(LABELS)){
    const r=data.trends[k].effects.find(x=>x.model==="M2"&&x.feature==="google_merch_interest_lag1");
    assert.match(r.contrast,/10 index points higher/);
    assert.ok(Math.abs(effectOR(r)-r.adjusted_odds_ratio_10)<1e-10);
    assert.ok(Math.abs(Math.pow(r.adjusted_odds_ratio,10)-effectOR(r))<1e-6);
  }
  assert.match(frontend,/const values=scaleRows\.map\(effectOR\)/);
  assert.match(frontend,/ratio\(effectOR\(r\)\)/);
});

test("matched model labels, colors and evaluation cohorts remain stable", () => {
  assert.equal(modelName("M0"),"Behavioral Model");
  assert.equal(modelName("M2"),"Behavioral + Search Interest");
  assert.notEqual(modelColor("M0"),modelColor("M2"));
  assert.match(frontend,/trendsModel: "M2"/);
  for(const period of ["december","january"]){
    const scope=evaluationScope(period);
    for(const k of Object.keys(LABELS)){
      const a=matched(data.trends[k].metrics,"M0",scope.design,scope.split)[0];
      const b=matched(data.trends[k].metrics,"M2",scope.design,scope.split)[0];
      assert.equal(a.n,b.n);
      assert.equal(a.positives,b.positives);
      assert.ok(a.train_n>0&&a.train_positives>0);
    }
  }
  assert.match(frontend,/modelColor\("M0"\)/);
  assert.match(frontend,/modelColor\("M2"\)/);
});

test("effects use full feature and comparison identities", () => {
  for(const k of Object.keys(LABELS))for(const model of ["M0","M2"]){
    const rows=data.trends[k].effects.filter(r=>r.model===model);
    assert.equal(new Set(rows.map(effectKey)).size,rows.length);
    assert.equal(new Set(rows.map(effectLabel)).size,rows.length);
    for(const row of rows)assert.ok(comparisonLabel(row).length>0);
  }
  const trends=data.trends.product.effects.find(r=>r.model==="M2"&&r.feature==="google_merch_interest_lag1");
  assert.equal(comparisonLabel(trends),"10 index points higher");
  assert.match(frontend,/Common KPI scale/);
  assert.match(frontend,/Compare both specifications/);
});

test("segment contributions reconcile with overall rate differences", () => {
  let comparisons=0;
  for(const k of Object.keys(LABELS)){
    for(const [from,to] of [["train","validation"],["validation","out_of_time"]]){
      const source=["product","retention"].includes(k)?data.robustness[k+"_segments"]:data.period_segments;
      const before=source.filter(r=>r.dimension==="device"&&r.period===from&&(!r.target||r.target===k));
      const after=source.filter(r=>r.dimension==="device"&&r.period===to&&(!r.target||r.target===k));
      if(!before.length||!after.length)continue;
      comparisons++;
      const n0=before.reduce((n,r)=>n+r.n,0),n1=after.reduce((n,r)=>n+r.n,0);
      const keys=new Set([...before,...after].map(r=>r.segment));
      const contribution=[...keys].reduce((sum,key)=>sum+segmentContribution(before.find(r=>r.segment===key),after.find(r=>r.segment===key),n0,n1),0);
      const delta=after.reduce((n,r)=>n+r.positives,0)/n1-before.reduce((n,r)=>n+r.positives,0)/n0;
      assert.ok(Math.abs(contribution-delta)<1e-12);
    }
  }
  assert.ok(comparisons>=4);
});

test("diagnostic scope and metric labels are explicit", () => {
  for(const k of Object.keys(LABELS))for(const [design,split] of [["november_development","december_validation"],["pre_january","january_holdout"]]){
    const a=matched(data.trends[k].metrics,"M0",design,split)[0],b=matched(data.trends[k].metrics,"M2",design,split)[0];
    assert.equal(a.n,b.n);assert.equal(a.positives,b.positives);
  }
  assert.match(frontend,/Historical business-rule selection/);
  assert.doesNotMatch(frontend,/basic\.push\(\["rules"/);
  for(const label of ["False Positive Rate / True Positive Rate","Recall / Precision","Predicted probability / Observed outcome rate","Selected population share / Captured positive outcomes","Selected population share / Lift versus random"])assert.ok(frontend.includes(label));
});
const focal = {target:"product", model:"boosting", period:"out_of_time", population:"all"};
const wrong = [
  {...focal, model:"behavioral"},
  {...focal, period:"validation"},
  {...focal, target:"retention"},
  {...focal, population:"unseen"},
];
const fixture = {models:{product:{
  metrics:[focal, ...wrong], curves:[focal, ...wrong], slices:[focal, ...wrong],
  effects:[focal, ...wrong], utility:[focal, ...wrong],
  challenges:[{...focal, reference:"history"}, {...wrong[0], reference:"history"}, {...wrong[1], reference:"history"}],
}}};

test("selection isolates target, model, period and population", () => {
  const view = modelScope(fixture, "product", "boosting", "out_of_time");
  for (const key of ["curves", "slices", "effects", "utility"]) assert.deepEqual(view[key], [focal]);
  assert.deepEqual(view.peers, [focal, wrong[0]]);
  assert.deepEqual(view.challenges, [{...focal, reference:"history"}]);
  assert.equal(modelScope(fixture, "product", "boosting", "in_sample"), null);
});

test("embedded report reconciles every calibration curve and shortlisted model", () => {
  for (const target of ["engagement_10s","purchase","product","retention"]) {
    const bundle={metrics:archivedRows(target,"metrics"),curves:archivedRows(target,"curves"),
      slices:[],effects:[],utility:[],challenges:[]};
    const archived={models:{[target]:bundle}};
    const selection=JSON.parse(fs.readFileSync(path.join(root,"models",`${target}_selection.json`),"utf8"));
    assert.ok(modelScope(archived,target,selection.selected,"out_of_time"));
    for (const metric of bundle.metrics) {
      const view = modelScope(archived, target, metric.model, metric.period);
      assert.equal(view.focal.n, metric.n);
      const cal = view.curves.filter(r => r.curve === "calibration");
      assert.equal(cal.reduce((sum, r) => sum + Number(r.n), 0), Number(metric.n));
      assert.equal(cal.reduce((sum, r) => sum + Number(r.positives), 0), Number(metric.positives));
      assert.ok(view.peers.every(r => r.n === metric.n && r.positives === metric.positives));
    }
  }
  assert.deepEqual(Object.keys(data.models),["product","retention"]);
});

test("dashboard focal values agree with the shared saved model tables", () => {
  const root = path.join(__dirname, "../outputs");
  for (const target of ["product","retention"]) {
    const archived=archivedRows(target,"metrics").filter(r=>r.period==="out_of_time"&&["behavioral","boosting"].includes(r.model));
    const embedded=data.models[target].metrics.filter(r=>r.period==="out_of_time"&&["behavioral","boosting"].includes(r.model));
    for (const metric of embedded) {
      const saved=archived.find(r=>r.model===metric.model);
      assert.ok(saved);
      assert.equal(metric.n,Number(saved.n));
      assert.equal(metric.positives,Number(saved.positives));
      assert.ok(Math.abs(metric.log_loss-Number(saved.log_loss))<1e-10);
    }
  }
});
