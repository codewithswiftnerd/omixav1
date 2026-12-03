// Omixa workspace: Upload → Inspect → Review → Clean → Download.
// Everything on screen comes from the API: /api/upload (real byte progress), /api/report, /api/preview (the
// highlighted rows), /api/validate/<job>/rows (values to decide), /api/process (with the change log used for the
// before/after view) and /api/download. Nothing here invents a number.
const $ = (id) => document.getElementById(id);
const drop = $('drop'), fileInput = $('fileInput');
const runBtn = $('runBtn'), downloadBtn = $('downloadBtn'), resetBtn = $('resetBtn');
const results = $('results'), reportCard = $('reportCard'), workCard = $('workCard'), uploadCard = $('uploadCard');
const hasHeaderCheck = $('hasHeaderCheck');
const recommendationsCard = $('recommendationsCard'), recSafeList = $('recSafeList'), recSafeEmpty = $('recSafeEmpty');
const recAmbiguousList = $('recAmbiguousList');

let selectedFile = null, lastJobId = null, preCleanScore = null, lastReport = null, lastSummary = null, lastRunBody = null;
let preview = null;                // /api/preview payload for the uploaded file
let lastRecs = null;
const grid = { search: '', col: '', only: false, kind: '', value: null, limit: 300 };
const cmp = { view: 'after', rule: '', only: true, limit: 300 };
window.OmixaTool = { rerun: (extra) => rerunWith(extra), applyRecipe: (settings) => applyRecipe(settings), jobId: () => lastJobId, report: () => lastReport, runBody: () => lastRunBody };

function base(){ const c = (window.OMIXA_API_BASE || '').trim().replace(/\/$/, ''); return c || window.location.origin; }
function apiHeaders(extra){ return extra || {}; }
function hasHeader(){ return hasHeaderCheck ? hasHeaderCheck.checked : true; }
function escHtml(v){ return String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
const plural = (n, one, many) => `${Number(n).toLocaleString()} ${n === 1 ? one : (many || one + 's')}`;
const sleep = ms => new Promise(res => setTimeout(res, ms));

const RULE_TITLES = {
  column_names: 'Column names', formatting: 'Stray spaces removed', missing_token_normalization: 'Blank markers recognised',
  numeric_text_cleaning: 'Numbers cleaned', gender_standardization: 'Gender made consistent', country_standardization: 'Countries made consistent',
  boolean_standardization: 'Yes/no made consistent', currency_label_standardization: 'Currency labels', case_standardization: 'Capital letters fixed',
  categorical_standardization: 'Categories merged', email_cleaning: 'Emails cleaned', phone_cleaning: 'Phone numbers cleaned',
  date_standardization: 'Dates made consistent', missing_values: 'Gaps filled', duplicates: 'Repeated rows removed',
  nigeria_pack: 'Nigeria-first cleaning', near_duplicate_merge: 'Look-alike records merged', resolutions: 'Your choices', value_actions: 'Your choices',
  standardize_values: 'Values standardized',
};
const KIND = {
  missing:      { one: 'empty cell', many: 'empty cells', key: 'Empty', why: 'Nothing was entered, or a marker like “N/A”.' },
  invalid:      { one: 'wrong value', many: 'wrong values', key: 'Wrong', why: 'Doesn’t fit the column, e.g. a malformed email.' },
  suspicious:   { one: 'value that looks odd', many: 'values that look odd', key: 'Looks odd', why: 'Possible, but worth a second look.' },
  unclear:      { one: 'unclear value', many: 'unclear values', key: 'Unclear', why: 'Omixa can’t tell what was meant.' },
  inconsistent: { one: 'value written differently', many: 'values written differently', key: 'Written differently', why: 'Same answer, different spelling or capitals.' },
  duplicate:    { one: 'repeated row', many: 'repeated rows', key: 'Repeated row', why: 'An exact copy of an earlier row.' },
};
const KIND_ORDER = ['invalid', 'missing', 'duplicate', 'inconsistent', 'suspicious', 'unclear'];

// ------------------------------------------------------------------ phases, steps, progress, errors
function setPhase(p){ if(workCard) workCard.dataset.phase = p; }
function showWorkspace(on){
  document.body.classList.toggle('has-file', on);
  workCard.classList.toggle('hidden', !on);
  if(uploadCard) uploadCard.closest('.home-hero').classList.toggle('hidden', on);
  if(on) window.scrollTo({ top: 0, behavior: 'smooth' });
}
const STEP_ORDER = ['upload', 'inspect', 'review', 'clean', 'download'];
let reached = 0;
function setStep(name, opts){
  opts = opts || {};
  const idx = STEP_ORDER.indexOf(name);
  if(opts.reach !== false) reached = Math.max(reached, idx);
  document.querySelectorAll('#steps .step').forEach(el => {
    const i = STEP_ORDER.indexOf(el.dataset.step);
    el.classList.toggle('done', i < idx);
    el.classList.toggle('reached', i > idx && i <= reached);
    el.classList.toggle('active', i === idx);
    el.classList.toggle('err', i === idx && !!opts.err);
    el.disabled = !(i <= reached && ['inspect','review','download'].includes(el.dataset.step));
    if(i === idx) el.setAttribute('aria-current', 'step'); else el.removeAttribute('aria-current');
  });
}
document.querySelectorAll('#steps .step').forEach(el => el.addEventListener('click', () => {
  const s = el.dataset.step;
  if(s === 'inspect' && !reportCard.classList.contains('hidden')) selectTab('data');
  if(s === 'review' && !reportCard.classList.contains('hidden')) selectTab('issues');
  if(s === 'download' && !results.classList.contains('hidden')) downloadBtn.scrollIntoView({ behavior: 'smooth', block: 'center' });
}));

const progressBox = $('progressBox'), stageEl = $('stage'), stageSub = $('stageSub'), bar = $('progressBar');
function showProgress(label, sub, pct){
  progressBox.classList.remove('hidden');
  $('errorBox').classList.add('hidden');
  stageEl.textContent = label;
  stageSub.textContent = sub || '';
  if(pct == null){ bar.classList.add('indeterminate'); bar.removeAttribute('aria-valuenow'); bar.firstElementChild.style.width = ''; }
  else { bar.classList.remove('indeterminate'); bar.setAttribute('aria-valuenow', String(Math.round(pct))); bar.firstElementChild.style.width = pct + '%'; }
}
function hideProgress(){ progressBox.classList.add('hidden'); }
let retryFn = null;
function showError(title, text, retry){
  hideProgress();
  $('errorTitle').textContent = title;
  $('errorText').innerHTML = text;
  retryFn = retry || null;
  $('errorRetry').classList.toggle('hidden', !retry);
  $('errorBox').classList.remove('hidden');
}
$('errorRetry').addEventListener('click', () => { $('errorBox').classList.add('hidden'); if(retryFn) retryFn(); });
function setStage(text, cls){ if(cls === 'error') showError('That didn’t work', escHtml(text)); else if(text) showProgress(text); else hideProgress(); }

// ------------------------------------------------------------------ choose a file
drop.addEventListener('click', () => fileInput.click());
drop.addEventListener('keydown', e => { if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); fileInput.click(); } });
['dragover','dragenter'].forEach(evt => drop.addEventListener(evt, e => { e.preventDefault(); drop.classList.add('drag'); }));
['dragleave','drop'].forEach(evt => drop.addEventListener(evt, e => { e.preventDefault(); drop.classList.remove('drag'); }));
drop.addEventListener('drop', e => { if(e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]); });
fileInput.addEventListener('change', e => { if(e.target.files[0]) setFile(e.target.files[0]); });
if(hasHeaderCheck) hasHeaderCheck.addEventListener('change', () => { if(selectedFile) setFile(selectedFile); });
document.querySelectorAll('.sample').forEach(btn => btn.addEventListener('click', () => {
  const sample = (window.OMIXA_SAMPLES || {})[btn.dataset.sample];
  if(sample) setFile(new File([sample.csv], sample.filename, { type: 'text/csv' }));
}));

const fmtSize = n => n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';

// Upload with real progress (XHR is the only browser API that reports bytes sent).
function uploadWithProgress(file){
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', base() + '/api/upload/');
    xhr.withCredentials = true;
    xhr.responseType = 'json';
    xhr.upload.onprogress = e => {
      if(!e.lengthComputable) return;
      showProgress('Uploading ' + file.name, fmtSize(e.loaded) + ' of ' + fmtSize(e.total), (e.loaded / e.total) * 100);
    };
    xhr.onload = () => resolve({ status: xhr.status, ok: xhr.status >= 200 && xhr.status < 300, json: xhr.response || {} });
    xhr.onerror = () => reject(new Error('The upload could not reach Omixa. Check your connection and try again.'));
    const form = new FormData(); form.append('file', file);
    xhr.send(form);
  });
}

async function pollJob(jobId, isDone, label){
  const started = Date.now(); let delay = 1000;
  for(;;){
    const r = await fetch(base() + '/api/jobs/' + jobId, { credentials:'include', headers: apiHeaders() });
    if(r.status === 429){ await sleep((parseInt(r.headers.get('Retry-After') || '3', 10) || 3) * 1000); continue; }
    const j = await r.json();
    if(!r.ok) throw new Error(j.error || 'status check failed');
    if(j.status === 'failed') throw new Error(j.error || 'processing failed');
    if(isDone(j)) return j;
    if(j.status === 'queued') showProgress(label, j.queue_position ? 'Waiting for a free worker: you are number ' + j.queue_position + ' in the queue.' : 'Waiting for a free worker.', null);
    else showProgress(label, 'Working on it now.', null);
    if(Date.now() - started > 15 * 60 * 1000) throw new Error('This is taking longer than expected. Please try again.');
    await sleep(delay); delay = Math.min(Math.round(delay * 1.4), 5000);
  }
}

function upgradeAwareError(status, json, fallback){
  const msg = json.error || fallback;
  if(status === 402 && json.upgrade_required) return new Error(msg + ' <a href="/pricing">See Omixa Pro</a>');
  return new Error(msg);
}

async function setFile(f){
  selectedFile = f; lastJobId = null; preCleanScore = null; preview = null; lastSummary = null; reached = 0;
  resetReview(); resetMapping();
  Object.assign(grid, { search: '', col: '', only: false, kind: '', value: null, limit: 300 });
  $('gridSearch').value = ''; $('gridOnlyIssues').checked = false;
  $('fileName').textContent = f.name;
  $('fileMeta').textContent = fmtSize(f.size);
  showWorkspace(true);
  setPhase('working');
  runBtn.disabled = true;
  reportCard.classList.add('hidden'); results.classList.add('hidden');
  downloadBtn.classList.add('hidden'); resetBtn.classList.add('hidden');
  setStep('upload');
  try{
    showProgress('Uploading ' + f.name, fmtSize(0) + ' of ' + fmtSize(f.size), 0);
    const up = await uploadWithProgress(f);
    if(!up.ok) throw upgradeAwareError(up.status, up.json, 'The upload failed.');
    lastJobId = up.json.job_id;

    setStep('inspect');
    showProgress('Checking your data', 'Reading every row and column. Nothing is changed yet.', null);
    const previewP = loadPreview();
    const repRes = await fetch(base() + '/api/report/' + lastJobId + '?has_header=' + hasHeader(), { credentials:'include', headers: apiHeaders() });
    let repJson = await repRes.json();
    if(!repRes.ok) throw upgradeAwareError(repRes.status, repJson, 'The file could not be checked.');
    if(repRes.status === 202){
      const want = hasHeader();
      const done = await pollJob(lastJobId, j => j.status === 'uploaded' && j.analysis && j.analysis.has_header === want, 'Checking your data');
      repJson = { report: done.analysis.report, recommendations: done.analysis.recommendations, validation: done.analysis.validation };
    }
    await previewP;
    hideProgress();
    renderReport(repJson.report);
    renderRecommendations(repJson.recommendations);
    renderIssues(repJson.report);
    renderGrid();
    prepareReview(repJson.validation);
    prepareMapping();
    setPhase('review');
    setStep('inspect');
    selectTab('data', true);
    runBtn.disabled = false;
    updateRunSummary();
  }catch(err){
    showError(lastJobId ? 'We couldn’t check this file' : 'The upload didn’t finish', err.message, () => setFile(f));
    setStep(lastJobId ? 'inspect' : 'upload', { err: true });
    setPhase('error');
  }
}

async function loadPreview(){
  try{
    const r = await fetch(base() + '/api/preview/' + lastJobId + '?limit=500&has_header=' + hasHeader(), { credentials:'include' });
    const j = await r.json();
    preview = r.ok ? j : { error: j.error || 'Preview not available.' };
  }catch(e){ preview = { error: 'Preview not available.' }; }
}

// ------------------------------------------------------------------ Inspect: score, problem chips, data grid
function statusOf(n){
  if(n == null) return { key: 'unknown', label: 'Checking…', text: '' };
  if(n >= 85) return { key: 'good', label: 'Good to use', text: 'Your data is in good shape for analysis.' };
  if(n >= 70) return { key: 'almost', label: 'Almost there', text: 'A few things to tidy before you rely on it.' };
  if(n >= 50) return { key: 'work', label: 'Needs some work', text: 'Some problems will affect your results until they are fixed.' };
  return { key: 'poor', label: 'Needs a lot of work', text: 'Many cells are empty or wrong, so results would not be reliable yet.' };
}
function howScoredHtml(report){
  const m = report && report.score_model;
  if(!m) return '';
  const cols = (m.columns || []).slice().sort((a,b) => a.score - b.score);
  const rows = cols.map(c => `<tr><td>${escHtml(c.column)}${c.key ? ' <span class="tag">important</span>' : ''}</td><td>${escHtml(c.valid_pct)}%</td><td>${escHtml(c.main_problem)}</td></tr>`).join('');
  let math = `Your cells score ${escHtml(Math.round(m.cell_score))} on average`;
  if(m.key_column) math += `, minus ${escHtml(Math.round(m.key_column.points))} because ${escHtml(m.key_column.bad_pct)}% of “${escHtml(m.key_column.column)}” (an important column) is empty or wrong`;
  if(m.duplicates && m.duplicates.rows) math += `, minus ${escHtml(Math.round(m.duplicates.points))} for ${plural(m.duplicates.rows, 'repeated row')}`;
  math += ` = <strong>${escHtml(report.score)}</strong>.`;
  return `<details class="how"><summary>How is the score worked out?</summary><p>${escHtml(m.formula)}</p><p>${math}</p>
    ${rows ? `<div class="tbl-scroll"><table class="tbl"><thead><tr><th>Column</th><th>Correct</th><th>Main problem</th></tr></thead><tbody>${rows}</tbody></table></div>` : ''}</details>`;
}

function renderReport(report){
  preCleanScore = report.score; lastReport = report;
  reportCard.classList.remove('hidden');
  const st = report.status || statusOf(report.score);
  $('scoreNum').textContent = report.score;
  $('scoreBadge').className = 'ws-score s-' + (report.score >= 85 ? 'good' : report.score >= 60 ? 'warn' : 'bad');
  $('reportTitle').textContent = st.label;
  $('reportSub').textContent = `${plural(Number(report.row_count), 'row')} · ${plural(Number(report.column_count), 'column')} · score out of 100`;
  $('fileMeta').textContent = fmtSize(selectedFile.size) + ' · ' + plural(Number(report.row_count), 'row') + ' · ' + plural(Number(report.column_count), 'column');
  $('reportLead').textContent = st.text;
  $('scoreHow').innerHTML = howScoredHtml(report);
  renderChips();
}

function renderChips(){
  const box = $('issueChips');
  if(!preview || preview.error){ box.innerHTML = ''; return; }
  const t = preview.totals || {};
  const chips = KIND_ORDER.filter(k => t[k]).map(k => `<button type="button" class="chip k-${k}" data-kind="${k}" aria-pressed="${grid.kind === k}">
      <i aria-hidden="true"></i><b>${Number(t[k]).toLocaleString()}</b> ${escHtml(t[k] === 1 ? KIND[k].one : KIND[k].many)}</button>`).join('');
  box.innerHTML = chips || '<p class="ok-line">No empty, repeated or wrong cells found.</p>';
}
$('issueChips').addEventListener('click', e => {
  const c = e.target.closest('.chip'); if(!c) return;
  const k = c.dataset.kind;
  grid.kind = grid.kind === k ? '' : k; grid.value = null; grid.limit = 300;
  if(grid.kind){ grid.only = true; $('gridOnlyIssues').checked = true; }
  renderChips(); selectTab('data', true); renderGrid();
  $('gridWrap').scrollIntoView({ behavior: 'smooth', block: 'start' });
});

function rowKinds(r){
  const ks = new Set(Object.values(r.f || {}).map(x => x[0]));
  if(r.dup) ks.add('duplicate');
  return ks;
}
function rowMatches(r){
  const cols = preview.columns;
  const ci = grid.col !== '' ? Number(grid.col) : -1;
  if(grid.only && !rowKinds(r).size) return false;
  if(grid.kind){
    if(grid.kind === 'duplicate'){ if(!r.dup) return false; }
    else {
      const hits = Object.entries(r.f || {}).filter(([c, x]) => x[0] === grid.kind && (ci < 0 || Number(c) === ci));
      if(!hits.length) return false;
    }
  }else if(ci >= 0 && grid.only && !r.f[String(ci)] && !r.dup) return false;
  if(grid.value != null && ci >= 0 && String(r.v[ci]) !== String(grid.value)) return false;
  if(grid.search){
    const q = grid.search.toLowerCase();
    if(!r.v.some(v => v != null && String(v).toLowerCase().includes(q))) return false;
  }
  return cols && true;
}

function renderGrid(){
  const table = $('grid'), foot = $('gridFoot'), legend = $('gridLegend');
  if(!preview || preview.error){
    table.innerHTML = '';
    legend.innerHTML = '';
    foot.textContent = (preview && preview.error) || 'Preview not available for this file.';
    return;
  }
  const cols = preview.columns;
  const sel = $('gridColumn');
  if(sel.options.length !== cols.length + 1){
    sel.innerHTML = '<option value="">All columns</option>' + cols.map((c, i) => {
      const n = Object.values(c.counts || {}).reduce((a, b) => a + b, 0);
      return `<option value="${i}">${escHtml(c.name)}${n ? ' (' + n + ' to check)' : ''}</option>`;
    }).join('');
  }
  sel.value = grid.col;
  const present = KIND_ORDER.filter(k => (preview.totals || {})[k]);
  legend.innerHTML = present.map(k => `<span class="lg k-${k}"><i aria-hidden="true"></i>${KIND[k].key}<em>${KIND[k].why}</em></span>`).join('');

  const rows = preview.rows.filter(rowMatches);
  const shown = rows.slice(0, grid.limit);
  const ci = grid.col !== '' ? Number(grid.col) : -1;
  const head = `<thead><tr><th class="rn" scope="col">Row</th>${cols.map((c, i) => `<th scope="col"${i === ci ? ' class="focus"' : ''}>${escHtml(c.name)}</th>`).join('')}</tr></thead>`;
  const body = shown.map(r => {
    const tds = r.v.map((v, i) => {
      const fl = r.f[String(i)];
      const cls = [fl ? 'k-' + fl[0] : '', i === ci ? 'focus' : '', grid.kind && fl && fl[0] !== grid.kind ? 'dim' : ''].filter(Boolean).join(' ');
      return `<td${cls ? ` class="${cls}"` : ''}${fl ? ` title="${escHtml(fl[1])}"` : ''}>${v == null ? '<span class="empty">empty</span>' : escHtml(v)}</td>`;
    }).join('');
    return `<tr class="${r.dup ? 'k-duplicate-row' : ''}" data-n="${r.n}"><th scope="row" class="rn"><button type="button" class="rn-btn" data-n="${r.n}" aria-label="Open row ${r.n}">${r.n}</button>${r.dup ? `<span class="dup-tag" title="Repeat of row ${r.dup}">copy of ${r.dup}</span>` : ''}</th>${tds}</tr>`;
  }).join('');
  table.innerHTML = head + `<tbody>${body || `<tr><td class="none" colspan="${cols.length + 1}">No rows match. <button type="button" class="link-btn" id="clearFilters">Clear filters</button></td></tr>`}</tbody>`;

  const total = preview.row_count;
  const filtering = grid.only || grid.kind || grid.search || grid.col !== '' || grid.value != null;
  const inPreview = preview.rows.length;
  let text = filtering ? `${plural(rows.length, 'row')} match` : `Showing ${plural(Math.min(shown.length, inPreview), 'row')} of ${total.toLocaleString()}`;
  if(inPreview < total) text += ` · the preview holds the first ${preview.shown.first.toLocaleString()} rows and every row with a problem${preview.shown.flagged < preview.shown.flagged_total - Math.min(preview.shown.first, preview.shown.flagged_total) ? ' (up to 1,500)' : ''}`;
  foot.innerHTML = escHtml(text) + (rows.length > shown.length ? ` <button type="button" class="link-btn" id="gridMore">Show ${Math.min(300, rows.length - shown.length)} more</button>` : '');

  const filt = $('gridFilter');
  const parts = [];
  if(grid.kind) parts.push(KIND[grid.kind].many);
  if(ci >= 0) parts.push('in “' + cols[ci].name + '”');
  if(grid.value != null) parts.push('equal to “' + grid.value + '”');
  filt.classList.toggle('hidden', !parts.length);
  filt.innerHTML = parts.length ? `Showing ${escHtml(parts.join(' '))} <button type="button" class="link-btn" id="clearFilters2">Show everything</button>` : '';
}
function clearFilters(){
  Object.assign(grid, { search: '', col: '', only: false, kind: '', value: null, limit: 300 });
  $('gridSearch').value = ''; $('gridOnlyIssues').checked = false;
  renderChips(); renderGrid();
}
$('panelData').addEventListener('click', e => {
  if(e.target.id === 'clearFilters' || e.target.id === 'clearFilters2') return clearFilters();
  if(e.target.id === 'gridMore'){ grid.limit += 300; return renderGrid(); }
  const b = e.target.closest('.rn-btn') || (e.target.closest('tbody tr[data-n]') && e.target.closest('tbody tr[data-n]'));
  if(b) openRow(Number(b.dataset.n), 'inspect');
});
let searchTimer = 0;
$('gridSearch').addEventListener('input', e => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { grid.search = e.target.value.trim(); grid.limit = 300; renderGrid(); }, 150); });
$('gridColumn').addEventListener('change', e => { grid.col = e.target.value; grid.value = null; grid.limit = 300; renderGrid(); });
$('gridOnlyIssues').addEventListener('change', e => { grid.only = e.target.checked; if(!grid.only){ grid.kind = ''; renderChips(); } grid.limit = 300; renderGrid(); });

function showInData(opts){
  grid.col = opts.col != null ? String(opts.col) : '';
  grid.kind = opts.kind || ''; grid.value = opts.value != null ? opts.value : null;
  grid.only = !!(opts.kind || opts.col != null); grid.search = ''; grid.limit = 300;
  $('gridSearch').value = ''; $('gridOnlyIssues').checked = grid.only;
  renderChips(); selectTab('data', true); renderGrid();
  $('gridWrap').scrollTo({ left: 0 });
  $('gridWrap').scrollIntoView({ behavior: 'smooth', block: 'start' });
}
const colIndex = name => preview && preview.columns ? preview.columns.findIndex(c => c.name === name) : -1;

// one row, every field, with the reason for each highlight (also used after cleaning to show before → after)
const rowDialog = $('rowDialog');
function openRow(n, mode){
  if(!preview || !preview.rows) return;
  const r = preview.rows.find(x => x.n === n);
  const cols = preview.columns;
  let html = '';
  if(mode === 'compare'){
    const ch = changesByRow().get(n) || {}, rm = removedRows().get(n);
    if(rm) html += `<p class="sheet-note removed">This row was removed: ${escHtml(rm.reason || '')}${rm.duplicate_of_source_row ? ' It repeated row ' + rm.duplicate_of_source_row + '.' : ''}</p>`;
    html += '<dl class="fields">' + cols.map((c, i) => {
      const x = ch[c.name];
      const before = r ? r.v[i] : (x ? x.original : null);
      if(x) return `<div class="chg"><dt>${escHtml(c.name)}</dt><dd><s>${x.original == null || x.original === '' ? 'empty' : escHtml(x.original)}</s> <span aria-hidden="true">→</span><span class="sr-only">changed to</span> <b>${x.new == null || x.new === '' ? 'empty' : escHtml(x.new)}</b><small>${escHtml(RULE_TITLES[x.rule] || x.reason || '')}</small></dd></div>`;
      return `<div><dt>${escHtml(c.name)}</dt><dd>${before == null ? '<span class="empty">empty</span>' : (r ? escHtml(before) : '<span class="empty">not in preview</span>')}</dd></div>`;
    }).join('') + '</dl>';
  }else{
    if(!r) return;
    if(r.dup) html += `<p class="sheet-note k-duplicate">This row is an exact copy of row ${r.dup}. “Remove duplicates” keeps row ${r.dup} and drops this one.</p>`;
    html += '<dl class="fields">' + cols.map((c, i) => {
      const fl = r.f[String(i)];
      return `<div${fl ? ` class="k-${fl[0]}"` : ''}><dt>${escHtml(c.name)}</dt><dd>${r.v[i] == null ? '<span class="empty">empty</span>' : escHtml(r.v[i])}${fl ? `<small><b>${escHtml(KIND[fl[0]].key)}:</b> ${escHtml(fl[1])}</small>` : ''}</dd></div>`;
    }).join('') + '</dl>';
  }
  $('rowTitle').textContent = 'Row ' + n;
  $('rowBody').innerHTML = html;
  if(typeof rowDialog.showModal === 'function') rowDialog.showModal(); else rowDialog.setAttribute('open', '');
}
rowDialog.addEventListener('click', e => { if(e.target === rowDialog || e.target.closest('[data-close]')) rowDialog.close(); });

// ------------------------------------------------------------------ tabs
function selectTab(name, quiet){
  document.querySelectorAll('#reportCard .ws-tabs [role=tab]').forEach(t => {
    const on = t.dataset.tab === name;
    t.setAttribute('aria-selected', on ? 'true' : 'false'); t.tabIndex = on ? 0 : -1;
    $(t.getAttribute('aria-controls')).classList.toggle('hidden', !on);
  });
  if(name === 'data') setStep('inspect', { reach: false });
  if(name === 'issues') setStep('review');
  if(name === 'settings') setStep('review', { reach: false });
  if(!quiet) document.querySelector('#reportCard .ws-tabs').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}
function wireTabs(list, attr, onSelect){
  const tabs = Array.from(document.querySelectorAll(list + ' [role=tab]'));
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => onSelect(t.dataset[attr]));
    t.addEventListener('keydown', e => {
      const k = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : -1;
      if(k < 0) return;
      e.preventDefault(); const nx = tabs[(k + tabs.length) % tabs.length]; nx.focus(); onSelect(nx.dataset[attr]);
    });
  });
}
wireTabs('#reportCard .ws-tabs', 'tab', n => selectTab(n, true));
function selectRTab(name){
  document.querySelectorAll('#results .ws-tabs [role=tab]').forEach(t => {
    const on = t.dataset.rtab === name;
    t.setAttribute('aria-selected', on ? 'true' : 'false'); t.tabIndex = on ? 0 : -1;
    $(t.getAttribute('aria-controls')).classList.toggle('hidden', !on);
  });
}
wireTabs('#results .ws-tabs', 'rtab', selectRTab);

// ------------------------------------------------------------------ Review: every problem, grouped by who fixes it
const SEVERITY_ORDER = { critical: 0, warning: 1, info: 2 };
function kindForFinding(f){
  const s = String(f.issue || f.code || f.title || '').toLowerCase();
  if(s.includes('duplicate')) return 'duplicate';
  if(s.includes('missing') || s.includes('empty') || s.includes('blank')) return 'missing';
  if(s.includes('inconsistent') || s.includes('variant') || s.includes('case') || s.includes('categor')) return 'inconsistent';
  return '';
}
function renderIssues(report){
  const findings = (report.findings || []).filter(f => !f.advisory).slice().sort((a,b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
  $('issuesCount').textContent = findings.length || '';
  const groups = [
    ['omixa', 'Omixa will fix these', 'Safe, well-defined fixes. You can switch any of them off in Cleaning options.'],
    ['you', 'These need your decision', 'Omixa won’t guess. Choose below, or leave them as they are.'],
    ['source', 'Fix these where the data came from', 'Cleaning can’t recover information that was never collected.'],
  ];
  if(!findings.length){ $('issuesList').innerHTML = '<p class="ok-line">No problems found. This file looks clean already.</p>'; return; }
  $('issuesList').innerHTML = groups.map(([who, title, note]) => {
    const list = findings.filter(f => (f.who_fixes || 'you') === who);
    if(!list.length) return '';
    return `<section class="iss-group g-${who}"><h3>${title} <span class="count">${list.length}</span></h3><p class="muted">${note}</p>
      <ul class="iss">${list.map((f, i) => {
        const ci = f.column ? colIndex(f.column) : -1;
        const samples = f.sample_values && f.sample_values.length ? `<p class="iss-eg">For example: ${f.sample_values.slice(0, 4).map(v => `<code>${escHtml(v)}</code>`).join(' ')}</p>` : '';
        return `<li><details><summary><span class="sev sev-${escHtml(f.severity)}" aria-hidden="true"></span>
            <span class="iss-t"><b>${escHtml(f.plain_title || f.title)}</b>${f.column ? `<span class="iss-col">${escHtml(f.column)}</span>` : ''}</span></summary>
          <div class="iss-body"><p>${escHtml(f.plain_text || f.detail || '')}</p>${f.plain_text && f.detail && f.detail !== f.plain_text ? `<p class="muted">${escHtml(f.detail)}</p>` : ''}${samples}
            ${f.suggestion ? `<p class="iss-next"><b>What to do:</b> ${escHtml(f.suggestion)}</p>` : ''}
            ${ci >= 0 || kindForFinding(f) ? `<button type="button" class="btn btn-secondary btn-sm" data-show-col="${ci}" data-show-kind="${kindForFinding(f)}">Show these rows</button>` : ''}</div></details></li>`;
      }).join('')}</ul></section>`;
  }).join('');
}
$('issuesList').addEventListener('click', e => {
  const b = e.target.closest('[data-show-col]'); if(!b) return;
  const ci = Number(b.dataset.showCol);
  showInData({ col: ci >= 0 ? ci : null, kind: b.dataset.showKind || '' });
});

// Settings (safe fixes) + whole-column choices (decisions in the Issues tab)
function ruleCheckbox(ruleId){ return document.querySelector(`.rule input[value="${CSS.escape(ruleId)}"]`); }
function renderRecommendations(recommendations){
  lastRecs = recommendations;
  if(!recommendations){ recommendationsCard.classList.add('hidden'); return; }
  recommendationsCard.classList.remove('hidden');
  const safe = recommendations.safe || [], ambiguous = recommendations.ambiguous || [];
  recSafeList.innerHTML = '';
  recSafeEmpty.style.display = safe.length ? 'none' : 'block';
  safe.forEach(rec => {
    const checkbox = ruleCheckbox(rec.rule);
    const title = RULE_TITLES[rec.rule] || rec.rule;
    const evidence = rec.findings.map(f => (f.column ? f.column + ': ' : '') + f.detail).join(' · ');
    const item = document.createElement('label');
    item.className = 'opt';
    item.innerHTML = `<input type="checkbox" ${checkbox && checkbox.checked ? 'checked' : ''}><span><strong>${escHtml(title)}</strong><em>${escHtml(rec.reason)}</em><em class="ev">${escHtml(evidence)}</em></span>`;
    const input = item.querySelector('input');
    input.addEventListener('change', () => { if(checkbox) checkbox.checked = input.checked; updateRunSummary(); });
    if(checkbox) checkbox.addEventListener('change', () => { input.checked = checkbox.checked; updateRunSummary(); });
    recSafeList.appendChild(item);
  });

  recAmbiguousList.innerHTML = '';
  const withChoices = ambiguous.filter(f => (f.resolution_options || []).length);
  $('resolveBox').classList.toggle('hidden', !withChoices.length);
  withChoices.slice().sort((a,b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]).forEach(f => {
    const options = f.resolution_options || [];
    const hasGroups = options.some(o => o.group);
    let opts;
    if(hasGroups){
      const byGroup = {};
      options.forEach(o => { (byGroup[o.group] = byGroup[o.group] || []).push(o); });
      opts = Object.entries(byGroup).map(([g, os]) => `<optgroup label="${escHtml(g)}">${os.map(o => `<option value="${escHtml(o.id)}">${escHtml(o.label)}</option>`).join('')}</optgroup>`).join('');
    }else opts = options.map(o => `<option value="${escHtml(o.id)}">${escHtml(o.label)}</option>`).join('');
    const preselect = f.issue === 'impossible_age' ? 'blank_invalid' : 'skip';
    const id = 'resolve-' + Math.random().toString(36).slice(2);
    const item = document.createElement('div');
    item.className = 'resolve';
    item.innerHTML = `<div><b>${f.column ? escHtml(f.column) : 'Whole file'}</b><p>${escHtml(f.detail)}</p>${f.sample_values && f.sample_values.length ? `<p class="muted">For example: ${escHtml(f.sample_values.join(', '))}</p>` : ''}</div>
      <label class="select"><span class="sr-only">What to do with ${escHtml(f.column || 'these values')}</span><select class="resolve-select" id="${id}" data-column="${escHtml(f.column || '')}" data-issue="${escHtml(f.issue)}">
        <option value="skip">Leave as is (no change)</option>${opts}</select></label>`;
    const sel = item.querySelector('select');
    const o = sel.querySelector(`option[value="${CSS.escape(preselect)}"]`); if(o) o.selected = true;
    recAmbiguousList.appendChild(item);
  });
}
document.addEventListener('change', e => {
  if(e.target && e.target.classList && e.target.classList.contains('resolve-select')){ e.target.dataset.touched = '1'; updateRunSummary(); }
  if(e.target && e.target.closest && e.target.closest('fieldset.rules, .pro-rule')) updateRunSummary();
});
function selectedResolutions(){
  return Array.from(document.querySelectorAll('.resolve-select')).filter(s => s.value !== 'skip')
    .map(s => ({ column: s.dataset.column, issue: s.dataset.issue, choice: s.value }));
}
function selectedLeaveAsIs(){
  const cols = new Set();
  document.querySelectorAll('.resolve-select').forEach(s => { if(s.dataset.touched === '1' && s.value === 'skip' && s.dataset.column) cols.add(s.dataset.column); });
  return Array.from(cols);
}
function selectedRules(){
  const b = Array.from(document.querySelectorAll('fieldset.rules .rule input:checked')).map(c => c.value);
  const pro = (window.OmixaPro && OmixaPro.isPro()) ? Array.from(document.querySelectorAll('.pro-rule:checked')).map(c => c.value) : [];
  return b.concat(pro);
}

function updateRunSummary(){
  const el = $('runSummary'); if(!el) return;
  const safe = (lastRecs && lastRecs.safe || []).filter(r => { const c = ruleCheckbox(r.rule); return c && c.checked; }).length;
  const decided = Object.values(reviewChoices).filter(c => c !== 'keep').length + selectedResolutions().length + Object.values(mapState).filter(s => s.enabled).length;
  const waiting = reviewItems.length - Object.values(reviewChoices).filter(c => c !== 'keep').length;
  const bits = [];
  bits.push(safe ? `${plural(safe, 'kind of fix', 'kinds of fix')} will be applied` : 'Only the rules you chose will run');
  if(decided) bits.push(`${plural(decided, 'choice')} made by you`);
  if(waiting > 0) bits.push(`${plural(waiting, 'value')} kept as they are unless you decide`);
  el.textContent = bits.join(' · ') + '.';
}

// ------------------------------------------------------------------ Review: values Omixa wasn't sure about (inline)
const REVIEW_CATS = ['invalid', 'suspicious', 'unresolved'];
let reviewItems = [], reviewChoices = {}, reviewValidation = null;
const reviewKey = (col, val) => JSON.stringify([col, val]);
function resetReview(){ reviewItems = []; reviewChoices = {}; reviewValidation = null; $('decideBox').classList.add('hidden'); $('reviewBody').innerHTML = ''; }
function flaggedTotal(v){ if(!v || !v.columns) return 0; return v.columns.reduce((n, c) => n + REVIEW_CATS.reduce((m, k) => m + (c.counts[k] || 0), 0), 0); }
async function prepareReview(v){
  reviewItems = []; reviewChoices = {}; reviewValidation = v;
  if(!flaggedTotal(v)) return;
  try{ await loadReviewItems(v); renderReview(); updateRunSummary(); }catch(_){ /* the rest of the workspace never depends on it */ }
}
async function loadReviewItems(v){
  const jobs = [];
  v.columns.forEach(c => REVIEW_CATS.forEach(cat => { if(c.counts[cat]) jobs.push({ column: c.column, category: cat }); }));
  const res = await Promise.all(jobs.map(async j => {
    const r = await fetch(base() + '/api/validate/' + lastJobId + '/rows', { method:'POST', credentials:'include', headers: apiHeaders({'Content-Type':'application/json'}),
      body: JSON.stringify({ column: j.column, category: j.category, column_types: {}, has_header: hasHeader(), limit: 1000 }) });
    const json = await r.json(); if(!r.ok) throw new Error(json.error || 'Could not load flagged values');
    return { ...j, json };
  }));
  const byKey = new Map();
  res.forEach(({ column, json }) => json.rows.forEach(r => {
    if(r.value === null || r.value === undefined) return;
    if(r.code === 'inconsistent_label' || r.code === 'needs_country') return;
    const value = String(r.value), k = reviewKey(column, value);
    if(!byKey.has(k)) byKey.set(k, { column, value, count: 0, reason: r.reason, rows: [] });
    const it = byKey.get(k); it.count += 1; it.rows.push(r.sheet_row);
  }));
  reviewItems = Array.from(byKey.values());
  res.forEach(({ column, json }) => { if(json.total > json.rows.length) reviewItems.forEach(it => { if(it.column === column) it.truncated = true; }); });
}
function renderReview(){
  const body = $('reviewBody');
  $('decideBox').classList.toggle('hidden', !reviewItems.length);
  if(!reviewItems.length) return;
  const cols = [...new Set(reviewItems.map(i => i.column))];
  body.innerHTML = cols.map(col => {
    const items = reviewItems.filter(i => i.column === col);
    return `<section class="rv-col"><div class="rv-col-head"><h4>${escHtml(col)}</h4><button type="button" class="link-btn rv-clear-col" data-col="${escHtml(col)}">Clear all in this column</button></div>${items.map(it => {
      const k = reviewKey(it.column, it.value), cur = reviewChoices[k] || 'keep', nm = 'rv' + Math.random().toString(36).slice(2);
      const where = it.rows.slice(0, 3).join(', ') + (it.rows.length > 3 ? '…' : '');
      const radio = (v, label) => `<label><input type="radio" name="${nm}" value="${v}" data-key="${escHtml(k)}"${cur === v ? ' checked' : ''}><span>${label}</span></label>`;
      return `<div class="rv-item"><div class="rv-what"><mark>${escHtml(it.value)}</mark><span class="rv-meta">${plural(it.count, 'cell')} · row ${escHtml(where)} · <button type="button" class="link-btn" data-rv-show="${escHtml(k)}">show</button></span><span class="rv-why">${escHtml(it.reason)}</span></div>
        <div class="seg seg-sm" role="radiogroup" aria-label="What to do with ${escHtml(it.value)}">${radio('keep', 'Keep')}${radio('clear', 'Clear cell')}${radio('remove_rows', 'Delete row')}</div></div>`;
    }).join('')}</section>`;
  }).join('') + (reviewItems.some(i => i.truncated) ? '<p class="muted">Very large list: only the first 1,000 flagged rows per column are shown.</p>' : '');
}
$('reviewBody').addEventListener('change', e => {
  const r = e.target.closest('input[type=radio]'); if(!r) return;
  if(r.value === 'keep') delete reviewChoices[r.dataset.key]; else reviewChoices[r.dataset.key] = r.value;
  updateRunSummary();
});
$('reviewBody').addEventListener('click', e => {
  const all = e.target.closest('.rv-clear-col');
  if(all){ reviewItems.filter(i => i.column === all.dataset.col).forEach(i => { reviewChoices[reviewKey(i.column, i.value)] = 'clear'; }); renderReview(); updateRunSummary(); return; }
  const sh = e.target.closest('[data-rv-show]');
  if(sh){ const [col, val] = JSON.parse(sh.dataset.rvShow); const ci = colIndex(col); if(ci >= 0) showInData({ col: ci, value: val }); }
});
$('reviewKeepAll').addEventListener('click', () => { reviewChoices = {}; renderReview(); updateRunSummary(); });
function reviewOptions(){
  const out = {};
  reviewItems.forEach(it => {
    const c = reviewChoices[reviewKey(it.column, it.value)];
    if(c === 'clear' || c === 'remove_rows'){ (out[it.column] = out[it.column] || {}); (out[it.column][c] = out[it.column][c] || []).push(it.value); }
  });
  return Object.keys(out).length ? { value_actions: out } : undefined;
}

// ------------------------------------------------------------------ Clean
runBtn.addEventListener('click', async () => {
  if(!selectedFile || !lastJobId) return;
  runBtn.disabled = true; runBtn.setAttribute('aria-busy', 'true');
  try{
    setStep('clean'); setPhase('working');
    const rcp = window.OMIXA_RECIPE || {};
    const sendBody = { rules: selectedRules(), resolutions: selectedResolutions(),
      leave_as_is: (selectedLeaveAsIs() || []).concat(rcp.leave_as_is || []),
      has_header: hasHeader(), options: Object.assign({}, rcp.options || {}, reviewOptions() || {}),
      cleaning_profile: mappingProfile() || rcp.cleaning_profile || undefined,
      profile_id: (window.OmixaPro && OmixaPro.profileId()) || undefined };
    showProgress('Cleaning your data', 'Applying the fixes and recording every change. Your original stays as it is.', null);
    reportCard.classList.add('is-busy');
    const procRes = await fetch(base() + '/api/process/' + lastJobId, { method:'POST', credentials:'include', headers: apiHeaders({'Content-Type':'application/json'}), body: JSON.stringify(sendBody) });
    let procJson = await procRes.json();
    if(procRes.status === 402 && procJson.out_of_credits){
      if(window.OmixaCredits){ OmixaCredits.paint(procJson.credits); OmixaCredits.outOfCleans(procJson.credits); }
      const e = new Error(escHtml(procJson.error) + ' <a href="/pricing">See Omixa Pro</a>'); e.title = 'No free cleans left today'; throw e;
    }
    if(!procRes.ok) throw upgradeAwareError(procRes.status, procJson, 'Cleaning failed.');
    if(procJson.credits && window.OmixaCredits) OmixaCredits.paint(procJson.credits);
    if(procRes.status === 202){
      const done = await pollJob(lastJobId, j => j.status === 'processed' && j.summary, 'Cleaning your data');
      procJson = { summary: done.summary };
    }
    hideProgress();
    lastRunBody = sendBody;
    reportCard.classList.add('hidden');
    renderResults(procJson.summary);
    if(window.OmixaPro) OmixaPro.showResults(procJson.summary);
    if(window.OmixaPreview) OmixaPreview.show(lastJobId, procJson.summary, lastRunBody);
    downloadBtn.classList.remove('hidden'); resetBtn.classList.remove('hidden');
    setPhase('done'); setStep('download');
    requestAnimationFrame(() => results.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }catch(err){
    showError(err.title || 'Cleaning didn’t finish', err.message, null);
    setStep('clean', { err: true });
    setPhase('review');
  }finally{
    runBtn.disabled = false; runBtn.removeAttribute('aria-busy'); reportCard.classList.remove('is-busy');
  }
});

// ------------------------------------------------------------------ Results: before → after, what changed, download
function changeLog(){ return (lastSummary && lastSummary.change_log) || { cell_changes: [], removed_rows: [] }; }
function changesByRow(){
  const m = new Map();
  (changeLog().cell_changes || []).forEach(c => {
    if(typeof c.source_row !== 'number') return;
    if(cmp.rule && c.rule !== cmp.rule) return;
    if(!m.has(c.source_row)) m.set(c.source_row, {});
    const row = m.get(c.source_row);
    if(row[c.column]) row[c.column] = { ...c, original: row[c.column].original };   // several rules on one cell: first original, last value
    else row[c.column] = c;
  });
  return m;
}
function removedRows(){
  const m = new Map();
  (changeLog().removed_rows || []).forEach(r => { if(typeof r.source_row === 'number' && (!cmp.rule || r.rule === cmp.rule)) m.set(r.source_row, r); });
  return m;
}

function renderResults(summary){
  lastSummary = summary;
  results.classList.remove('hidden');
  const c = summary.quality_comparison || (summary.cleaning_summary && summary.cleaning_summary.quality_comparison) || null;
  const review = c && c.review, pl = (c && c.plain) || null, post = summary.quality_report;
  const before = preCleanScore != null ? preCleanScore : (pl ? pl.before : post && post.score);
  const after = post ? post.score : (pl ? pl.after : null);
  const stA = (post && post.status) || statusOf(after);
  $('resultsHeading').textContent = review && !review.clean ? 'Cleaned. A few things still need you.' : 'Cleaned. Your file is ready.';
  $('resultsSub').textContent = pl ? pl.headline : 'Here’s what changed.';
  const log = changeLog();
  const cells = log.cell_changes_total != null ? log.cell_changes_total : (log.cell_changes || []).length;
  const removed = log.removed_rows_total != null ? log.removed_rows_total : (log.removed_rows || []).length;
  $('stats').innerHTML = `<dl class="kpis">
      <div><dt>Score</dt><dd>${before != null ? `<span class="from">${escHtml(before)}</span><span aria-hidden="true"> → </span><span class="sr-only"> to </span>` : ''}<b>${escHtml(after != null ? after : '–')}</b><small>${escHtml(stA.label)}</small></dd></div>
      <div><dt>Cells changed</dt><dd><b>${Number(cells).toLocaleString()}</b><small>each one listed below</small></dd></div>
      <div><dt>Rows</dt><dd><b>${Number(summary.rows_out).toLocaleString()}</b><small>${summary.rows_in === summary.rows_out ? 'all kept' : `of ${Number(summary.rows_in).toLocaleString()}, ${plural(removed, 'removed', 'removed')}`}</small></dd></div>
      <div><dt>Left for you</dt><dd><b>${escHtml(pl && pl.left_total != null ? pl.left_total : (review ? review.count || 0 : 0))}</b><small>${review && !review.clean ? 'see What changed' : 'nothing urgent'}</small></dd></div>
    </dl>`;

  const fixed = pl && pl.fixed && pl.fixed.length ? `<section class="sum-block"><h3>What Omixa fixed <span class="count">${escHtml(pl.fixed_total)}</span></h3><ul class="ticks">${pl.fixed.map(x => `<li>${escHtml(x.text)}</li>`).join('')}</ul></section>` : '';
  const left = pl && pl.left && pl.left.length ? `<section class="sum-block sum-left"><h3>What’s left for you <span class="count">${escHtml(pl.left_total)}</span></h3><p class="muted">Omixa never guesses. These need someone who knows the data.</p>
      <ul class="left">${pl.left.map(x => `<li><b>${escHtml(x.title)}</b><p>${escHtml(x.text)}</p><p class="muted">${escHtml(x.how)}</p></li>`).join('')}</ul></section>` : '';
  $('changeSummary').innerHTML = fixed + left;
  $('scoreWhy').innerHTML = howScoredHtml(post);
  renderDetails(summary);

  const counts = {};
  (log.cell_changes || []).forEach(x => { counts[x.rule] = (counts[x.rule] || 0) + 1; });
  (log.removed_rows || []).forEach(x => { counts[x.rule] = (counts[x.rule] || 0) + 1; });
  cmp.rule = ''; cmp.limit = 300;
  $('cmpRule').innerHTML = '<option value="">Every change</option>' + Object.entries(counts).sort((a, b) => b[1] - a[1])
    .map(([r, n]) => `<option value="${escHtml(r)}">${escHtml(RULE_TITLES[r] || r.replace(/_/g, ' '))} (${n.toLocaleString()})</option>`).join('');
  renderCompare();
  selectRTab('changes');
}

function renderCompare(){
  const table = $('cmpGrid'), foot = $('cmpFoot'), legend = $('cmpLegend');
  if(!preview || preview.error){ table.innerHTML = ''; legend.innerHTML = ''; foot.textContent = 'The before and after view isn’t available for this file. The change log under “What changed” lists every change.'; return; }
  const cols = preview.columns, byRow = changesByRow(), rem = removedRows(), log = changeLog();
  const byN = new Map(preview.rows.map(r => [r.n, r]));
  const ns = new Set(byRow.keys()); rem.forEach((_, n) => ns.add(n));
  let list = cmp.only ? Array.from(ns).sort((a, b) => a - b) : preview.rows.map(r => r.n).concat(Array.from(ns).filter(n => !byN.has(n))).sort((a, b) => a - b);
  const total = list.length; list = list.slice(0, cmp.limit);
  legend.innerHTML = cmp.view === 'after'
    ? '<span class="lg k-changed"><i aria-hidden="true"></i>Changed<em>Hover or open the row to see the old value and why.</em></span><span class="lg k-removed"><i aria-hidden="true"></i>Removed<em>This row is not in the cleaned file.</em></span>'
    : '<span class="lg k-old"><i aria-hidden="true"></i>Will change<em>The value as uploaded.</em></span><span class="lg k-removed"><i aria-hidden="true"></i>Removed<em>This row is not in the cleaned file.</em></span>';
  const head = `<thead><tr><th class="rn" scope="col">Row</th>${cols.map(c => `<th scope="col">${escHtml(c.name)}</th>`).join('')}</tr></thead>`;
  const body = list.map(n => {
    const r = byN.get(n), ch = byRow.get(n) || {}, rm = rem.get(n);
    const tds = cols.map((c, i) => {
      const x = ch[c.name];
      if(x){
        const shown = cmp.view === 'after' ? x.new : x.original;
        const cls = cmp.view === 'after' ? 'k-changed' : 'k-old';
        const tip = cmp.view === 'after' ? `Was: ${x.original == null || x.original === '' ? 'empty' : x.original} · ${RULE_TITLES[x.rule] || x.reason || ''}` : `Becomes: ${x.new == null || x.new === '' ? 'empty' : x.new}`;
        return `<td class="${cls}" title="${escHtml(tip)}">${shown == null || shown === '' ? '<span class="empty">empty</span>' : escHtml(shown)}</td>`;
      }
      const v = r ? r.v[i] : undefined;
      return `<td>${v === undefined ? '<span class="empty">…</span>' : v == null ? '<span class="empty">empty</span>' : escHtml(v)}</td>`;
    }).join('');
    return `<tr class="${rm ? 'removed' : ''}" data-n="${n}"><th scope="row" class="rn"><button type="button" class="rn-btn" data-n="${n}" aria-label="Open row ${n}">${n}</button>${rm ? `<span class="dup-tag">${rm.duplicate_of_source_row ? 'removed, copy of ' + rm.duplicate_of_source_row : 'removed'}</span>` : ''}</th>${tds}</tr>`;
  }).join('');
  table.innerHTML = head + `<tbody>${body || `<tr><td class="none" colspan="${cols.length + 1}">No cell was changed${cmp.rule ? ' by this step' : ''}.</td></tr>`}</tbody>`;
  let text = `${plural(total, 'row')}${cmp.only ? ' changed' : ''}`;
  if(log.truncated) text += ` · the first ${(log.cell_changes || []).length.toLocaleString()} cell changes are shown; the totals above are exact`;
  foot.innerHTML = escHtml(text) + (total > list.length ? ` <button type="button" class="link-btn" id="cmpMore">Show ${Math.min(300, total - list.length)} more</button>` : '');
}
document.querySelectorAll('#panelChanges .seg button').forEach(b => b.addEventListener('click', () => {
  cmp.view = b.dataset.view;
  document.querySelectorAll('#panelChanges .seg button').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
  renderCompare();
}));
$('cmpRule').addEventListener('change', e => { cmp.rule = e.target.value; cmp.limit = 300; renderCompare(); });
$('cmpOnlyChanged').addEventListener('change', e => { cmp.only = e.target.checked; cmp.limit = 300; renderCompare(); });
$('panelChanges').addEventListener('click', e => {
  if(e.target.id === 'cmpMore'){ cmp.limit += 300; return renderCompare(); }
  const b = e.target.closest('.rn-btn') || e.target.closest('tbody tr[data-n]');
  if(b) openRow(Number(b.dataset.n), 'compare');
});

function tableFrom(headers, rows){
  const cellHtml = cell => (cell && typeof cell === 'object' && 'html' in cell) ? cell.html : escHtml(cell);
  return `<div class="tbl-scroll"><table class="tbl"><thead><tr>${headers.map(h => `<th>${escHtml(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${cellHtml(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function renderDetails(summary){
  const out = [], d = summary.details || {};
  if(summary.cleaning_summary && summary.cleaning_summary.text) out.push(`<h4>Cleaning summary</h4><pre class="cleaning-summary-text">${escHtml(summary.cleaning_summary.text)}</pre>`);
  if(d.missing_values){
    const rows = Object.entries(d.missing_values.per_column || {});
    if(rows.length) out.push('<h4>Missing values by column</h4>' + tableFrom(['Column', 'Action', 'Missing', 'Filled'], rows.map(([col, v]) => [col, String(v.action).replace(/_/g, ' '), v.missing_percentage + '%', v.filled ?? '–'])));
  }
  if(d.formatting && Object.keys(d.formatting.per_column_cells_changed || {}).length) out.push('<h4>Formatting by column</h4>' + tableFrom(['Column', 'Cells changed'], Object.entries(d.formatting.per_column_cells_changed)));
  if(d.duplicates) out.push(`<h4>Duplicates</h4><p>Found ${escHtml(d.duplicates.duplicate_rows_found)}, removed ${escHtml(d.duplicates.removed)}, kept the ${escHtml(d.duplicates.kept)} occurrence.</p>`);
  if(d.column_names && Object.keys(d.column_names.renamed || {}).length) out.push('<h4>Column names</h4>' + tableFrom(['Original', 'Cleaned'], Object.entries(d.column_names.renamed)));
  ['missing_token_normalization','numeric_text_cleaning','gender_standardization','country_standardization','boolean_standardization','currency_label_standardization','case_standardization','categorical_standardization','email_cleaning','phone_cleaning','date_standardization'].forEach(rule => {
    const detail = d[rule], per = detail && detail.per_column, rows = per ? Object.entries(per) : [];
    if(!rows.length && !(detail && detail.skipped_ambiguous && detail.skipped_ambiguous.length)) return;
    let h = `<h4>${escHtml(RULE_TITLES[rule] || rule)}</h4>`;
    if(rows.length) h += tableFrom(['Column', 'Cells changed'], rows.map(([col, v]) => [col, typeof v === 'object' ? (v.changed ?? '–') : v]));
    if(detail.skipped_ambiguous && detail.skipped_ambiguous.length) h += `<p class="muted">Skipped (too ambiguous to change safely): ${escHtml(detail.skipped_ambiguous.join(', '))}</p>`;
    out.push(h);
  });
  const mapRows = mappingResultRows(summary);
  if(mapRows.length) out.push('<h4>Value standardization</h4>' + tableFrom(['Column', 'Type', 'Changed automatically', 'Decided by you', 'Left as is'], mapRows));
  if(summary.resolutions_applied && summary.resolutions_applied.length) out.push('<h4>Your choices</h4>' + tableFrom(['Column', 'Issue', 'Choice', 'Cells changed'], summary.resolutions_applied.map(r => [r.column, r.issue.replace(/_/g, ' '), r.choice.replace(/_/g, ' '), r.changed])));
  $('detailBlocks').innerHTML = out.join('');
}

// ------------------------------------------------------------------ Download
async function saveDownloadedFile(blob, filename){
  if(window.showSaveFilePicker){
    const dot = filename.lastIndexOf('.'), ext = dot > -1 ? filename.slice(dot) : '';
    try{
      const handle = await window.showSaveFilePicker({ suggestedName: filename, types: ext ? [{ description: ext.slice(1).toUpperCase() + ' file', accept: { [blob.type || 'application/octet-stream']: [ext] } }] : undefined });
      const w = await handle.createWritable(); await w.write(blob); await w.close(); return true;
    }catch(e){ if(e.name === 'AbortError') return false; }
  }
  const url = URL.createObjectURL(blob), a = document.createElement('a');
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
  return true;
}
downloadBtn.addEventListener('click', async () => {
  if(!lastJobId || downloadBtn.getAttribute('aria-busy') === 'true') return;
  downloadBtn.setAttribute('aria-busy', 'true'); const label = downloadBtn.textContent; downloadBtn.textContent = 'Preparing your file…';
  try{ const ok = await doDownload(); if(ok && window.Omixa && Omixa.toast) Omixa.toast('Your cleaned file is downloading.', { type: 'success' }); }
  finally{ downloadBtn.removeAttribute('aria-busy'); downloadBtn.textContent = label; }
});
async function doDownload(){
  let r;
  try{ r = await fetch(base() + '/api/download/' + lastJobId + '?format=url&keep=1', { credentials:'include', headers: apiHeaders() }); }
  catch(e){ showError('Download failed', 'Could not reach the server. Check your connection and try again.'); return false; }
  if(r.ok && (r.headers.get('Content-Type') || '').includes('application/json')){
    const j = await r.json(), a = document.createElement('a');
    a.href = j.url; a.download = j.filename || ''; a.rel = 'noopener'; a.target = '_self';
    document.body.appendChild(a); a.click(); a.remove(); return true;
  }
  if(!r.ok){
    let msg = 'HTTP ' + r.status;
    try{ const j = await r.json(); msg = j.detail || j.error || msg; }catch(e){ /* not JSON */ }
    showError('Download failed', escHtml(msg)); return false;
  }
  const blob = await r.blob(), cd = r.headers.get('Content-Disposition') || '', m = cd.match(/filename="?([^"]+)"?/);
  return saveDownloadedFile(blob, m ? m[1] : 'cleaned_output');
}

function resetAll(){
  selectedFile = null; lastJobId = null; preCleanScore = null; preview = null; lastSummary = null; reached = 0;
  resetReview(); resetMapping();
  fileInput.value = ''; runBtn.disabled = true;
  results.classList.add('hidden'); reportCard.classList.add('hidden');
  downloadBtn.classList.add('hidden'); resetBtn.classList.add('hidden');
  hideProgress(); $('errorBox').classList.add('hidden');
  setStep('upload', { reach: false }); setPhase('idle'); showWorkspace(false);
}
resetBtn.addEventListener('click', resetAll);
$('changeFileBtn').addEventListener('click', resetAll);

// ------------------------------------------------------------------ Standardize values (Pro): unchanged behaviour, new dialog
const mapBtn = $('mapBtn'), mapDialog = $('mapDialog');
const MAP_LABEL = { country: 'Countries', boolean: 'Yes / No', currency: 'Currency labels', category: 'Category labels' };
let mapState = {};
const mapKey = (col, cat) => JSON.stringify([col, cat]);
function resetMapping(){ mapState = {}; if(mapBtn) mapBtn.classList.add('hidden'); const r = $('proMapRow'); if(r) r.classList.add('hidden'); }
function updateMapButton(){
  const all = Object.values(mapState), on = all.filter(s => s.enabled).length;
  mapBtn.classList.toggle('hidden', !all.length); $('proMapRow').classList.toggle('hidden', !all.length);
  mapBtn.textContent = on ? `Standardize values (${plural(on, 'column')} chosen)` : 'Standardize values';
  updateRunSummary();
}
async function mapFetch(body){
  const res = await fetch(base() + '/api/cleaning/mapping/' + lastJobId, { method: 'POST', credentials: 'include', headers: apiHeaders({'Content-Type': 'application/json'}), body: JSON.stringify({ has_header: hasHeader(), ...body }) });
  const json = await res.json(); if(!res.ok) throw new Error(json.error || 'Could not prepare the preview'); return json;
}
async function prepareMapping(){
  resetMapping();
  if(!lastJobId || !(window.OmixaPro && OmixaPro.isPro())) return;
  try{
    const json = await mapFetch({});
    (json.suggestions || []).forEach(s => { mapState[mapKey(s.column, s.category)] = { column: s.column, category: s.category, enabled: false, output_format: s.output_format, formats: s.output_formats, custom: [], decisions: {}, preview: s }; });
    updateMapButton();
  }catch(_){ /* optional */ }
}
async function mapRefresh(key){
  const st = mapState[key], mappings = {}; st.custom.forEach(m => { mappings[m.from] = m.to; });
  try{ const json = await mapFetch({ column: st.column, category: st.category, output_format: st.output_format, mappings }); st.preview = { ...json.preview, output_formats: st.formats }; st.error = ''; }
  catch(err){ st.error = err.message; }
  renderMapping();
}
function mapItemHtml(key, it){
  const k = escHtml(key);
  if(it.status === 'safe' || it.status === 'user_defined') return `<div class="rv-item"><div class="rv-what"><span><mark>${escHtml(it.original)}</mark> → <strong>${escHtml(it.proposed)}</strong></span><span class="rv-meta">${plural(it.count, 'cell')} · applied automatically</span><span class="rv-why">${escHtml(it.reason)}</span></div></div>`;
  if(it.status === 'not_applicable') return '';
  const cur = (mapState[key].decisions[String(it.original)] || {}), c = cur.choice || 'later';
  const label = it.status === 'review' ? 'Needs your approval' : it.status === 'ambiguous' ? 'Ambiguous: not changed' : 'Not recognised: not changed';
  const opt = (v, t) => `<option value="${v}"${c === v ? ' selected' : ''}>${t}</option>`, orig = escHtml(JSON.stringify(it.original));
  return `<div class="rv-item"><div class="rv-what"><span><mark>${escHtml(it.original)}</mark>${it.proposed ? ` → <strong>${escHtml(it.proposed)}</strong>?` : ''}</span><span class="rv-meta">${plural(it.count, 'cell')} · ${label}</span><span class="rv-why">${escHtml(it.reason)}</span></div>
    <div><select class="mp-choice" data-key="${k}" data-orig="${orig}" aria-label="What to do with ${escHtml(it.original)}">${opt('later', 'Decide later (left unchanged)')}${opt('reject', 'Keep as is')}${it.proposed ? opt('accept', 'Use “' + escHtml(it.proposed) + '”') : ''}${opt('edit', 'Type my own…')}</select>${c === 'edit' ? `<input class="mp-edit" data-key="${k}" data-orig="${orig}" maxlength="200" value="${escHtml(cur.value || '')}" aria-label="Your value for ${escHtml(it.original)}">` : ''}</div></div>`;
}
function renderMapping(){
  const body = $('mapBody'), states = Object.entries(mapState), keepTop = body.scrollTop;
  if(!states.length){ body.innerHTML = '<p class="muted">No column looks like countries, yes/no flags, currency labels or inconsistent categories.</p>'; return; }
  body.innerHTML = states.map(([key, st]) => {
    const p = st.preview, sm = p.summary, k = escHtml(key);
    const fmt = Object.entries(st.formats).map(([v, t]) => `<option value="${v}"${st.output_format === v ? ' selected' : ''}>${escHtml(t)}</option>`).join('');
    const items = (p.items || []).map(it => mapItemHtml(key, it)).join('');
    const custom = st.custom.map((m, i) => `<div class="mp-custom">Your mapping: “${escHtml(m.from)}” → “${escHtml(m.to)}” <button type="button" class="link-btn mp-del" data-key="${k}" data-i="${i}">remove</button></div>`).join('');
    return `<section class="rv-col mp-col"><div class="rv-col-head"><h4>${escHtml(st.column)} · ${MAP_LABEL[st.category] || escHtml(st.category)}</h4><label class="toggle"><input type="checkbox" class="mp-enable" data-key="${k}"${st.enabled ? ' checked' : ''}><span>Standardize this column</span></label></div>
      <p class="muted">${escHtml(p.column_fit && p.column_fit.reason || '')} ${plural(sm.will_apply, 'cell')} would change automatically, ${sm.needs_approval + sm.ambiguous + sm.unrecognised} need a decision or stay as they are.</p>
      ${Object.keys(st.formats).length > 1 ? `<label class="select">Write values as <select class="mp-format" data-key="${k}">${fmt}</select></label>` : ''}
      ${st.error ? `<p class="field-error" role="alert">${escHtml(st.error)}</p>` : ''}${items || '<p class="muted">Nothing to change in this column.</p>'}${p.items_truncated ? '<p class="muted">Only the most common values are listed.</p>' : ''}
      ${custom}<div class="mp-add"><input class="mp-from" data-key="${k}" maxlength="200" placeholder="Value in your file" aria-label="Value in your file"><input class="mp-to" data-key="${k}" maxlength="200" placeholder="Should become" aria-label="Should become"><button type="button" class="btn btn-secondary btn-sm mp-addbtn" data-key="${k}">Add</button></div></section>`;
  }).join('');
  body.scrollTop = keepTop;
}
function openMapping(){ renderMapping(); if(typeof mapDialog.showModal === 'function'){ if(!mapDialog.open) mapDialog.showModal(); } else mapDialog.setAttribute('open', ''); }
function closeMapping(){ if(mapDialog.open) mapDialog.close(); else mapDialog.removeAttribute('open'); updateMapButton(); }
mapBtn.addEventListener('click', openMapping);
mapDialog.addEventListener('change', e => {
  const t = e.target, key = t.dataset && t.dataset.key; if(!key || !mapState[key]) return;
  const st = mapState[key];
  if(t.classList.contains('mp-enable')){ st.enabled = t.checked; if(t.checked) Object.values(mapState).forEach(o => { if(o !== st && o.column === st.column) o.enabled = false; }); renderMapping(); }
  else if(t.classList.contains('mp-format')){ st.output_format = t.value; mapRefresh(key); }
  else if(t.classList.contains('mp-choice')){ const o = String(JSON.parse(t.dataset.orig)); if(t.value === 'later') delete st.decisions[o]; else st.decisions[o] = { choice: t.value, value: (st.decisions[o] || {}).value || '' }; renderMapping(); }
});
mapDialog.addEventListener('input', e => {
  const t = e.target; if(!t.classList || !t.classList.contains('mp-edit')) return;
  const st = mapState[t.dataset.key], o = String(JSON.parse(t.dataset.orig)); if(st && st.decisions[o]) st.decisions[o].value = t.value;
});
mapDialog.addEventListener('click', e => {
  const t = e.target.closest && e.target.closest('button'); if(!t) return;
  if(t.id === 'mapDone' || t.id === 'mapClose') return closeMapping();
  if(t.id === 'mapClear'){ Object.values(mapState).forEach(s => { s.enabled = false; s.decisions = {}; }); renderMapping(); return closeMapping(); }
  const key = t.dataset.key, st = key && mapState[key]; if(!st) return;
  if(t.classList.contains('mp-del')){ st.custom.splice(Number(t.dataset.i), 1); mapRefresh(key); }
  if(t.classList.contains('mp-addbtn')){
    const sec = t.closest('.mp-col'), from = sec.querySelector('.mp-from').value.trim(), to = sec.querySelector('.mp-to').value.trim();
    if(!from || !to){ st.error = 'Fill in both boxes. A mapping to nothing is not allowed.'; return renderMapping(); }
    st.custom = st.custom.filter(m => m.from.toLowerCase() !== from.toLowerCase()); st.custom.push({ from, to }); st.enabled = true; mapRefresh(key);
  }
});
mapDialog.addEventListener('close', updateMapButton);
function mappingProfile(){
  const columns = {}, decisions = [];
  Object.values(mapState).filter(s => s.enabled).forEach(st => {
    const rule = { type: 'standardize_values', category: st.category, output_format: st.output_format }, mappings = {};
    st.custom.forEach(m => { mappings[m.from] = m.to; }); if(Object.keys(mappings).length) rule.mappings = mappings;
    columns[st.column] = { rules: [rule] };
    Object.entries(st.decisions).forEach(([original, d]) => {
      if(d.choice === 'reject') decisions.push({ column: st.column, original, action: 'reject' });
      else if(d.choice === 'accept') decisions.push({ column: st.column, original, action: 'accept' });
      else if(d.choice === 'edit' && d.value && d.value.trim()) decisions.push({ column: st.column, original, action: 'accept', value: d.value.trim() });
    });
  });
  if(!Object.keys(columns).length) return undefined;
  return decisions.length ? { name: 'Standardize values', columns, decisions } : { name: 'Standardize values', columns };
}
function mappingResultRows(summary){
  const eng = summary && summary.cleaning_engine; if(!eng || !eng.columns) return [];
  const rows = [];
  Object.entries(eng.columns).forEach(([col, info]) => {
    const r = (info.rules || []).find(x => x.type === 'standardize_values' && x.status === 'ran'); if(!r) return;
    rows.push([col, MAP_LABEL[(r.metrics || {}).category] || '', r.changed, info.review_items - info.review_pending, info.review_pending]);
  });
  return rows;
}

// ------------------------------------------------------------------ Pro: re-run with changed choices; recipes
async function rerunWith(extra){
  if(!lastJobId || !lastRunBody) return;
  const body = Object.assign({}, lastRunBody, extra || {});
  const r = await fetch(base() + '/api/process/' + lastJobId, { method:'POST', credentials:'include', headers: apiHeaders({'Content-Type':'application/json'}), body: JSON.stringify(body) });
  const j = await r.json(); if(!r.ok) throw new Error(j.error || 'Could not re-run');
  lastRunBody = body; renderResults(j.summary);
  if(window.OmixaPreview) OmixaPreview.show(lastJobId, j.summary, lastRunBody);
  return j;
}
function applyRecipe(settings){
  if(!settings) return;
  if(Array.isArray(settings.rules)){
    const want = new Set(settings.rules);
    document.querySelectorAll('fieldset.rules .rule input, .pro-rule').forEach(c => { c.checked = want.has(c.value); });
  }
  window.OMIXA_RECIPE = settings; updateRunSummary();
}
