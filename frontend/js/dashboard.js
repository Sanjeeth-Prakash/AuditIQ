/* CallQA · dashboard.js — ApexCharts + CountUp.js + Lucide */

const API = '';

// ── Theme-aware palette ────────────────────────────────────────────────────────
function isDark() {
  return document.documentElement.getAttribute('data-theme') === 'dark';
}

function palette() {
  const dark = isDark();
  return {
    accent:  dark ? '#7c8bff' : '#4f5ef7',
    ok:      dark ? '#34d399' : '#16a34a',
    bad:     dark ? '#f87171' : '#dc2626',
    warn:    dark ? '#fbbf24' : '#d97706',
    muted:   dark ? '#666676' : '#7a7a88',
    ink2:    dark ? '#b8b8c8' : '#3a3a44',
    paper2:  dark ? '#18181d' : '#f7f7f8',
    line:    dark ? 'rgba(255,255,255,0.08)' : '#e4e4e9',
    apexMode: dark ? 'dark' : 'light',
    apexBg:   dark ? '#111115' : '#ffffff',
  };
}

function apexDefaults() {
  const p = palette();
  return {
    chart: { background: p.apexBg, toolbar: { show: false }, fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif' },
    theme: { mode: p.apexMode },
    grid: { borderColor: p.line, strokeDashArray: 3 },
    tooltip: { theme: p.apexMode, style: { fontFamily: 'Inter, sans-serif', fontSize: '12px' } },
    dataLabels: { enabled: false },
  };
}

// ── State ──────────────────────────────────────────────────────────────────────
let allCalls = [];
let filteredCalls = [];
let currentPage = 1;
const PAGE_SIZE = 15;

let charts = {};

// ── Boot ───────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  lucide.createIcons();
  revealFades();
  loadDashboard();

  document.getElementById('applyFilters').addEventListener('click', applyFilters);
  document.getElementById('clearFilters').addEventListener('click', clearFilters);
  document.getElementById('filterSearch').addEventListener('keydown', e => { if (e.key === 'Enter') applyFilters(); });
  document.getElementById('prevPage').addEventListener('click', () => goPage(currentPage - 1));
  document.getElementById('nextPage').addEventListener('click', () => goPage(currentPage + 1));

  // Theme toggle
  document.getElementById('themeToggle')?.addEventListener('click', () => {
    const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('qa-theme', next);
    syncThemeIcons();
    // Re-render charts with new theme palette
    Object.values(charts).forEach(c => c.destroy());
    charts = {};
    renderCharts(allCalls.filter(c => c.status === 'complete' && c.overall_score != null), {});
  });

  // Sync icons with current theme
  function syncThemeIcons() {
    const t = document.documentElement.getAttribute('data-theme') || 'light';
    const sun  = document.getElementById('themeIconSun');
    const moon = document.getElementById('themeIconMoon');
    if (sun)  sun.style.display  = t === 'dark'  ? 'none' : '';
    if (moon) moon.style.display = t === 'light' ? 'none' : '';
  }
  syncThemeIcons();

  // Auto-refresh every 15s
  setInterval(loadDashboard, 15_000);
});

function revealFades() {
  const els = document.querySelectorAll('.fade-up');
  const io = new IntersectionObserver(entries => {
    entries.forEach(e => { if (e.isIntersecting) { e.target.classList.add('--visible'); io.unobserve(e.target); } });
  }, { threshold: 0.05 });
  els.forEach(el => io.observe(el));
}

// ── Load all data ──────────────────────────────────────────────────────────────
async function loadDashboard() {
  try {
    const [statsRes, callsRes] = await Promise.all([
      fetch(`${API}/api/stats`),
      fetch(`${API}/api/calls?page_size=500`),
    ]);
    if (!statsRes.ok || !callsRes.ok) throw new Error('API error');

    const stats = await statsRes.json();
    const callsData = await callsRes.json();

    allCalls = callsData.calls || callsData || [];
    filteredCalls = [...allCalls];

    renderKpis(stats);
    renderCharts(allCalls, stats);
    renderLeaderboard(allCalls);
    renderCallsTable();
    updateTimestamp();
  } catch (err) {
    console.warn('Dashboard load error:', err);
    // Render placeholders so the page isn't blank
    renderChartsPlaceholder();
  }
}

// ── KPI tiles ─────────────────────────────────────────────────────────────────
function renderKpis(stats) {
  animateCount('statTotal',    stats.total_calls    || 0, { decimalPlaces: 0 });
  animateCount('statAvgScore', stats.avg_score      || 0, { decimalPlaces: 1 });
  animateCount('statAvgPtp',   stats.avg_propensity_to_pay || 0, { decimalPlaces: 1 });
  animateCount('statPending',  stats.pending_calls || 0, { decimalPlaces: 0 });

  const sub = document.getElementById('statComplete');
  if (sub) sub.textContent = `${stats.complete_calls || 0} complete`;
}

function animateCount(id, end, opts = {}) {
  const el = document.getElementById(id);
  if (!el) return;
  if (window.CountUp) {
    new CountUp.CountUp(id, end, { duration: 1.4, useEasing: true, ...opts }).start();
  } else {
    el.textContent = end.toFixed(opts.decimalPlaces || 0);
  }
}

// ── Charts ────────────────────────────────────────────────────────────────────
function renderCharts(calls, stats) {
  renderTrendChart(calls);
  renderScoreDistChart(calls);
  renderNonPaymentChart(allCalls);
  renderPtpDonut(calls);
  renderComplaintChart(allCalls);
}

function renderTrendChart(calls) {
  const p = palette();
  const byDate = {};
  const now = Date.now();
  calls.forEach(c => {
    const d = new Date(c.created_at || c.processed_at || now);
    const key = d.toISOString().slice(0, 10);
    if (!byDate[key]) byDate[key] = { scores: [], csats: [] };
    byDate[key].scores.push(c.overall_score);
    if (c.csat_prediction != null) byDate[key].csats.push(c.csat_prediction);
  });

  const dates = Object.keys(byDate).sort().slice(-30);
  const scores = dates.map(d => +avg(byDate[d].scores).toFixed(1));
  const csats  = dates.map(d => +avg(byDate[d].csats).toFixed(1));

  const D = apexDefaults();
  mountOrUpdate('chartTrend', {
    ...D,
    chart: { ...D.chart, type: 'area', height: '100%', animations: { enabled: true, easing: 'easeinout', speed: 500 } },
    series: [{ name: 'QA score', data: scores }, { name: 'CSAT', data: csats }],
    xaxis: { categories: dates, labels: { style: { colors: p.muted, fontSize: '10px' }, rotate: -30 }, axisBorder: { show: false }, axisTicks: { show: false } },
    yaxis: { min: 0, max: 100, labels: { style: { colors: p.muted, fontSize: '11px' } } },
    colors: [p.accent, p.warn],
    stroke: { curve: 'smooth', width: 2 },
    fill: { type: 'gradient', gradient: { type: 'vertical', shadeIntensity: 0.3, opacityFrom: 0.2, opacityTo: 0.01 } },
    legend: { labels: { colors: p.ink2 }, fontSize: '12px' },
    markers: { size: 0 },
  });
}

function renderScoreDistChart(calls) {
  const p = palette();
  const buckets = { '<60': 0, '60–74': 0, '75–84': 0, '85–94': 0, '95+': 0 };
  calls.forEach(c => {
    const s = c.overall_score;
    if (s < 60) buckets['<60']++;
    else if (s < 75) buckets['60–74']++;
    else if (s < 85) buckets['75–84']++;
    else if (s < 95) buckets['85–94']++;
    else buckets['95+']++;
  });

  const D = apexDefaults();
  mountOrUpdate('chartScoreDist', {
    ...D,
    chart: { ...D.chart, type: 'bar', height: '100%', animations: { enabled: true, speed: 500 } },
    series: [{ name: 'Calls', data: Object.values(buckets) }],
    xaxis: { categories: Object.keys(buckets), labels: { style: { colors: p.muted, fontSize: '11px' } }, axisBorder: { show: false }, axisTicks: { show: false } },
    yaxis: { labels: { style: { colors: p.muted, fontSize: '11px' } } },
    colors: [p.accent],
    plotOptions: { bar: { borderRadius: 3, columnWidth: '52%' } },
    legend: { show: false },
  });
}

function renderNonPaymentChart(calls) {
  const p = palette();
  const counts = {};
  calls.forEach(c => { if (c.non_payment_reason) { const l = formatReason(c.non_payment_reason); counts[l] = (counts[l] || 0) + 1; } });
  const sorted = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 7);
  const D = apexDefaults();
  mountOrUpdate('chartNonPayment', {
    ...D,
    chart: { ...D.chart, type: 'bar', height: '100%', animations: { enabled: true, speed: 500 } },
    series: [{ name: 'Calls', data: sorted.map(e => e[1]) }],
    xaxis: { categories: sorted.map(e => e[0]), labels: { style: { colors: p.muted, fontSize: '10px' } }, axisBorder: { show: false }, axisTicks: { show: false } },
    yaxis: { labels: { style: { colors: p.muted, fontSize: '11px' } } },
    colors: [p.warn],
    plotOptions: { bar: { horizontal: true, borderRadius: 2, barHeight: '52%' } },
    legend: { show: false },
  });
}

function renderPtpDonut(calls) {
  const p = palette();
  const buckets = { 'High 8–10': 0, 'Mid 4–7': 0, 'Low 1–3': 0 };
  calls.forEach(c => {
    if (c.propensity_to_pay == null) return;
    const v = c.propensity_to_pay;
    if (v >= 8) buckets['High 8–10']++;
    else if (v >= 4) buckets['Mid 4–7']++;
    else buckets['Low 1–3']++;
  });
  const D = apexDefaults();
  mountOrUpdate('chartPtp', {
    ...D,
    chart: { ...D.chart, type: 'donut', height: '100%', animations: { enabled: true, speed: 500 } },
    series: Object.values(buckets),
    labels: Object.keys(buckets),
    colors: [p.ok, p.accent, p.bad],
    plotOptions: { pie: { donut: { size: '60%', labels: { show: true, total: { show: true, label: 'Total', color: p.muted } } } } },
    legend: { position: 'bottom', labels: { colors: p.ink2 }, fontSize: '12px' },
    dataLabels: { enabled: true, style: { fontSize: '11px', colors: ['#fff'] } },
    stroke: { show: false },
  });
}

function renderComplaintChart(calls) {
  const p = palette();
  const counts = {};
  calls.forEach(c => { if (c.complaint_category) { const l = formatReason(c.complaint_category); counts[l] = (counts[l] || 0) + 1; } });
  const sorted = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 6);
  if (sorted.length === 0) sorted.push(['No data', 1]);
  const D = apexDefaults();
  mountOrUpdate('chartComplaint', {
    ...D,
    chart: { ...D.chart, type: 'bar', height: '100%', animations: { enabled: true, speed: 500 } },
    series: [{ name: 'Calls', data: sorted.map(e => e[1]) }],
    xaxis: { categories: sorted.map(e => e[0]), labels: { style: { colors: p.muted, fontSize: '10px' }, rotate: -25 }, axisBorder: { show: false }, axisTicks: { show: false } },
    yaxis: { labels: { style: { colors: p.muted, fontSize: '11px' } } },
    colors: [p.accent],
    plotOptions: { bar: { borderRadius: 3, columnWidth: '52%' } },
    legend: { show: false },
  });
}

function mountOrUpdate(id, opts) {
  const el = document.getElementById(id);
  if (!el) return;
  if (charts[id]) {
    charts[id].updateOptions(opts, true, true);
  } else {
    charts[id] = new ApexCharts(el, opts);
    charts[id].render();
  }
}

function renderChartsPlaceholder() {
  ['chartTrend','chartScoreDist','chartNonPayment','chartPtp','chartComplaint'].forEach(id => {
    const el = document.getElementById(id);
    if (el && !charts[id]) {
      el.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:100%;color:var(--color-muted);font-size:12px">No data yet</div>';
    }
  });
}

// ── Agent leaderboard ──────────────────────────────────────────────────────────
function renderLeaderboard(calls) {
  const complete = calls.filter(c => c.status === 'complete');
  const byAgent = {};

  complete.forEach(c => {
    const name = c.agent_name || 'Unknown';
    if (!byAgent[name]) byAgent[name] = { name, calls: 0, scores: [], csats: [], ptps: [], compliant: 0 };
    byAgent[name].calls++;
    if (c.overall_score != null) byAgent[name].scores.push(c.overall_score);
    if (c.csat_prediction != null) byAgent[name].csats.push(c.csat_prediction);
    if (c.propensity_to_pay != null) byAgent[name].ptps.push(c.propensity_to_pay);
    if (c.overall_score >= 80) byAgent[name].compliant++;
  });

  const agents = Object.values(byAgent)
    .map(a => ({
      ...a,
      avgScore: avg(a.scores),
      avgCsat:  avg(a.csats),
      avgPtp:   avg(a.ptps),
      compliancePct: a.calls > 0 ? Math.round((a.compliant / a.calls) * 100) : 0,
    }))
    .sort((a, b) => b.avgScore - a.avgScore);

  const tbody = document.getElementById('leaderboardBody');
  if (!tbody) return;

  if (agents.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7"><div class="empty-state"><p>No completed calls yet</p></div></td></tr>';
    return;
  }

  tbody.innerHTML = agents.map((a, i) => {
    const scoreClass = a.avgScore >= 80 ? '--status-complete' : a.avgScore >= 60 ? '' : '--status-failed';
    const scoreColor = a.avgScore >= 80 ? 'var(--color-ok)' : a.avgScore >= 60 ? 'var(--color-warn)' : 'var(--color-bad)';
    const rank = i + 1;
    return `
      <tr>
        <td style="font-family:var(--font-mono);font-size:12px;color:var(--color-muted);font-variant-numeric:tabular-nums">${rank}</td>
        <td style="font-weight:500;color:var(--color-ink)">${esc(a.name)}</td>
        <td style="font-family:var(--font-mono);font-size:12px">${a.calls}</td>
        <td>
          <div class="lb-bar-wrap">
            <div class="lb-bar"><div class="lb-bar-fill" style="width:${a.avgScore}%;background:${scoreColor}"></div></div>
            <span style="font-family:var(--font-mono);font-size:12px;color:${scoreColor};min-width:34px">${a.avgScore.toFixed(1)}</span>
          </div>
        </td>
        <td style="font-family:var(--font-mono);font-size:12px">${a.avgCsat > 0 ? a.avgCsat.toFixed(1) : '—'}</td>
        <td style="font-family:var(--font-mono);font-size:12px;color:var(--color-warm)">${a.avgPtp > 0 ? a.avgPtp.toFixed(1) : '—'}</td>
        <td><span class="chip ${scoreClass}">${a.compliancePct}%</span></td>
      </tr>
    `;
  }).join('');
}

// ── Calls table ───────────────────────────────────────────────────────────────
function applyFilters() {
  const search    = document.getElementById('filterSearch').value.toLowerCase();
  const status    = document.getElementById('filterStatus').value;
  const minScore  = document.getElementById('filterMinScore').value;

  filteredCalls = allCalls.filter(c => {
    if (status && c.status !== status) return false;
    if (minScore !== '') {
      const ms = Number(minScore);
      if (ms === 0) {
        if (c.overall_score == null || c.overall_score >= 60) return false;
      } else {
        if (c.overall_score == null || c.overall_score < ms) return false;
      }
    }
    if (search) {
      const hay = `${c.agent_name || ''} ${c.customer_name || ''} ${c.filename || ''}`.toLowerCase();
      if (!hay.includes(search)) return false;
    }
    return true;
  });

  currentPage = 1;
  renderCallsTable();
}

function clearFilters() {
  document.getElementById('filterSearch').value = '';
  document.getElementById('filterStatus').value = '';
  document.getElementById('filterMinScore').value = '';
  filteredCalls = [...allCalls];
  currentPage = 1;
  renderCallsTable();
}

function goPage(p) {
  const max = Math.ceil(filteredCalls.length / PAGE_SIZE);
  currentPage = Math.max(1, Math.min(p, max));
  renderCallsTable();
}

function renderCallsTable() {
  const tbody = document.getElementById('callsBody');
  const info  = document.getElementById('paginationInfo');
  const prev  = document.getElementById('prevPage');
  const next  = document.getElementById('nextPage');
  if (!tbody) return;

  const total = filteredCalls.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  currentPage = Math.min(currentPage, pages);

  const slice = filteredCalls.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);

  if (slice.length === 0) {
    tbody.innerHTML = '<tr><td colspan="9" class="empty-state" style="padding: var(--space-8)"><p>No calls match your filters</p></td></tr>';
    if (info)  info.textContent = '0 calls';
    if (prev)  prev.disabled = true;
    if (next)  next.disabled = true;
    return;
  }

  tbody.innerHTML = slice.map(c => {
    const scoreColor = c.overall_score >= 80 ? 'var(--color-ok)' : c.overall_score >= 60 ? 'var(--color-warn)' : 'var(--color-bad)';
    const ptpColor   = c.propensity_to_pay >= 7 ? 'var(--color-ok)' : c.propensity_to_pay >= 4 ? 'var(--color-warn)' : 'var(--color-bad)';
    const statusChip = statusBadge(c.status);
    const scoreBar   = c.overall_score != null
      ? `<div class="inline-score">
           <div class="inline-bar"><div class="inline-bar-fill" style="width:${c.overall_score}%;background:${scoreColor}"></div></div>
           <span style="font-family:var(--font-mono);font-size:11px;color:${scoreColor}">${c.overall_score.toFixed(1)}</span>
         </div>`
      : '<span style="color:var(--color-muted);font-size:11px">—</span>';
    const ptpCell = c.propensity_to_pay != null
      ? `<span style="font-family:var(--font-mono);font-size:12px;color:${ptpColor}">${c.propensity_to_pay.toFixed(1)}</span>`
      : '<span style="color:var(--color-muted)">—</span>';
    const reason = c.non_payment_reason ? formatReason(c.non_payment_reason) : '—';
    const date   = c.created_at ? new Date(c.created_at).toLocaleDateString() : '—';
    const viewLink = c.status === 'complete' && c.id
      ? `<a href="call.html?id=${c.id}" class="btn btn-sm" style="text-decoration:none; white-space:nowrap">View</a>`
      : '';

    return `
      <tr>
        <td>
          <div style="font-weight:500;color:var(--color-ink);max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(c.filename || '')}">${esc(c.filename || `Call #${c.id}`)}</div>
          <div class="customer-tag">${esc(c.customer_name || '')}</div>
        </td>
        <td class="agent-tag">${esc(c.agent_name || '—')}</td>
        <td>${scoreBar}</td>
        <td style="font-family:var(--font-mono);font-size:12px;color:var(--color-ink-2)">${c.csat_prediction != null ? c.csat_prediction.toFixed(1) : '—'}</td>
        <td>${ptpCell}</td>
        <td style="font-size:11px;color:var(--color-muted);max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(reason)}">${esc(reason)}</td>
        <td>${statusChip}</td>
        <td style="font-family:var(--font-mono);font-size:11px;color:var(--color-muted);white-space:nowrap">${date}</td>
        <td>${viewLink}</td>
      </tr>
    `;
  }).join('');

  if (info) info.textContent = `${(currentPage - 1) * PAGE_SIZE + 1}–${Math.min(currentPage * PAGE_SIZE, total)} of ${total}`;
  if (prev) prev.disabled = currentPage <= 1;
  if (next) next.disabled = currentPage >= pages;

  // Show live badge if any call is processing
  const live = document.getElementById('callsLiveBadge');
  if (live) live.style.display = allCalls.some(c => c.status === 'processing') ? 'inline-flex' : 'none';
}

// ── Helpers ───────────────────────────────────────────────────────────────────
function avg(arr) {
  if (!arr || arr.length === 0) return 0;
  return arr.reduce((s, v) => s + v, 0) / arr.length;
}

function esc(s) {
  return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function formatReason(r) {
  return String(r || '').replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

function statusBadge(status) {
  const map = {
    complete:   ['--status-complete', 'Complete'],
    processing: ['--status-processing', 'Processing'],
    pending:    ['--status-pending', 'Pending'],
    failed:     ['--status-failed', 'Failed'],
  };
  const [cls, label] = map[status] || ['', status || '—'];
  return `<span class="chip ${cls}">${esc(label)}</span>`;
}

function updateTimestamp() {
  const el = document.getElementById('lastUpdated');
  if (el) el.textContent = new Date().toLocaleTimeString();
}
