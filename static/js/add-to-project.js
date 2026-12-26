// One window for "Add to a research project", used by the cleaner, questionnaires and connected forms.
// Omixa.addToProject({ from: { job } | { questionnaire } | { connection }, title })
window.Omixa = window.Omixa || {};
Omixa.addToProject = async function ({ from, title }) {
  const el = (tag, attrs, ...kids) => {
    const n = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => { if (v == null || v === false) return; if (k === 'text') n.textContent = v; else if (k.startsWith('on')) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v === true ? '' : v); });
    kids.flat().forEach((c) => { if (c) n.append(c); });
    return n;
  };
  const call = async (path, body) => {
    const r = await fetch(path, { credentials: 'include', ...(body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) });
    const j = await r.json().catch(() => ({}));
    if (r.status === 401) { location.href = '/login?next=' + encodeURIComponent('/research'); return new Promise(() => {}); }
    if (!r.ok) { const e = new Error(j.error || 'That didn’t work. Try again.'); e.upgrade = j.upgrade_required; throw e; }
    return j;
  };
  const q = new URLSearchParams({ for: '1' }); ['questionnaire', 'connection'].forEach((k) => { if (from[k]) q.set(k, from[k]); });
  let list;
  try { list = (await call('/api/research/?' + q)).projects; } catch (e) { Omixa.toast(e.message, { type: 'error' }); return; }
  let want = null; try { want = sessionStorage.getItem('omx-clean-for'); } catch (e) { /* private window */ }

  const dlg = el('dialog', { class: 'm-dialog atp', 'aria-labelledby': 'atpTitle' }), err = el('p', { class: 'atp-err', role: 'alert', hidden: true }), note = el('div', { class: 'atp-note' });
  const name = el('input', { type: 'text', maxlength: 160, value: title || '', id: 'atpName', placeholder: 'Your research topic' });
  const newBox = el('label', { class: 'atp-new' }, 'Project title', name);
  const pick = (id) => el('input', { type: 'radio', name: 'atp', value: id, onchange: draw });
  const rows = list.map((p) => el('label', { class: 'atp-row' }, pick(p.id), el('span', {}, el('b', { text: p.title }), p.has ? el('small', { text: 'Already has these responses' }) : null)));
  const fresh = el('label', { class: 'atp-row' }, pick('__new'), el('span', {}, el('b', { text: 'Start a new project' })));
  const ok = el('button', { class: 'btn btn-primary', type: 'submit' }), again = el('button', { class: 'btn btn-secondary', type: 'button', hidden: true, onclick: () => add() }, 'Add a separate copy');
  const chosen = () => (dlg.querySelector('input[name=atp]:checked') || {}).value;
  const hit = () => list.find((p) => p.id === chosen());
  function draw() {
    const p = hit(), has = p && p.has;
    newBox.hidden = chosen() !== '__new'; again.hidden = !has; err.hidden = true;
    note.textContent = has ? `“${has.name}” in this project has ${Number(has.rows || 0).toLocaleString()} responses. Bring in the new ones to keep one dataset with its history.` : '';
    ok.textContent = has ? 'Bring in the new ones' : 'Add';
  }
  async function add() {
    ok.disabled = again.disabled = true; err.hidden = true;
    try {
      let pid = chosen();
      if (pid === '__new') {
        if (name.value.trim().length < 3) throw new Error('Give your project a title.');
        pid = (await call('/api/research/', { title: name.value })).project.id;
        list.push({ id: pid, title: name.value }); fresh.querySelector('input').value = pid;       // a second try must not make a second project
      }
      await call(`/api/research/${pid}/datasets`, from);
      location.href = `/research/${pid}?tab=data&added=1`;
    } catch (e) { err.textContent = e.message; err.hidden = false; ok.disabled = again.disabled = false; }
  }
  const form = el('form', { onsubmit: (e) => { e.preventDefault(); const p = hit(); if (p && p.has) { location.href = `/research/${p.id}?tab=data&review=${p.has.id}`; return; } add(); } },
    el('div', { class: 'm-dialog-body' }, el('h2', { id: 'atpTitle', text: 'Add to a research project' }), el('div', { class: 'atp-list' }, rows, fresh), newBox, note, err),
    el('div', { class: 'm-dialog-actions' }, el('button', { class: 'btn btn-secondary', type: 'button', onclick: () => dlg.close() }, 'Cancel'), again, ok));
  dlg.append(form); document.body.append(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  const first = [...dlg.querySelectorAll('input[name=atp]')].find((i) => i.value === want) || dlg.querySelector('input[name=atp]');
  first.checked = true; draw(); dlg.showModal();
};
