// Admin dashboard: fetches JSON from /admin/api/* (session-cookie
// authenticated, same-origin) and renders it. No secrets live here —
// the CSRF token used for the purge button comes from a value the
// server already rendered into the page (window.OMIXA_ADMIN_CSRF),
// scoped to this admin's own session.
(function () {
  const $ = (id) => document.getElementById(id);
  const csrf = window.OMIXA_ADMIN_CSRF || '';

  function fmtPct(v) { return v === null || v === undefined ? '\u2013' : v + '%'; }
  function fmtMs(v) {
    if (v === null || v === undefined) return '\u2013';
    return v >= 1000 ? (v / 1000).toFixed(1) + 's' : Math.round(v) + 'ms';
  }
  function fmtDate(ts) {
    if (!ts) return '\u2013';
    return new Date(ts * 1000).toLocaleString();
  }
  function ago(ts) {
    if (!ts) return '\u2013';
    const d = Math.round(Date.now() / 1000 - ts);
    if (d < 60) return 'just now';
    if (d < 3600) return Math.round(d / 60) + ' min ago';
    if (d < 86400) return Math.round(d / 3600) + ' h ago';
    if (d < 7 * 86400) return Math.round(d / 86400) + ' d ago';
    return new Date(ts * 1000).toLocaleDateString();
  }
  const human = (k) => { const t = String(k || '').replace(/_/g, ' ').trim(); return t.charAt(0).toUpperCase() + t.slice(1); };
  function bars(list, empty) {
    if (!list.length) return `<p class="hint">${empty}</p>`;
    const max = Math.max(...list.map(([, n]) => n)) || 1;
    return list.map(([name, n]) => `<div class="ad-bar"><div class="ad-bar-top"><span>${esc(human(name))}</span><b>${n}</b></div>` +
      `<div class="ad-bar-track"><i style="width:${Math.max(4, Math.round(n / max * 100))}%"></i></div></div>`).join('');
  }
  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  }

  async function loadUsers() {
    try {
      const res = await fetch('/admin/api/users', { credentials: 'same-origin' });
      if (!res.ok) return;
      const u = await res.json();
      if (!u.available) { ['statUsers','statProUsers','statNewUsers7','statNewUsers30'].forEach(id => { $(id).textContent = 'n/a'; }); return; }
      $('statUsers').textContent = u.total_users;
      $('statProUsers').textContent = u.pro_users;
      $('statNewUsers7').textContent = u.new_last_7d;
      $('statNewUsers30').textContent = u.new_last_30d;
    } catch (e) { /* leave placeholders */ }
  }

  async function loadStats() {
    const windowVal = $('windowSelect').value;
    const res = await fetch('/admin/api/stats?window=' + encodeURIComponent(windowVal), { credentials: 'same-origin' });
    if (!res.ok) return;
    const s = await res.json();

    $('statTotalJobs').textContent = s.total_jobs ?? '\u2013';
    $('statSessions').textContent = s.distinct_sessions ?? '\u2013';
    $('statSuccessRate').textContent = fmtPct(s.processing_success_rate_pct);
    $('statAvgTime').textContent = fmtMs(s.avg_processing_ms);
    $('statQualityBefore').textContent = s.avg_quality_score_before == null ? '\u2013' : Math.round(s.avg_quality_score_before);
    $('statQualityAfter').textContent = s.avg_quality_score_after == null ? '\u2013' : Math.round(s.avg_quality_score_after);
    $('healthBefore').style.width = (s.avg_quality_score_before || 0) + '%';
    $('healthAfter').style.width = (s.avg_quality_score_after || 0) + '%';
    $('statFailures').textContent = s.processing_failure_count ?? '\u2013';
    $('statErrors').textContent = s.error_count ?? '\u2013';

    const formats = s.by_format || {};
    const total = Object.values(formats).reduce((x, y) => x + y, 0);
    $('formatBreakdown').innerHTML = total
      ? '<div class="ad-seg">' + Object.entries(formats).map(([k, v], i) => `<i class="c${i % 3}" style="width:${v / total * 100}%"></i>`).join('') + '</div>' +
        '<ul class="ad-legend">' + Object.entries(formats).map(([k, v], i) => `<li><i class="c${i % 3}"></i>${esc(k.toUpperCase())}<b>${v}</b><span>${Math.round(v / total * 100)}%</span></li>`).join('') + '</ul>'
      : '<p class="hint">No uploads yet.</p>';
    $('ruleBreakdown').innerHTML = bars((s.top_rules || []).slice(0, 6), 'No processed jobs yet.');
    $('issueBreakdown').innerHTML = bars((s.top_issues || []).slice(0, 6), 'No issues found yet.');
  }

  function statusBadge(status) {
    const map = { processed: 'success', downloaded: 'success', uploaded: 'info', failed: 'danger', expired: 'warning' };
    const cls = map[status] || 'info';
    return `<span class="ad-status ad-${cls}">${esc(status || 'unknown')}</span>`;
  }

  async function loadJobs() {
    const params = new URLSearchParams();
    const q = $('jobSearch').value.trim();
    const status = $('statusFilter').value;
    const format = $('formatFilter').value;
    if (q) params.set('q', q);
    if (status) params.set('status', status);
    if (format) params.set('format', format);
    params.set('limit', '50');

    const res = await fetch('/admin/api/jobs?' + params.toString(), { credentials: 'same-origin' });
    if (!res.ok) return;
    const data = await res.json();
    const tbody = $('jobsTableBody');
    const jobs = data.jobs || [];

    $('jobsEmpty').style.display = jobs.length ? 'none' : '';
    tbody.innerHTML = jobs.map((j) => {
      const b4 = j.quality_score_before, af = j.quality_score_after;
      const health = af == null ? '\u2013' : `<span class="ad-q">${b4 ?? '\u2013'} to <b>${af}</b></span>`;
      return `<tr>
        <td><div class="ad-file"><span class="ad-ext">${esc((j.original_ext || '?').toUpperCase())}</span><div><b>${esc(j.original_filename || '\u2013')}</b><code>${esc((j.job_id || '').slice(0, 8))}</code></div></div></td>
        <td>${statusBadge(j.status)}</td>
        <td>${j.rows_out == null ? '\u2013' : (j.rows_in ?? '\u2013') + ' to ' + j.rows_out}</td>
        <td>${health}</td>
        <td title="${esc(fmtDate(j.created_at))}">${ago(j.created_at)}</td>
      </tr>`;
    }).join('');
  }

  async function loadErrors() {
    const res = await fetch('/admin/api/errors', { credentials: 'same-origin' });
    if (!res.ok) return;
    const data = await res.json();
    const errors = data.errors || [];
    $('errorsList').innerHTML = errors.length
      ? '<table><thead><tr><th>When</th><th>Route</th><th>Type</th><th>Job</th></tr></thead><tbody>' +
        errors.map((e) => `<tr><td>${fmtDate(e.ts)}</td><td>${esc(e.route)}</td><td>${esc(e.error_type)}</td><td><code class="mono-sm">${esc((e.job_id || '').slice(0, 8))}</code></td></tr>`).join('') +
        '</tbody></table>'
      : '<p class="ad-ok">No errors. All good.</p>';
  }

  async function loadFeedback() {
    const rating = $('feedbackFilter').value;
    const res = await fetch('/admin/api/feedback' + (rating ? '?rating=' + encodeURIComponent(rating) : ''), { credentials: 'same-origin' });
    if (!res.ok) return;
    const data = await res.json();
    const sm = data.summary || {};
    const stars = (n) => '\u2605'.repeat(n) + '\u2606'.repeat(5 - n);
    $('fbAvg').textContent = sm.count ? sm.average : '\u2013';
    $('fbStars').textContent = sm.count ? stars(Math.round(sm.average)) : '';
    $('feedbackSummary').textContent = sm.count
      ? 'from ' + sm.count + ' review' + (sm.count === 1 ? '' : 's')
      : 'No feedback yet.';
    const items = data.items || [];
    $('feedbackList').innerHTML = items.map((f) => `<blockquote class="ad-fb">
        <div class="ad-fb-top"><span class="ad-stars">${stars(f.rating)}</span><span class="ad-chip">${esc(f.category)}</span><time title="${esc(fmtDate(f.ts))}">${ago(f.ts)}</time></div>
        <p>${esc(f.message)}</p>
        <footer>${esc(f.name || 'Anonymous')}${f.email ? ' · <span>' + esc(f.email) + '</span>' : ''}</footer>
      </blockquote>`).join('');
  }

  async function loadLogins() {
    const res = await fetch('/admin/api/logins', { credentials: 'same-origin' });
    if (!res.ok) return;
    const data = await res.json();
    const attempts = data.attempts || [];
    $('loginsList').innerHTML = attempts.length
      ? '<table><thead><tr><th>When</th><th>Result</th></tr></thead><tbody>' +
        attempts.slice(0, 6).map((a) => `<tr><td title="${esc(fmtDate(a.ts))}">${ago(a.ts)}</td><td>${a.success ? '<span class="ad-status ad-success">success</span>' : '<span class="ad-status ad-danger">failed</span>'}</td></tr>`).join('') +
        '</tbody></table>'
      : '<p class="hint">No login attempts logged.</p>';
  }

  async function refreshAll() {
    await Promise.all([loadStats(), loadUsers(), loadJobs(), loadErrors(), loadFeedback(), loadLogins()]);
  }

  $('windowSelect').addEventListener('change', loadStats);
  $('feedbackFilter').addEventListener('change', loadFeedback);
  $('jobSearch').addEventListener('input', debounce(loadJobs, 300));
  $('statusFilter').addEventListener('change', loadJobs);
  $('formatFilter').addEventListener('change', loadJobs);

  $('purgeBtn').addEventListener('click', async () => {
    $('purgeBtn').disabled = true;
    try {
      await fetch('/admin/api/jobs/purge', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'X-CSRF-Token': csrf },
      });
      await refreshAll();
    } finally {
      $('purgeBtn').disabled = false;
    }
  });

  function debounce(fn, ms) {
    let t;
    return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
  }

  const h = new Date().getHours();
  $('adGreeting').textContent = (h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening') + ', admin';
  refreshAll();
})();
