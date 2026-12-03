// Quality standards: list, duplicate and delete saved profiles (/api/profiles/).
(async function () {
  const { esc, api, fmtDay } = Omixa;
  const $ = id => document.getElementById(id);
  const m = await Omixa.me();
  if (!m.user) { Omixa.goLogin(); return; }
  if (!m.user.is_pro) {
    $('pList').innerHTML = '<div class="empty-mini"><p>Quality standards come with Omixa Pro.</p><a class="btn btn-primary btn-sm" href="/pricing">See Omixa Pro</a></div>';
    return;
  }
  $('newProfileBtn').classList.remove('hidden');
  async function load() {
    const r = await api('/api/profiles/');
    const list = (r.ok && r.json.profiles) || [];
    $('pList').innerHTML = list.length ? `<ul class="list">${list.map(p => `<li>
        <div class="grow"><a href="/profiles/${esc(p.id)}">${esc(p.name)}</a><span>${esc(p.description || 'No description')} · updated ${fmtDay(p.updated_at)}</span></div>
        <a class="btn btn-secondary btn-sm" href="/profiles/${esc(p.id)}">Edit</a>
        <button class="btn btn-quiet btn-sm" data-dup="${esc(p.id)}" type="button">Duplicate</button>
        <button class="btn btn-quiet btn-sm" data-del="${esc(p.id)}" data-name="${esc(p.name)}" type="button">Delete</button></li>`).join('')}</ul>`
      : '<div class="empty-mini"><p>No standards yet. A standard lists the columns and values a dataset must have.</p><a class="btn btn-primary btn-sm" href="/profiles/new">Create your first standard</a></div>';
  }
  $('pList').addEventListener('click', async e => {
    const d = e.target.closest('[data-dup]'), x = e.target.closest('[data-del]');
    if (d) { d.setAttribute('aria-busy', 'true'); await api('/api/profiles/' + d.dataset.dup + '/duplicate', { method: 'POST', body: {} }); Omixa.toast('Copy created.', { type: 'success' }); load(); }
    if (x) {
      const ok = await Omixa.confirm('Delete “' + x.dataset.name + '”? Reports that already used it are kept.', { title: 'Delete standard', confirmLabel: 'Delete' });
      if (ok) { await api('/api/profiles/' + x.dataset.del, { method: 'DELETE' }); Omixa.toast('Standard deleted.', { type: 'success' }); load(); }
    }
  });
  load();
})();
