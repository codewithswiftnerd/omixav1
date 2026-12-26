// One click after cleaning: everything Pro would give you for THIS file (thesis pack, ask your data, certificate,
// codebook + SPSS/Stata, recipes, undo a column). Free users see real previews with the rest locked; Pro users get it all.
window.OmixaPreview = (function () {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const base = () => (window.OMIXA_API_BASE || '').trim().replace(/\/$/, '') || window.location.origin;
  let job = null, data = null, open = false;
  const el = () => document.getElementById('proPreview');
  const P = {
    book: '<path d="M5 4.5h9a3 3 0 0 1 3 3V20H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h9"/>',
    chat: '<path d="M5 5h14a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 17h-8l-4.5 3.5V17H5a1.5 1.5 0 0 1-1.5-1.5v-9A1.5 1.5 0 0 1 5 5z"/>',
    badge: '<circle cx="12" cy="9.5" r="5.5"/><path d="M9 14.5 8 21l4-2 4 2-1-6.5"/>',
    chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    repeat: '<path d="M4 12a8 8 0 0 1 13.7-5.6L20 8.5"/><path d="M20 4v4.5h-4.5"/><path d="M20 12a8 8 0 0 1-13.7 5.6L4 15.5"/><path d="M4 20v-4.5h4.5"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
  };
  const ico = n => `<span class="pv-ico"><svg viewBox="0 0 24 24" aria-hidden="true">${P[n]}</svg></span>`;

  const lock = (label) => `<a class="kz-btn pv-unlock" href="/pricing">${esc(label || 'Unlock with Pro')}</a>`;
  const table = (cols, rows, cls) => `<div class="pv-table ${cls || ''}"><table><thead><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => `<tr>${r.map(v => `<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;

  function thesisCard(t, pro) {
    if (!t.available) return '';
    const f = t.first;
    return `<article class="pv-card pv-wide">
      <header>${ico("book")}<div><h3>Thesis pack</h3><p>${esc(t.tables)} tables and ${esc(t.charts)} charts for your results chapter, ready for Word.</p></div></header>
      <p class="pv-cap">Table ${esc(f.number)}: ${esc(f.title)}</p>
      ${table(f.columns, f.rows.slice(0, 12))}
      ${f.note ? `<p class="pv-note">${esc(f.note)}</p>` : ''}
      <ul class="pv-locked ${pro ? 'is-open' : ''}">${t.locked.map(x => `<li><span>Table ${esc(x.number)}</span>${esc(x.title)}</li>`).join('')}</ul>
      <div class="pv-actions">${pro ? `<a class="kz-btn" href="${base()}/api/pro/${job}/thesis.docx">Download thesis pack (Word)</a>` : lock('Unlock all ' + t.tables + ' tables')}</div>
    </article>`;
  }

  function askCard(a, pro) {
    const chips = (a.suggestions || []).map(q => `<button type="button" class="pv-chip" data-q="${esc(q)}">${esc(q)}</button>`).join('');
    const s = a.sample;
    return `<article class="pv-card">
      <header>${ico("chat")}<div><h3>Ask your data</h3><p>Plain-English questions, exact answers counted from your file.</p></div></header>
      <form class="pv-ask" id="pvAsk"><input id="pvQ" placeholder="How many respondents are from Lagos?" maxlength="300" aria-label="Your question">
        <button class="kz-btn kz-btn-sm" type="submit">Ask</button></form>
      <div class="pv-chips">${chips}</div>
      <div class="pv-answer" id="pvAnswer">${s ? `<p class="pv-q">${esc(s.question)}</p><p class="pv-a">${esc(s.answer)}</p><p class="pv-how">${esc(s.how)}</p>` : ''}</div>
      ${pro ? '' : `<p class="pv-free" id="pvFree">${esc(a.free_left)} free question${a.free_left === 1 ? '' : 's'} left for this file</p>`}
    </article>`;
  }

  function certCard(c, pro) {
    return `<article class="pv-card">
      <header>${ico("badge")}<div><h3>Cleaning certificate</h3><p>Proof for your supervisor or donor, checkable online.</p></div></header>
      <div class="pv-cert">
        <div class="pv-cert-top"><b>Data Cleaning Certificate</b><span>OMX-••••-••••</span></div>
        <div class="pv-cert-scores"><div><small>Before</small><b>${esc(c.score_before ?? '-')}</b></div><div><small>After</small><b>${esc(c.score_after ?? '-')}</b></div><div><small>Rows</small><b>${esc(c.rows_out ?? '-')}</b></div></div>
        <ul>${(c.fixed || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul>
        <p class="pv-fp">Fingerprint ${pro ? 'added when you create it' : '<span class="pv-blur">3f9a c21e 77b0 9d4e</span>'}</p>
      </div>
      <div class="pv-actions">${pro ? '<button type="button" class="kz-btn" id="pvCert">Create certificate (PDF)</button>' : lock()}</div>
    </article>`;
  }

  function exportCard(cb, pro) {
    return `<article class="pv-card">
      <header>${ico("chart")}<div><h3>SPSS, Stata &amp; codebook</h3><p>Every column labelled and coded, ready to analyse. The SPSS file is free.</p></div></header>
      ${table(cb.columns.slice(0, 4), cb.rows.map(r => r.slice(0, 4)), pro ? '' : 'pv-fade')}
      <p class="pv-note">${esc(cb.total)} columns described.</p>
      <div class="pv-actions"><a class="kz-btn kz-btn-sm" href="${base()}/api/pro/${job}/spss.sav">SPSS file (.sav)</a>
        <a class="kz-btn kz-btn-soft kz-btn-sm" href="${base()}/api/pro/${job}/spss.zip">SPSS syntax</a>
        ${pro ? `<a class="kz-btn kz-btn-sm" href="${base()}/api/pro/${job}/export.dta">Stata</a>
        <a class="kz-btn kz-btn-soft kz-btn-sm" href="${base()}/api/pro/${job}/codebook.xlsx">Full codebook</a>` : lock('Stata and the full codebook with Pro')}</div>
    </article>`;
  }

  function moreCard(pro) {
    const rep = window.OmixaTool && OmixaTool.report();
    const cols = rep ? (rep.score_model && rep.score_model.columns || []).map(c => c.column) : [];
    return `<article class="pv-card">
      <header>${ico("repeat")}<div><h3>Clean it the same way again</h3><p>Save today’s choices. Next month’s file is one tap.</p></div></header>
      ${pro ? `<form class="pv-ask" id="pvRecipe"><input id="pvRecipeName" placeholder="e.g. Monthly field survey" maxlength="80" aria-label="Recipe name">
        <button class="kz-btn kz-btn-sm" type="submit">Save recipe</button></form>` : ''}
      <header class="pv-sub">${ico("undo")}<div><h3>Undo one column</h3><p>Put any column back exactly as you uploaded it.</p></div></header>
      ${pro ? `<form class="pv-ask" id="pvUndo"><select id="pvUndoCol" aria-label="Column">${cols.map(c => `<option>${esc(c)}</option>`).join('')}</select>
        <button class="kz-btn kz-btn-soft kz-btn-sm" type="submit">Put back</button></form>` : ''}
      ${pro ? '' : `<div class="pv-actions">${lock()}</div>`}
    </article>`;
  }

  function render() {
    const box = el();
    if (!box || !data) return;
    const pro = data.is_pro;
    if (!open) {
      box.innerHTML = `<div class="pv-spss"><span><b>Analysing in SPSS?</b> Download this cleaned file with labels and codes already set. Free.</span>
        <span class="pv-spss-btns"><a class="kz-btn kz-btn-sm" href="${base()}/api/pro/${job}/spss.sav">SPSS file (.sav)</a>
        <a class="kz-btn kz-btn-soft kz-btn-sm" href="${base()}/api/pro/${job}/spss.zip">SPSS syntax</a>
        <button type="button" class="kz-btn kz-btn-soft kz-btn-sm" id="pvToResearch">Add to a research project</button></span></div>
        <button type="button" class="pv-open" id="pvOpen">
        <span><b>See what Pro gives you for this file</b><em>Chapter 4 tables, ask your data, a certificate, Stata and the full codebook. One tap, no sign-up.</em></span></button>`;
      document.getElementById('pvOpen').addEventListener('click', () => { open = true; render(); box.scrollIntoView({ behavior: 'smooth', block: 'start' }); });
      document.getElementById('pvToResearch').addEventListener('click', toResearch);
      return;
    }
    box.innerHTML = `<div class="pv-head"><p class="kz-eyebrow">${pro ? 'Your Pro toolkit' : 'Pro preview'}</p>
      <h2>${pro ? 'Everything for this file' : 'This is what Pro does with your file'}</h2>
      ${pro ? '' : '<p class="muted">Real results from your data. The rest unlocks with Omixa Pro.</p>'}</div>
      <div class="pv-spss"><span><b>Using this for a research project?</b> Keep the cleaned file there. This page only holds it for 30 minutes.</span>
        <span class="pv-spss-btns"><button type="button" class="kz-btn kz-btn-sm" id="pvToResearch">Add to a research project</button></span></div>
      <div class="pv-grid">${thesisCard(data.thesis, pro)}${askCard(data.ask, pro)}${certCard(data.certificate, pro)}${exportCard(data.codebook, pro)}${moreCard(pro)}</div>
      ${pro ? '' : `<div class="pv-cta"><div><b>Unlock everything for this file</b><span>Unlimited cleaning, thesis packs, certificates, Google Forms.</span></div><a class="kz-btn kz-btn-light kz-btn-lg" href="/pricing">See Pro plans</a></div>`}`;
    wire();
  }

  async function ask(q) {
    const out = document.getElementById('pvAnswer');
    out.innerHTML = '<p class="pv-how">Counting…</p>';
    const r = await fetch(`${base()}/api/pro/${job}/ask`, { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: q }) });
    const j = await r.json();
    if (r.status === 402) { out.innerHTML = `<p class="pv-a">${esc(j.error)}</p><p>${lock()}</p>`; return; }
    out.innerHTML = `<p class="pv-q">${esc(q)}</p><p class="pv-a">${esc(j.answer)}</p>` +
      (j.table ? table(j.table.columns, j.table.rows.slice(0, 8)) : '') + `<p class="pv-how">${esc(j.how || '')}</p>` +
      (j.suggestions ? `<div class="pv-chips">${j.suggestions.map(x => `<button type="button" class="pv-chip" data-q="${esc(x)}">${esc(x)}</button>`).join('')}</div>` : '');
    const fl = document.getElementById('pvFree');
    if (fl && j.free_left != null) fl.textContent = `${j.free_left} free question${j.free_left === 1 ? '' : 's'} left for this file`;
  }

  function wire() {
    document.getElementById('pvToResearch').addEventListener('click', toResearch);
    const f = document.getElementById('pvAsk');
    if (f) f.addEventListener('submit', e => { e.preventDefault(); const q = document.getElementById('pvQ').value.trim(); if (q) ask(q); });
    el().addEventListener('click', e => {
      const c = e.target.closest('.pv-chip');
      if (c) { document.getElementById('pvQ').value = c.dataset.q; ask(c.dataset.q); }
    });
    const cert = document.getElementById('pvCert');
    if (cert) cert.addEventListener('click', async () => {
      cert.disabled = true; cert.textContent = 'Creating…';
      const r = await fetch(`${base()}/api/pro/${job}/certificate`, { method: 'POST', credentials: 'include' });
      if (r.ok) {
        const blob = await r.blob();
        const name = ((r.headers.get('Content-Disposition') || '').match(/filename="?([^"]+)"?/) || [])[1] || 'certificate.pdf';
        const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
        const id = name.replace(/^Omixa_certificate_|\.pdf$/g, '');
        cert.outerHTML = `<p class="pv-note">Certificate ${esc(id)} created. Anyone can check it at <a href="/verify/${esc(id)}" target="_blank">getomixa.com/verify/${esc(id)}</a>.</p>`;
      } else { cert.disabled = false; cert.textContent = 'Create certificate (PDF)'; }
    });
    const rf = document.getElementById('pvRecipe');
    if (rf) rf.addEventListener('submit', async e => {
      e.preventDefault();
      const name = document.getElementById('pvRecipeName').value.trim();
      if (!name) return;
      const rep = window.OmixaTool && OmixaTool.report();
      const r = await Omixa.api('/api/recipes/', { method: 'POST', body: { name, settings: OmixaTool.runBody(),
        columns: rep ? (rep.score_model && rep.score_model.columns || []).map(c => c.column) : [] } });
      rf.outerHTML = `<p class="pv-note">${r.ok ? 'Saved “' + esc(name) + '”. Choose it next time under “Clean the same way as before”, or use it for a Google Form.' : esc(r.json.error)}</p>`;
    });
    const uf = document.getElementById('pvUndo');
    if (uf) uf.addEventListener('submit', async e => {
      e.preventDefault();
      const col = document.getElementById('pvUndoCol').value;
      const btn = uf.querySelector('button'); btn.disabled = true; btn.textContent = 'Putting back…';
      const prev = (OmixaTool.runBody() || {}).leave_as_is || [];
      try { await OmixaTool.rerun({ leave_as_is: Array.from(new Set(prev.concat([col]))) }); }
      catch (err) { btn.disabled = false; btn.textContent = 'Put back'; }
    });
  }

  // Omixa Data -> Omixa Research: keep a copy of this cleaned file in a research project (cleaning jobs are temporary).
  async function toResearch(e) {
    const btn = e.currentTarget;
    const r = await fetch(`${base()}/api/research/`, { credentials: 'include' });
    if (r.status === 401) { location.href = '/login?next=' + encodeURIComponent('/research'); return; }
    const d = await r.json().catch(() => ({ mine: [] }));
    const wrap = btn.parentElement;
    const sel = document.createElement('select');
    sel.className = 'qe-input pv-rs-select';
    sel.innerHTML = (d.mine || []).map((p) => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join('') + '<option value="__new">New project…</option>';
    try { const want = sessionStorage.getItem('omx-clean-for'); if (want && [...sel.options].some((o) => o.value === want)) sel.value = want; } catch (ex) { /* private window */ }
    const go = document.createElement('button');
    go.type = 'button'; go.className = 'kz-btn kz-btn-sm'; go.textContent = 'Add';
    go.addEventListener('click', async () => {
      go.disabled = true;
      let pid = sel.value;
      if (pid === '__new') {
        const t = prompt('Project title', 'My research project');
        if (!t) { go.disabled = false; return; }
        const c = await fetch(`${base()}/api/research/`, { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: t }) });
        const cj = await c.json().catch(() => ({}));
        if (!c.ok) { alert(cj.error || 'Could not create the project.'); go.disabled = false; return; }
        pid = cj.project.id;
      }
      const a = await fetch(`${base()}/api/research/${pid}/datasets`, { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ job }) });
      const aj = await a.json().catch(() => ({}));
      if (!a.ok) { alert(aj.error || 'Could not add it.'); go.disabled = false; return; }
      wrap.innerHTML = `<a class="kz-btn kz-btn-sm" href="/research/${esc(pid)}?tab=data">Added. Open the project</a>`;
    });
    btn.replaceWith(sel, go);
  }

  async function show(jobId, summary, body) {
    job = jobId;
    const box = el();
    if (!box) return;
    try {
      const r = await fetch(`${base()}/api/pro/${jobId}/preview`, { credentials: 'include' });
      if (!r.ok) { box.innerHTML = ''; return; }
      data = await r.json();
      if (data.is_pro) open = true;
      render();
    } catch (e) { box.innerHTML = ''; }
  }
  return { show };
})();
