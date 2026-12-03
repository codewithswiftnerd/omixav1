// Live cleaning: connect Google Forms (responses sheet) / KoboToolbox, see each form's health, clean now or automatically.
(async function () {
  const { esc, api } = Omixa;
  const $ = id => document.getElementById(id);
  const msg = (text, kind) => { const m = $('cxMsg'); m.className = 'alert alert-' + (kind || 'info'); m.textContent = text; };
  let state = null, recipes = [];

  const params = new URLSearchParams(location.search);
  if (params.get('connected') === 'google') msg('Google is connected. Now choose your form’s responses sheet.', 'success');
  if (params.get('error') === 'google') msg('Google connection didn’t finish. Please try again.', 'error');

  const ago = ts => {
    if (!ts) return 'never';
    const s = Math.round(Date.now() / 1000 - ts);
    if (s < 60) return 'just now';
    if (s < 3600) return Math.round(s / 60) + ' min ago';
    if (s < 86400) return Math.round(s / 3600) + ' h ago';
    return new Date(ts * 1000).toLocaleDateString();
  };
  const tone = n => n == null ? 'unknown' : n >= 85 ? 'good' : n >= 70 ? 'almost' : n >= 50 ? 'work' : 'poor';

  function card(c) {
    const src = c.provider === 'google' ? 'Google Form' : 'KoboToolbox';
    const left = (c.left || []).length;
    const fixed = (c.fixed || []).slice(0, 3).map(t => `<li>${esc(t)}</li>`).join('');
    const recOpts = ['<option value="">Omixa’s standard cleaning</option>'].concat(recipes.map(r =>
      `<option value="${esc(r.id)}" ${c.recipe_id === r.id ? 'selected' : ''}>Recipe: ${esc(r.name)}</option>`)).join('');
    return `<article class="cx-card" data-id="${esc(c.id)}">
      <header>
        <span class="cx-src cx-src-${esc(c.provider)}">${esc(src)}</span>
        <h3>${esc(c.name)}</h3>
        <span class="cx-when">Cleaned ${esc(ago(c.last_sync_at))}</span>
      </header>
      ${c.status === 'error' ? `<div class="sx-warn"><strong>Couldn’t clean</strong><p>${esc(c.error)}</p></div>` : ''}
      <div class="cx-stats">
        <div class="cx-health cx-${tone(c.score_after)}"><b>${c.score_after ?? '–'}</b><span>Data health</span></div>
        <div><b>${esc(c.rows ?? 0)}</b><span>Responses</span></div>
        <div><b class="cx-new">${c.new_rows ? '+' + esc(c.new_rows) : '0'}</b><span>New last clean</span></div>
        <div><b>${esc(c.fixed_total ?? 0)}</b><span>Fixes</span></div>
        <div><b class="${left ? 'cx-attn' : ''}">${left}</b><span>Need you</span></div>
      </div>
      ${fixed ? `<ul class="cx-fixed">${fixed}</ul>` : ''}
      <div class="cx-controls">
        <label class="cx-toggle"><input type="checkbox" data-k="auto" ${c.auto ? 'checked' : ''}><span>Auto-clean every ${esc(state.sync_minutes)} min</span></label>
        <label class="cx-toggle"><input type="checkbox" data-k="email_summary" ${c.email_summary ? 'checked' : ''}><span>Email me a summary</span></label>
        <select data-k="recipe_id" aria-label="How to clean">${recOpts}</select>
      </div>
      <div class="cx-actions">
        <button type="button" class="kz-btn kz-btn-sm" data-act="sync">Clean now</button>
        ${c.open_url ? `<a class="kz-btn kz-btn-soft kz-btn-sm" href="${esc(c.open_url)}" target="_blank" rel="noopener">Open clean tab</a>` : ''}
        ${c.download_url ? `<a class="kz-btn kz-btn-soft kz-btn-sm" href="${esc(c.download_url)}">Download clean copy</a>` : ''}
        ${state.google.demo && c.provider === 'google' ? '<button type="button" class="kz-btn kz-btn-ghost kz-btn-sm" data-act="demo">Simulate 5 new responses</button>' : ''}
        <button type="button" class="link-btn cx-remove" data-act="remove">Disconnect</button>
      </div>
    </article>`;
  }

  function render() {
    const g = state.google, k = state.kobo;
    document.querySelector('[data-g-status]').textContent = g.connected
      ? (g.demo ? 'Practice Google account connected' : `Connected as ${g.email || 'your Google account'}`)
      : g.configured ? 'Not connected' : 'Not set up on this server yet';
    $('gConnect').classList.toggle('hidden', g.connected);
    $('gConnect').disabled = !g.configured && !g.demo;
    $('gPick').classList.toggle('hidden', !g.connected);
    document.querySelector('[data-k-status]').textContent = k.connected ? (k.server === 'demo' ? 'Practice Kobo account connected' : `Connected to ${k.server}`) : 'Not connected';
    $('kForm').classList.toggle('hidden', k.connected);
    $('kDemo').classList.toggle('hidden', !k.demo_available);
    $('cxEmpty').classList.toggle('hidden', state.connections.length > 0);
    $('syncAll').classList.toggle('hidden', state.connections.length < 2);
    $('cxCards').innerHTML = state.connections.map(card).join('');
    if (k.connected) loadKoboForms();
  }

  async function load() {
    const r = await api('/api/connect/status');
    if (r.status === 401) { Omixa.goLogin(); return; }
    if (r.status === 402) {
      document.querySelectorAll('.cx-accounts,.cx-list').forEach(e => e.classList.add('hidden'));
      $('cxLocked').classList.remove('hidden');
      return;
    }
    state = r.json;
    const rr = await api('/api/recipes/');
    recipes = (rr.ok && rr.json.recipes) || [];
    render();
  }

  async function loadKoboForms() {
    const box = $('kForms');
    const r = await api('/api/connect/kobo/forms');
    if (!r.ok) { box.classList.remove('hidden'); box.innerHTML = `<p class="hint">${esc(r.json.error || 'Couldn’t list forms')}</p>`; return; }
    const connected = new Set(state.connections.filter(c => c.provider === 'kobo').map(c => c.source_id));
    box.classList.remove('hidden');
    box.innerHTML = r.json.forms.map(f => `<div class="cx-kf"><span>${esc(f.name)}</span>${connected.has(f.id)
      ? '<em>Connected</em>' : `<button type="button" class="kz-btn kz-btn-sm" data-kform="${esc(f.id)}">Connect</button>`}</div>`).join('');
  }

  // ---- Google
  $('gConnect').addEventListener('click', () => { location.href = '/api/connect/google/start'; });
  $('gPick').addEventListener('click', async () => {
    const r = await api('/api/connect/google/picker');
    if (!r.ok) { msg(r.json.error || 'Couldn’t open the picker.', 'error'); return; }
    if (r.json.demo) {
      $('demoFiles').innerHTML = r.json.files.map(f => `<button type="button" class="cx-file" data-sid="${esc(f.id)}">
        <span class="cx-sheet-ico" aria-hidden="true"></span><span>${esc(f.name)}</span></button>`).join('');
      $('demoPicker').classList.remove('hidden');
      return;
    }
    openGooglePicker(r.json);
  });
  $('demoClose').addEventListener('click', () => $('demoPicker').classList.add('hidden'));
  $('demoFiles').addEventListener('click', e => {
    const b = e.target.closest('[data-sid]');
    if (!b) return;
    $('demoPicker').classList.add('hidden');
    connectSheet(b.dataset.sid);
  });

  function openGooglePicker(cfg) {
    const s = document.createElement('script');
    s.src = 'https://apis.google.com/js/api.js';
    s.onload = () => gapi.load('picker', () => {
      const view = new google.picker.DocsView(google.picker.ViewId.SPREADSHEETS).setMode(google.picker.DocsViewMode.LIST);
      new google.picker.PickerBuilder().addView(view).setOAuthToken(cfg.access_token).setDeveloperKey(cfg.api_key)
        .setAppId(cfg.app_id).setTitle('Choose your form’s responses sheet')
        .setCallback(d => { if (d.action === google.picker.Action.PICKED) connectSheet(d.docs[0].id); }).build().setVisible(true);
    });
    document.head.appendChild(s);
  }

  async function connectSheet(sid) {
    msg('Connecting and cleaning your responses…');
    const r = await api('/api/connect/google/sheets', { method: 'POST', body: { spreadsheet_id: sid } });
    if (!r.ok) { msg(r.json.error || 'Couldn’t connect that sheet.', 'error'); return; }
    msg(`Connected “${r.json.connection.name}”. A clean copy is now in the “Omixa - Clean” tab.`, 'success');
    await load();
  }

  // ---- Kobo
  $('kForm').addEventListener('submit', async e => {
    e.preventDefault();
    const r = await api('/api/connect/kobo', { method: 'POST', body: { server: $('kServer').value, token: $('kToken').value } });
    if (!r.ok) { msg(r.json.error, 'error'); return; }
    msg('KoboToolbox connected. Choose a form below.', 'success');
    await load();
  });
  $('kDemo').addEventListener('click', async () => {
    await api('/api/connect/kobo', { method: 'POST', body: { demo: true } });
    await load();
  });
  $('kForms').addEventListener('click', async e => {
    const b = e.target.closest('[data-kform]');
    if (!b) return;
    b.disabled = true; b.textContent = 'Cleaning…';
    const r = await api('/api/connect/kobo/forms', { method: 'POST', body: { form_id: b.dataset.kform } });
    if (!r.ok) msg(r.json.error, 'error'); else msg(`Connected “${r.json.connection.name}” and cleaned it.`, 'success');
    await load();
  });

  // ---- cards
  $('cxCards').addEventListener('click', async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const id = b.closest('[data-id]').dataset.id;
    if (b.dataset.act === 'sync') {
      b.disabled = true; b.setAttribute('aria-busy', 'true'); b.textContent = 'Cleaning…';
      await api(`/api/connect/${id}/sync`, { method: 'POST', body: {} });
      await load();
    } else if (b.dataset.act === 'demo') {
      const r = await api(`/api/connect/demo/${id}/responses`, { method: 'POST', body: { n: 5 } });
      msg(r.json.added ? `${r.json.added} new people just filled in the form. Press “Clean now” (or wait for auto-clean).` : 'No more practice responses left.', 'info');
    } else if (b.dataset.act === 'remove') {
      const ok = Omixa.confirm ? await Omixa.confirm('Disconnect this form? Your form and sheet stay exactly as they are.', { title: 'Disconnect', confirmLabel: 'Disconnect' }) : confirm('Disconnect this form?');
      if (!ok) return;
      await api(`/api/connect/${id}`, { method: 'DELETE' });
      await load();
    }
  });
  $('cxCards').addEventListener('change', async e => {
    const el = e.target.closest('[data-k]');
    if (!el) return;
    const id = el.closest('[data-id]').dataset.id;
    const body = {}; body[el.dataset.k] = el.type === 'checkbox' ? el.checked : (el.value || null);
    await api(`/api/connect/${id}`, { method: 'PATCH', body });
  });
  $('syncAll').addEventListener('click', async () => {
    const b = $('syncAll'); b.disabled = true; b.textContent = 'Cleaning all…';
    const r = await api('/api/connect/sync-all', { method: 'POST', body: {} });
    msg(`Cleaned ${r.json.synced} form${r.json.synced === 1 ? '' : 's'}.`, 'success');
    b.disabled = false; b.textContent = 'Clean all now';
    await load();
  });

  await load();
})();
