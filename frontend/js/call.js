/* call.js — call detail page, theme-aware, ApexCharts */

const API    = '';
const callId = new URLSearchParams(location.search).get('id');

// ── Theme ─────────────────────────────────────────────────────────────────────

function isDark() {
  return document.documentElement.getAttribute('data-theme') === 'dark';
}

function applyTheme(t) {
  document.documentElement.setAttribute('data-theme', t);
  localStorage.setItem('qa-theme', t);
  syncThemeIcons();
  if (window._talkChart) {
    window._talkChart.destroy();
    window._talkChart = null;
    if (window._talkRatios) renderTalkTimeChart(...window._talkRatios);
  }
}

function syncThemeIcons() {
  const dark = isDark();
  const sun  = document.getElementById('iconSun');
  const moon = document.getElementById('iconMoon');
  if (sun)  sun.style.display  = dark ? 'none' : '';
  if (moon) moon.style.display = dark ? '' : 'none';
}

document.addEventListener('DOMContentLoaded', () => {
  lucide.createIcons();
  syncThemeIcons();
  document.getElementById('themeToggle')?.addEventListener('click', () => {
    applyTheme(isDark() ? 'light' : 'dark');
  });
  if (callId) loadCall();
  else document.querySelector('.main-content').innerHTML = '<div class="empty-state" style="padding:var(--space-10)"><p>No call ID specified.</p></div>';
});

// ── Data ──────────────────────────────────────────────────────────────────────

async function loadCall() {
  const res = await fetch(`${API}/api/calls/${callId}`);
  if (!res.ok) {
    document.getElementById('callTitle').textContent = 'Call not found';
    return;
  }
  const d = await res.json();

  document.title = `${d.filename} — CallQA`;
  document.getElementById('callTitle').textContent = d.filename;

  const dur = d.duration_seconds
    ? `${Math.floor(d.duration_seconds / 60)}m ${Math.round(d.duration_seconds % 60)}s`
    : '';
  document.getElementById('callMeta').textContent =
    [d.agent_name, d.language?.toUpperCase() || 'EN', dur, d.created_at?.slice(0, 10)]
      .filter(Boolean).join('  ·  ');

  // Export links
  document.getElementById('exportCsv').href        = `${API}/api/calls/${callId}/export/csv`;
  document.getElementById('exportTranscript').href = `${API}/api/calls/${callId}/export/transcript`;

  // KPI row
  const scoreRow = document.getElementById('scoreRow');
  scoreRow.style.display = '';

  const score = d.overall_score;
  const scoreEl = document.getElementById('overallScore');
  if (score != null) {
    scoreEl.textContent = score.toFixed(1);
    scoreEl.style.color = scoreColor(score);
  }

  if (d.csat_prediction != null)
    document.getElementById('csatScore').textContent = `${d.csat_prediction.toFixed(2)} / 5`;

  if (d.analysis) {
    const { propensity_to_pay: ptp, non_payment_reason, complaint_category,
            what_agent_missed, suggested_actions, summary, flagged_moments } = d.analysis;

    const ptpEl = document.getElementById('ptpScore');
    if (ptp != null) {
      ptpEl.textContent = `${ptp.toFixed(1)} / 10`;
      ptpEl.style.color = ptp >= 7 ? 'var(--color-ok)' : ptp >= 4 ? 'var(--color-warn)' : 'var(--color-bad)';
    }

    document.getElementById('nonPayReason').textContent =
      (non_payment_reason || 'not applicable').replace(/_/g, ' ');
    document.getElementById('complaintCat').textContent =
      (complaint_category || 'none').replace(/_/g, ' ');

    renderActionList('missedList',     what_agent_missed || [],  'missed');
    renderActionList('suggestionList', suggested_actions || [],  'suggestion');

    document.getElementById('callSummary').textContent = summary || '';

    if (flagged_moments?.length) {
      document.getElementById('flagsCard').style.display = '';
      renderFlaggedMoments(flagged_moments);
    }
  }

  renderTranscript(d.utterances || []);
  renderScorecard(d.qa_scores   || []);

  document.getElementById('overallScoreMini').textContent =
    score != null ? score.toFixed(1) : '—';
  document.getElementById('overallScoreMini').style.color = scoreColor(score);

  if (d.agent_talk_ratio != null) {
    window._talkRatios = [d.agent_talk_ratio, 1 - d.agent_talk_ratio];
    renderTalkTimeChart(...window._talkRatios);
  }
}

// ── Render helpers ────────────────────────────────────────────────────────────

function renderActionList(containerId, items, type) {
  const el = document.getElementById(containerId);
  if (!items.length) {
    el.innerHTML = `<li class="empty-state-inline">${type === 'missed' ? 'Nothing missed — good call' : 'No suggestions'}</li>`;
    return;
  }
  el.innerHTML = items.map(item => `
    <li class="action-item action-item--${type}">
      <i data-lucide="${type === 'missed' ? 'x-circle' : 'lightbulb'}" style="width:13px;height:13px;flex-shrink:0;margin-top:1px;"></i>
      ${escHtml(item)}
    </li>
  `).join('');
  lucide.createIcons({ nodes: [el] });
}

function renderTranscript(utterances) {
  const container = document.getElementById('transcriptContainer');
  if (!utterances.length) {
    container.innerHTML = `<div class="empty-state" style="padding:var(--space-8)"><p>No transcript available</p></div>`;
    return;
  }
  container.innerHTML = utterances.map(u => {
    const isAgent  = u.speaker_role === 'agent' || u.speaker_label === 'AGENT';
    const isFlagged = u.is_flagged;
    return `
      <div class="transcript-line${isFlagged ? ' transcript-line--flagged' : ''}">
        <span class="transcript-ts">${formatTime(u.start_time)}</span>
        <span class="transcript-speaker transcript-speaker--${isAgent ? 'agent' : 'customer'}">${isAgent ? 'Agent' : 'Customer'}</span>
        <span class="transcript-text">${escHtml(u.text)}</span>
        ${isFlagged ? `<span class="transcript-flag">${escHtml(u.flag_reason || 'flagged')}</span>` : ''}
      </div>`;
  }).join('');
}

function renderScorecard(scores) {
  const container = document.getElementById('scorecardContainer');
  if (!scores.length) {
    container.innerHTML = `<div class="empty-state" style="padding:var(--space-6)"><p>No QA scores</p></div>`;
    return;
  }
  const sorted = [...scores].sort((a, b) => a.criterion_id.localeCompare(b.criterion_id));
  container.innerHTML = sorted.map(s => {
    const sc  = s.score || 0;
    const col = sc >= 80 ? 'var(--color-ok)' : sc < 60 ? 'var(--color-bad)' : 'var(--color-warn)';
    return `
      <div class="score-criterion">
        <div class="score-criterion-header">
          <span class="score-criterion-name">${escHtml(s.criterion_name)}</span>
          <span class="score-criterion-num" style="color:${col}">${sc.toFixed(0)}</span>
        </div>
        <div class="score-bar">
          <div class="score-bar-track">
            <div class="score-bar-fill" style="width:${sc}%; background:${col};"></div>
          </div>
          <span style="font-size:11px;color:var(--color-muted);min-width:34px;text-align:right">${s.weight}%</span>
        </div>
        ${s.reasoning ? `<div class="score-criterion-reason">${escHtml(s.reasoning)}</div>` : ''}
        ${s.evidence  ? `<div class="score-criterion-evidence">"${escHtml(s.evidence)}"</div>` : ''}
      </div>`;
  }).join('');
}

function renderFlaggedMoments(moments) {
  document.getElementById('flagsContainer').innerHTML = moments.map(m => `
    <div class="flag-item">
      <span class="flag-ts">${formatTime(m.time_seconds)}</span>
      <span class="flag-type flag-type--${m.type}">${escHtml(m.type.replace(/_/g, ' '))}</span>
      <span class="flag-desc">${escHtml(m.description)}</span>
    </div>`).join('');
}

function renderTalkTimeChart(agentRatio, customerRatio) {
  const dark = isDark();
  const p = {
    accent: dark ? '#7c8bff' : '#4f5ef7',
    cool:   dark ? '#93c5fd' : '#3b82f6',
    bg:     dark ? '#111115' : '#ffffff',
    text:   dark ? '#a1a1aa' : '#71717a',
  };
  const opts = {
    chart:  { type: 'donut', height: 180, background: p.bg, toolbar: { show: false } },
    series: [Math.round(agentRatio * 100), Math.round(customerRatio * 100)],
    labels: ['Agent', 'Customer'],
    colors: [p.accent, p.cool],
    theme:  { mode: dark ? 'dark' : 'light' },
    dataLabels: { enabled: false },
    plotOptions: { pie: { donut: { size: '65%' } } },
    legend: { position: 'bottom', fontSize: '12px' },
    tooltip: { y: { formatter: v => `${v}%` } },
  };
  if (window._talkChart) window._talkChart.destroy();
  window._talkChart = new ApexCharts(document.getElementById('chartTalkTime'), opts);
  window._talkChart.render();
}

// ── Utils ─────────────────────────────────────────────────────────────────────

function formatTime(secs) {
  if (!secs && secs !== 0) return '';
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

function escHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function scoreColor(score) {
  if (score == null) return 'var(--color-muted)';
  if (score >= 80) return 'var(--color-ok)';
  if (score <  60) return 'var(--color-bad)';
  return 'var(--color-warn)';
}
