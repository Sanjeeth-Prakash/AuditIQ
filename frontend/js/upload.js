/* Upload — batch + single + transcript */

const API = '';

// ── Tab switching ─────────────────────────────────────────────────────────────
document.querySelectorAll('.tab-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const target = btn.dataset.tab;
    ['tab-batch', 'tab-single', 'tab-transcript'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.style.display = id === target ? '' : 'none';
    });
  });
});

// ── Batch upload ──────────────────────────────────────────────────────────────
let batchFiles = [];
let metaCsvFile = null;

const batchDropZone = document.getElementById('batchDropZone');
const batchFileInput = document.getElementById('batchFileInput');
const batchFileList = document.getElementById('batchFileList');
const metaDropZone = document.getElementById('metaDropZone');
const metaCsvInput = document.getElementById('metaCsvInput');
const metaFileLabel = document.getElementById('metaFileLabel');

function renderBatchFileList() {
  if (!batchFiles.length) {
    batchFileList.innerHTML = '';
    return;
  }
  batchFileList.innerHTML = batchFiles.map((f, i) => `
    <div class="file-item">
      <svg viewBox="0 0 14 14" fill="none"><rect x="2" y="1" width="10" height="12" rx="1.5" stroke="currentColor" stroke-width="1.2"/><path d="M4 5h6M4 7.5h6M4 10h3" stroke="currentColor" stroke-width="1" stroke-linecap="round"/></svg>
      <span class="file-name">${f.name}</span>
      <span class="file-size">${(f.size / 1024 / 1024).toFixed(1)} MB</span>
      <button onclick="removeBatchFile(${i})" style="background:none;border:none;color:var(--color-muted);cursor:pointer;padding:0;line-height:1">×</button>
    </div>
  `).join('');
}

window.removeBatchFile = (i) => { batchFiles.splice(i, 1); renderBatchFileList(); };

batchDropZone.addEventListener('click', () => batchFileInput.click());
batchDropZone.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); batchFileInput.click(); } });
batchFileInput.addEventListener('change', () => {
  batchFiles = batchFiles.concat(Array.from(batchFileInput.files));
  renderBatchFileList();
  batchFileInput.value = '';
});

batchDropZone.addEventListener('dragover', e => { e.preventDefault(); batchDropZone.classList.add('--drag-over'); });
batchDropZone.addEventListener('dragleave', () => batchDropZone.classList.remove('--drag-over'));
batchDropZone.addEventListener('drop', e => {
  e.preventDefault();
  batchDropZone.classList.remove('--drag-over');
  batchFiles = batchFiles.concat(Array.from(e.dataTransfer.files));
  renderBatchFileList();
});

metaDropZone.addEventListener('click', () => metaCsvInput.click());
metaDropZone.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); metaCsvInput.click(); } });
metaCsvInput.addEventListener('change', () => {
  metaCsvFile = metaCsvInput.files[0] || null;
  metaFileLabel.textContent = metaCsvFile ? `${metaCsvFile.name} · ${(metaCsvFile.size / 1024).toFixed(0)} KB` : '';
});

document.getElementById('uploadBatchBtn').addEventListener('click', async () => {
  const errEl = document.getElementById('batchError');
  errEl.style.display = 'none';

  if (!batchFiles.length) {
    errEl.textContent = 'Select at least one audio file.';
    errEl.style.display = '';
    return;
  }

  const formData = new FormData();
  batchFiles.forEach(f => formData.append('files', f));
  if (metaCsvFile) formData.append('metadata_csv', metaCsvFile);
  formData.append('agent_name', document.getElementById('batchAgent').value.trim() || 'Unknown');
  formData.append('batch_name', document.getElementById('batchName').value.trim());

  showProgress(`Processing batch (${batchFiles.length} files)…`);

  try {
    const res = await fetch(`${API}/api/upload/batch`, { method: 'POST', body: formData });
    if (!res.ok) throw new Error((await res.json()).detail || 'Upload failed');
    const data = await res.json();

    // Connect to WS for each call and show batch progress
    addStep(`Batch ${data.batch_id} — ${data.calls.length} calls queued`);

    const jobIds = data.calls.filter(c => c.job_id).map(c => c.job_id);
    if (jobIds.length) {
      trackBatchJobs(jobIds, data.calls);
    }
  } catch (err) {
    hideProgress();
    errEl.textContent = err.message;
    errEl.style.display = '';
  }
});

function trackBatchJobs(jobIds, calls) {
  let done = 0;
  const total = jobIds.length;

  jobIds.forEach((jobId, i) => {
    const call = calls[i];
    const ws = new WebSocket(`ws://${location.host}/ws/${jobId}`);
    ws.onmessage = (e) => {
      const ev = JSON.parse(e.data);
      if (ev.type === 'progress') {
        updateProgress(
          Math.round((done / total) * 100 + ev.progress / total),
          `Call ${i + 1}/${total}: ${ev.detail || ev.step}`
        );
      } else if (ev.type === 'complete') {
        done++;
        addStep(`${call.filename || 'Call ' + (i + 1)} — scored`, 'done');
        updateProgress(Math.round((done / total) * 100), `${done}/${total} complete`);
        if (done === total) {
          addStep(`All ${total} calls complete — redirecting…`, 'done');
          setTimeout(() => { window.location.href = 'index.html'; }, 1500);
        }
      } else if (ev.type === 'error') {
        done++;
        addStep(`${call.filename || 'Call ' + (i + 1)} — ${ev.message}`, 'error');
      }
    };
  });
}

// ── Single audio upload ───────────────────────────────────────────────────────
let singleFile = null;
const singleDropZone = document.getElementById('singleDropZone');
const singleFileInput = document.getElementById('singleFileInput');
const singleFileLabel = document.getElementById('singleFileLabel');

singleDropZone.addEventListener('click', () => singleFileInput.click());
singleDropZone.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); singleFileInput.click(); } });
singleFileInput.addEventListener('change', () => {
  singleFile = singleFileInput.files[0] || null;
  singleFileLabel.textContent = singleFile ? `${singleFile.name} · ${(singleFile.size / 1024 / 1024).toFixed(1)} MB` : '';
});

singleDropZone.addEventListener('dragover', e => { e.preventDefault(); singleDropZone.classList.add('--drag-over'); });
singleDropZone.addEventListener('dragleave', () => singleDropZone.classList.remove('--drag-over'));
singleDropZone.addEventListener('drop', e => {
  e.preventDefault();
  singleDropZone.classList.remove('--drag-over');
  singleFile = e.dataTransfer.files[0] || null;
  singleFileLabel.textContent = singleFile ? `${singleFile.name} · ${(singleFile.size / 1024 / 1024).toFixed(1)} MB` : '';
});

document.getElementById('uploadSingleBtn').addEventListener('click', async () => {
  const errEl = document.getElementById('singleError');
  errEl.style.display = 'none';

  if (!singleFile) {
    errEl.textContent = 'Select an audio file.';
    errEl.style.display = '';
    return;
  }

  const formData = new FormData();
  formData.append('file', singleFile);
  formData.append('agent_name', document.getElementById('singleAgent').value.trim() || 'Unknown');

  showProgress('Processing call…');

  try {
    const res = await fetch(`${API}/api/upload/audio`, { method: 'POST', body: formData });
    if (!res.ok) throw new Error((await res.json()).detail || 'Upload failed');
    const { job_id, call_id } = await res.json();
    trackSingleJob(job_id, call_id);
  } catch (err) {
    hideProgress();
    errEl.textContent = err.message;
    errEl.style.display = '';
  }
});

// ── Transcript upload ─────────────────────────────────────────────────────────
document.getElementById('uploadTranscriptBtn').addEventListener('click', async () => {
  const errEl = document.getElementById('transcriptError');
  errEl.style.display = 'none';
  const text = document.getElementById('transcriptText').value.trim();
  if (text.length < 20) {
    errEl.textContent = 'Transcript is too short.';
    errEl.style.display = '';
    return;
  }

  const formData = new FormData();
  formData.append('transcript', text);
  formData.append('agent_name', document.getElementById('transcriptAgent').value.trim() || 'Unknown');

  showProgress('Analysing transcript…');

  try {
    const res = await fetch(`${API}/api/upload/transcript`, { method: 'POST', body: formData });
    if (!res.ok) throw new Error((await res.json()).detail || 'Upload failed');
    const { job_id, call_id } = await res.json();
    trackSingleJob(job_id, call_id);
  } catch (err) {
    hideProgress();
    errEl.textContent = err.message;
    errEl.style.display = '';
  }
});

// ── WebSocket progress for single calls ───────────────────────────────────────
function trackSingleJob(jobId, callId) {
  const ws = new WebSocket(`ws://${location.host}/ws/${jobId}`);
  ws.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === 'progress') {
      updateProgress(ev.progress, ev.detail || ev.step);
      addStep(ev.step, ev.progress === 100 ? 'done' : 'active');
    } else if (ev.type === 'complete') {
      updateProgress(100, 'Complete');
      addStep('Scoring complete', 'done');
      setTimeout(() => { window.location.href = `call.html?id=${callId}`; }, 800);
    } else if (ev.type === 'error') {
      addStep(ev.message, 'error');
    }
  };
}

// ── Progress UI ───────────────────────────────────────────────────────────────
function showProgress(title) {
  const box = document.getElementById('progressBox');
  box.classList.add('--visible');
  document.getElementById('progressTitle').textContent = title;
  document.getElementById('stepList').innerHTML = '';
  document.getElementById('progressFill').style.width = '0%';
  document.getElementById('progressMsg').textContent = '';
}

function hideProgress() {
  document.getElementById('progressBox').classList.remove('--visible');
}

function updateProgress(pct, msg) {
  document.getElementById('progressFill').style.width = `${pct}%`;
  document.getElementById('progressMsg').textContent = msg;
}

function addStep(label, state) {
  const list = document.getElementById('stepList');
  // Remove previous active
  list.querySelectorAll('.--active').forEach(el => el.classList.replace('--active', '--done'));
  const item = document.createElement('div');
  item.className = `step-item --${state || 'active'}`;
  item.innerHTML = `<span class="step-dot"></span>${label}`;
  list.appendChild(item);
}
