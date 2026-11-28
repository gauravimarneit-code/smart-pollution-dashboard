let chart;
const fmt = n => Number(n || 0).toFixed(1);
function airLabel(value){return value > 60 ? ["High","warn"] : value > 30 ? ["Moderate","warn"] : ["Low",""];}

async function loadDashboard(){
  const [summaryRes, readingsRes] = await Promise.all([fetch('/api/summary'),fetch('/api/readings?limit=40')]);
  const summary = await summaryRes.json();
  const readings = await readingsRes.json();
  const a = summary.averages;
  document.getElementById('pm25').textContent = fmt(a.pm25);
  document.getElementById('pm10').textContent = fmt(a.pm10);
  document.getElementById('co2').textContent = Math.round(a.co2 || 0);
  document.getElementById('temp').textContent = fmt(a.temperature);
  document.getElementById('pm25bar').style.width = Math.min((a.pm25||0)/150*100,100)+'%';
  document.getElementById('pm10bar').style.width = Math.min((a.pm10||0)/250*100,100)+'%';
  document.getElementById('co2bar').style.width = Math.min((a.co2||0)/1500*100,100)+'%';
  document.getElementById('tempbar').style.width = Math.min((a.temperature||0)/50*100,100)+'%';
  document.getElementById('updated').textContent = 'Updated ' + new Date().toLocaleTimeString();
  renderChart(readings.slice().reverse());
  renderTable(readings.slice(0,12));
  renderLocations(readings);
  loadAnomalies();
}
function renderChart(rows){
  const labels=rows.map(r=>new Date(r.recorded_at).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}));
  const ctx=document.getElementById('trendChart');
  if(chart) chart.destroy();
  chart=new Chart(ctx,{type:'line',data:{labels,datasets:[
    {label:'PM2.5',data:rows.map(r=>r.pm25),borderColor:'#0d9b8a',backgroundColor:'#0d9b8a18',fill:true,tension:.35,pointRadius:1},
    {label:'PM10',data:rows.map(r=>r.pm10),borderColor:'#e3a34b',backgroundColor:'transparent',tension:.35,pointRadius:1}
  ]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{position:'bottom',labels:{boxWidth:8,usePointStyle:true,font:{size:10}}}},scales:{x:{grid:{display:false},ticks:{maxTicksLimit:7,font:{size:9}}},y:{beginAtZero:true,grid:{color:'#eef2f4'},ticks:{font:{size:9}}}}}});
}
function renderTable(rows){
  document.getElementById('tableBody').innerHTML=rows.map(r=>`<tr><td>${escapeHtml(r.location)}</td><td>${fmt(r.pm25)}</td><td>${fmt(r.pm10)}</td><td>${Math.round(r.co2)}</td><td>${fmt(r.temperature)}°C</td><td>${new Date(r.recorded_at).toLocaleString()}</td></tr>`).join('');
}
function renderLocations(rows){
  const latest={};
  rows.forEach(r=>{if(!latest[r.location] || r.recorded_at>latest[r.location].recorded_at)latest[r.location]=r;});
  document.getElementById('locations').innerHTML=Object.values(latest).map(r=>{
    const [label,cls]=airLabel(r.pm25);
    return `<div class="location"><span>${escapeHtml(r.location)} <em class="pill ${cls}">${label}</em></span><span>${fmt(r.pm25)} <small>PM2.5</small></span></div>`;
  }).join('');
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
document.getElementById('refreshBtn').addEventListener('click',loadDashboard);
document.getElementById('demoBtn').addEventListener('click',async()=>{
  const b=document.getElementById('demoBtn');b.disabled=true;b.textContent='Adding…';
  try{await fetch('/api/demo-reading',{method:'POST'});await loadDashboard();}
  finally{b.disabled=false;b.textContent='＋ Add demo reading';}
});
loadDashboard();
setInterval(loadDashboard,30000);

// ---------------------------------------------------------------- ML panels
let fChart;
const catCls = c => (c === 'Good' ? '' : 'warn');

async function initForecast(){
  const sel = document.getElementById('forecastLoc');
  const m = await (await fetch('/api/ml/models')).json();
  const locs = Object.keys((m.metrics && m.metrics.forecast) || {});
  sel.innerHTML = locs.map(l => `<option>${escapeHtml(l)}</option>`).join('');
  sel.addEventListener('change', loadForecast);
  renderMetrics(m);
  if (locs.length) loadForecast();
}
async function loadForecast(){
  const loc = document.getElementById('forecastLoc').value;
  const res = await fetch('/api/ml/forecast?hours=12&location=' + encodeURIComponent(loc));
  if (!res.ok) return;
  const d = await res.json();
  const labels = d.predictions.map(p => new Date(p.time).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'}));
  if (fChart) fChart.destroy();
  fChart = new Chart(document.getElementById('forecastChart'), {type:'line', data:{labels, datasets:[
    {label:'Predicted PM2.5', data:d.predictions.map(p => p.pm25), borderColor:'#7c5cff', backgroundColor:'#7c5cff18', fill:true, tension:.35, pointRadius:2}
  ]}, options:{responsive:true, maintainAspectRatio:false, plugins:{legend:{display:false}},
     scales:{x:{grid:{display:false}, ticks:{font:{size:9}}}, y:{beginAtZero:true, grid:{color:'#eef2f4'}, ticks:{font:{size:9}}}}}});
  const worst = d.predictions.reduce((a, b) => b.pm25 > a.pm25 ? b : a);
  document.getElementById('forecastTags').innerHTML =
    `<span class="pill ${catCls(worst.category)}">Peak ${fmt(worst.pm25)} µg/m³ · ${worst.category}</span>`;
}
async function loadAnomalies(){
  const rows = await (await fetch('/api/ml/anomalies?limit=6')).json();
  document.getElementById('anomalyBody').innerHTML = rows.map(r =>
    `<tr><td>${escapeHtml(r.location)}</td><td>${fmt(r.pm25)}</td><td>${fmt(r.pm10)}</td><td>${Math.round(r.co2)}</td><td>${new Date(r.recorded_at).toLocaleString()}</td></tr>`
  ).join('') || '<tr><td colspan="5">No anomalies found</td></tr>';
}
function renderMetrics(m){
  document.getElementById('trainedAt').textContent = m.trained_at ? 'Trained ' + new Date(m.trained_at).toLocaleString() : 'Not trained';
  const f = (m.metrics && m.metrics.forecast) || {};
  let html = Object.entries(f).map(([loc, v]) =>
    `<div class="location"><span>${escapeHtml(loc)}</span><span>${v.gradient_boosting_mae} <small>MAE (naive ${v.naive_last_value_mae})</small></span></div>`).join('');
  if (m.metrics && m.metrics.classifier)
    html += `<div class="location"><span>AQI classifier</span><span>${(m.metrics.classifier.accuracy*100).toFixed(1)}% <small>accuracy</small></span></div>`;
  document.getElementById('modelMetrics').innerHTML = html;
}
document.getElementById('clsBtn').addEventListener('click', async () => {
  const body = {pm10:+clsPm10.value, co2:+clsCo2.value, temperature:+clsTemp.value};
  const res = await fetch('/api/ml/classify', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  if (!res.ok) { clsResult.textContent = 'Could not classify.'; return; }
  const d = await res.json();
  clsResult.innerHTML = `<strong>${d.category}</strong>` + Object.entries(d.probabilities).map(([k, v]) =>
    `<div class="bar"><b>${k}</b><span><i style="width:${v*100}%"></i></span>${(v*100).toFixed(0)}%</div>`).join('');
});
document.getElementById('retrainBtn').addEventListener('click', async () => {
  const b = document.getElementById('retrainBtn'); b.disabled = true; b.textContent = 'Training…';
  try { await fetch('/api/ml/retrain', {method:'POST'}); const m = await (await fetch('/api/ml/models')).json(); renderMetrics(m); loadForecast(); loadAnomalies(); }
  finally { b.disabled = false; b.textContent = '⟳ Retrain'; }
});
initForecast();
