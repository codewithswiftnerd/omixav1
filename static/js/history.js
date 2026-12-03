// History page: the saved sessions from /api/sessions/, searchable and sortable in the browser.
(async function () {
  const { esc, api, fmtDate } = Omixa;
  const $ = id => document.getElementById(id);
  const m = await Omixa.me();
  if (!m.user) { Omixa.goLogin(); return; }
  if (!m.user.is_pro) {
    $('hList').innerHTML = '<div class="empty-mini"><p>History and reports come with Omixa Pro. Every file you clean is saved with its scores and a PDF report, never your rows.</p><a class="btn btn-primary btn-sm" href="/pricing">See Omixa Pro</a></div>';
    return;
  }
  const r = await api('/api/sessions/');
  const all = (r.ok && r.json.sessions) || [];
  if (!all.length) {
    $('hList').innerHTML = '<div class="empty-mini"><p>Nothing yet. Files you clean while signed in appear here.</p><a class="btn btn-primary btn-sm" href="/clean">Clean a file</a></div>';
    return;
  }
  $('hFilters').classList.remove('hidden');
  const cls = s => s >= 85 ? 'badge-success' : s >= 60 ? 'badge-warning' : 'badge-danger';
  function render() {
    const q = $('hSearch').value.trim().toLowerCase();
    let list = all.filter(s => !q || String(s.dataset_name || '').toLowerCase().includes(q));
    if ($('hSort').value === 'low') list = list.slice().sort((a, b) => (a.score_after || 0) - (b.score_after || 0));
    $('hList').innerHTML = list.length ? `<ul class="list">${list.map(s => `<li>
        <div class="grow"><a href="/sessions/${esc(s.id)}">${esc(s.dataset_name)}</a>
          <span>${fmtDate(s.created_at)}${s.profile_name ? ' · checked against ' + esc(s.profile_name) + (s.compliance != null ? ' (' + esc(s.compliance) + '%)' : '') : ''}${s.issue_count != null ? ' · ' + esc(s.issue_count) + ' to check' : ''}</span></div>
        <span class="score-pair"><span class="from">${esc(s.score_before)}</span> → <span class="badge ${cls(s.score_after)}">${esc(s.score_after)}</span></span>
        <a class="btn btn-secondary btn-sm" href="/sessions/${esc(s.id)}">Open report</a></li>`).join('')}</ul>`
      : '<p class="empty-mini">No file matches that search.</p>';
  }
  $('hSearch').addEventListener('input', render);
  $('hSort').addEventListener('change', render);
  render();
})();
