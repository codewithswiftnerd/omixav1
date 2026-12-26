// My Questionnaires: list, create, duplicate, delete, copy link.
(function () {
  const { esc, api } = Omixa;
  const list = document.getElementById('qnList');
  const usage = document.getElementById('qnUsage');
  const STATUS = { draft: 'Draft', live: 'Live', closed: 'Closed' };
  let data = null;

  function msg(text, kind) {
    const m = document.getElementById('qnMsg');
    m.className = 'alert alert-' + (kind || 'info'); m.textContent = text;
  }
  function ago(ts) {
    if (!ts) return '';
    const d = Date.now() / 1000 - ts;
    if (d < 60) return 'just now';
    if (d < 3600) return Math.floor(d / 60) + ' min ago';
    if (d < 86400) return Math.floor(d / 3600) + ' h ago';
    if (d < 86400 * 7) { const n = Math.floor(d / 86400); return n + (n === 1 ? ' day ago' : ' days ago'); }
    return new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }
  const plural = (n, one, many) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
  const link = (q) => `${location.origin}/f/${q.public_id}`;

  async function load() {
    const r = await api('/api/questionnaires/');
    if (r.status === 401) { Omixa.goLogin(); return; }
    if (!r.ok) { list.innerHTML = `<p class="alert alert-error">${esc(r.json.error || 'Could not load your questionnaires.')}</p>`; return; }
    data = r.json;
    render();
  }

  function render() {
    const qs = data.questionnaires, lim = data.limits;
    const resets = new Date(lim.resets_at * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'long' });
    usage.innerHTML = `<span>${lim.live_now} of ${lim.max_live} live at once</span>
      <span>${(lim.responses_this_month || 0).toLocaleString()} of ${lim.responses_per_month.toLocaleString()} responses this month, resets ${esc(resets)}</span>
      ${lim.is_pro ? '' : '<span>Drafts don’t count. <a href="/pricing">Pro</a> raises these limits.</span>'}`;
    if (!qs.length) {
      list.innerHTML = `<section class="qn-empty">
        <h2>No questionnaires yet</h2>
        <p>Make your first one in a few minutes: add questions, share a link on WhatsApp or by QR code, and watch the answers come in.</p>
        <button type="button" class="kz-btn" data-new>Start a questionnaire</button></section>`;
      return;
    }
    list.innerHTML = qs.map((q) => `
      <article class="qn-item">
        <a class="qn-item-main" href="/questionnaires/${esc(q.id)}">
          <span class="qn-item-title">${esc(q.title || 'Untitled questionnaire')}</span>
          <span class="qn-item-meta">${plural(q.questions, 'question', 'questions')} · ${plural(q.responses, 'response', 'responses')} · edited ${esc(ago(q.updated_at))}</span>
        </a>
        <span class="qn-pill is-${esc(q.status)}">${STATUS[q.status] || esc(q.status)}</span>
        <div class="qn-item-actions">
          ${q.status === 'live' ? `<button type="button" class="qn-link" data-copy="${esc(q.id)}">Copy link</button>` : ''}
          <a class="qn-link" href="/questionnaires/${esc(q.id)}#responses">Responses</a>
          <details class="qn-more"><summary aria-label="More actions for ${esc(q.title)}">More</summary>
            <div class="qn-menu">
              <button type="button" data-dup="${esc(q.id)}">Make a copy</button>
              <button type="button" class="is-danger" data-del="${esc(q.id)}">Delete</button>
            </div></details>
        </div>
      </article>`).join('');
  }

  async function create() {
    const btns = document.querySelectorAll('#qnNew,[data-new]');
    btns.forEach((b) => { b.disabled = true; });
    const r = await api('/api/questionnaires/', { method: 'POST', body: {} });
    btns.forEach((b) => { b.disabled = false; });
    if (r.status === 401) { Omixa.goLogin(); return; }
    if (!r.ok) { msg(r.json.error || 'Could not create a questionnaire.', 'error'); return; }
    location.href = '/questionnaires/' + r.json.questionnaire.id;
  }

  document.getElementById('qnNew').addEventListener('click', create);
  list.addEventListener('click', async (e) => {
    const t = e.target.closest('button');
    if (!t) return;
    if (t.hasAttribute('data-new')) return create();
    const q = data && data.questionnaires.find((x) => x.id === (t.dataset.copy || t.dataset.dup || t.dataset.del));
    if (!q) return;
    if (t.dataset.copy) {
      try { await navigator.clipboard.writeText(link(q)); t.textContent = 'Link copied'; setTimeout(() => { t.textContent = 'Copy link'; }, 1800); }
      catch (err) { window.prompt('Copy this link', link(q)); }
    } else if (t.dataset.dup) {
      const r = await api(`/api/questionnaires/${q.id}/duplicate`, { method: 'POST', body: {} });
      if (!r.ok) msg(r.json.error || 'Could not make a copy.', 'error'); else { msg('Copy made. It starts as a draft with no responses.', 'success'); load(); }
    } else if (t.dataset.del) {
      const extra = q.responses ? `Its ${plural(q.responses, 'response', 'responses')} will be deleted too. ` : '';
      if (!await Omixa.confirm(`${extra}This can’t be undone.`, { title: `Delete “${q.title || 'Untitled'}”?`, confirmLabel: 'Delete' })) return;
      const r = await api(`/api/questionnaires/${q.id}`, { method: 'DELETE' });
      if (!r.ok) msg(r.json.error || 'Could not delete it.', 'error'); else { msg('Deleted.', 'success'); load(); }
    }
  });
  document.addEventListener('click', (e) => {   // close any open "More" menu when tapping elsewhere
    document.querySelectorAll('.qn-more[open]').forEach((d) => { if (!d.contains(e.target)) d.removeAttribute('open'); });
  });
  load();
})();
