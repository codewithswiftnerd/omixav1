// My university (Omixa Institutions). What you see depends on your role; the server checks every action.
(function () {
  const root = document.getElementById('inRoot');
  const esc = Omixa.esc;
  const num = (n) => (n == null ? '–' : Number(n).toLocaleString());
  const day = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' }) : '–';
  let D = null, M = null, tab = 'overview';

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return el;
  }
  const can = (p) => (D.permissions || []).includes(p);

  // ---- dialog
  const dlg = document.getElementById('inDialog');
  function ask(title, body, ok, onOk) {
    document.getElementById('inDialogTitle').textContent = title;
    document.getElementById('inDialogBody').replaceChildren(...body.filter(Boolean));
    const err = document.getElementById('inDialogErr'); err.hidden = true;
    const okBtn = document.getElementById('inDialogOk'); okBtn.textContent = ok; okBtn.disabled = false;
    document.getElementById('inDialogForm').onsubmit = async (e) => {
      e.preventDefault(); okBtn.disabled = true;
      try { await onOk(); dlg.close(); } catch (ex) { err.textContent = ex.message; err.hidden = false; okBtn.disabled = false; }
    };
    document.getElementById('inDialogCancel').onclick = () => dlg.close();
    dlg.showModal();
  }
  async function call(path, body) {
    const r = await Omixa.api(path, { method: 'POST', body: body || {} });
    if (!r.ok) throw new Error(r.json.error || 'That didn’t work. Try again.');
    return r.json;
  }

  async function load() {
    const r = await Omixa.api('/api/institution/');
    if (r.status === 401) { Omixa.goLogin(); return; }
    D = r.json;
    if (!D.member) return renderNone();
    if (!can('inst.view')) return renderMine();
    const m = await Omixa.api(`/api/institution/${D.institution.id}/members`);
    M = m.ok ? m.json : { members: [], units: [], roles: D.roles };
    render();
  }

  function renderNone() {
    root.replaceChildren(h('div', { class: 'qn-head' }, h('div', {}, h('h1', {}, 'My university'),
      h('p', { class: 'qn-sub', text: 'You’re not part of a university on Omixa yet.' }))),
      h('section', { class: 'in-card' }, h('p', {}, 'If your university uses Omixa, ask your lecturer or your institution admin for an invite link. Joining gives you Omixa Pro while your university’s plan runs.'),
        h('p', { class: 'in-muted' }, 'Universities interested in a pilot can write to omixa.team@gmail.com.')));
  }

  function statusLine() {
    const i = D.institution;
    const what = i.status === 'pilot' ? 'Pilot' : i.status === 'active' ? 'Active' : i.status === 'suspended' ? 'Paused' : 'Ended';
    return h('span', { class: 'in-pill is-' + i.status }, `${what}${D.paid_up ? ' until ' + day(i.until) : ''}`);
  }

  function renderMine() {
    const m = D.member;
    root.replaceChildren(h('div', { class: 'qn-head' }, h('div', {}, h('h1', {}, D.institution.name), h('p', { class: 'qn-sub' }, statusLine()))),
      h('section', { class: 'in-card in-facts' },
        fact('Your role', m.role_label), fact('Department', m.unit || 'Not set yet'), fact('Supervisor', m.supervisor || 'Not assigned yet'),
        fact('Omixa Pro', m.seat ? 'Yes, through your university' : 'Not yet: all seats are in use. Your institution admin can give you one.')),
      h('section', { class: 'in-card' }, h('p', { class: 'in-muted' }, 'Your university sees your name, email, role and how much you use Omixa (numbers only). Your questionnaires, responses and files stay private to you, and stay yours if you leave.'),
        h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => ask('Leave this university?', [h('p', {}, 'You keep your account and everything in it. If you had Pro through the university, you go back to Free.')], 'Leave',
          async () => { await call(`/api/institution/${D.institution.id}/members/${encodeURIComponent(D.me)}/remove`); location.reload(); }) }, 'Leave')));
  }
  const fact = (k, v) => h('div', {}, h('span', { text: k }), h('b', { text: v }));

  function render() {
    const tabs = [['overview', 'Overview'], ['people', `People (${num(M.members.length)})`]];
    if (can('units.manage')) tabs.push(['units', 'Faculties and departments']);
    if (can('invites.create')) tabs.push(['invites', 'Invite links']);
    root.replaceChildren(
      h('div', { class: 'qn-head' }, h('div', {}, h('h1', {}, D.institution.name),
        h('p', { class: 'qn-sub' }, statusLine(), ` · You’re ${D.member.role_label.toLowerCase()}${D.member.unit ? ', ' + D.member.unit : ''}`))),
      h('nav', { class: 'qe-tabs in-tabs', role: 'tablist' }, tabs.map(([k, label]) => h('button', { type: 'button', role: 'tab', class: 'qe-tab' + (tab === k ? ' is-on' : ''), 'aria-selected': tab === k ? 'true' : 'false',
        onclick: () => { tab = k; render(); } }, label))),
      h('div', { id: 'inBody' }));
    ({ overview, people, units, invites })[tab]();
  }

  function overview() {
    const body = document.getElementById('inBody');
    const t = D.totals;
    const tiles = [['People', D.people], ['Seats in use', `${num(D.seats_used)} of ${num(D.institution.seats)}`]];
    if (t) tiles.push(['Active this month', D.active_this_month], ['Responses this month', t.responses_this_month], ['Cleans this month', t.cleans_this_month], ['Questionnaires', t.questionnaires], ['Research projects', t.research_projects]);
    body.append(h('div', { class: 'in-tiles' }, tiles.map(([k, v]) => h('div', { class: 'in-tile' }, h('span', { text: k }), h('b', { text: typeof v === 'number' ? num(v) : v })))));
    if (D.by_unit) {
      body.append(h('section', { class: 'in-card' }, h('h2', {}, 'By department'),
        D.by_unit.length ? h('div', { class: 'in-table-wrap' }, h('table', { class: 'in-table' },
          h('thead', {}, h('tr', {}, h('th', {}, 'Department'), h('th', {}, 'People'), h('th', {}, 'Responses this month'), h('th', {}, 'Cleans this month'))),
          h('tbody', {}, D.by_unit.map((u) => h('tr', {}, h('td', { text: u.unit }), h('td', { text: num(u.people) }), h('td', { text: num(u.responses_this_month) }), h('td', { text: num(u.cleans_this_month) })))))) : h('p', { class: 'in-muted' }, 'Nobody yet.')));
    }
    body.append(h('p', { class: 'in-muted in-privacy' }, 'Numbers only. Omixa never shows a university anyone’s questionnaires, responses or files.'));
  }

  function people() {
    const body = document.getElementById('inBody');
    const unitName = Object.fromEntries(M.units.map((u) => [u.id, u.name]));
    const nameOf = Object.fromEntries(M.members.map((p) => [p.uid, p.name || p.email]));
    const supervisors = M.members.filter((p) => p.role === 'supervisor' || p.role === 'lecturer');
    const usage = D.usage || {};
    const rows = M.members.map((p) => h('tr', {},
      h('td', {}, p.name || '(no name)', h('small', { text: p.email })),
      h('td', { text: M.roles[p.role] }),
      h('td', { text: unitName[p.unit] || '–' }),
      h('td', { text: p.supervisor ? nameOf[p.supervisor] || '–' : '–' }),
      h('td', {}, h('span', { class: 'in-pill ' + (p.seat ? 'is-active' : 'is-none'), text: p.seat ? 'Pro seat' : 'No seat' })),
      D.usage ? h('td', { class: 'in-num', text: usage[p.uid] ? `${num(usage[p.uid].responses_this_month)} / ${num(usage[p.uid].cleans_this_month)}` : '–' }) : null,
      h('td', {}, (can('members.manage') || can('members.assign')) && p.uid !== D.me ? h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => editPerson(p, supervisors) }, 'Change') : null)));
    body.append(h('section', { class: 'in-card' }, rows.length ? h('div', { class: 'in-table-wrap' }, h('table', { class: 'in-table' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Person'), h('th', {}, 'Role'), h('th', {}, 'Department'), h('th', {}, 'Supervisor'), h('th', {}, 'Pro'), D.usage ? h('th', {}, 'Responses / cleans this month') : null, h('th', {}, ''))),
      h('tbody', {}, rows))) : h('p', { class: 'in-muted' }, 'Nobody to show yet.')));
  }

  function editPerson(p, supervisors) {
    const fields = [], body = {};
    const admin = can('members.manage');
    let role, unit, seat;
    if (admin) {
      role = h('select', { class: 'qe-input' }, Object.entries(M.roles).map(([k, v]) => h('option', { value: k, selected: k === p.role }, v)));
      unit = h('select', { class: 'qe-input' }, h('option', { value: '' }, 'No department'), M.units.filter((u) => u.kind === 'department').map((u) => h('option', { value: u.id, selected: u.id === p.unit }, u.name)));
      seat = h('input', { type: 'checkbox', checked: !!p.seat });
      fields.push(h('label', { class: 'in-field' }, 'Role', role), h('label', { class: 'in-field' }, 'Department', unit), h('label', { class: 'in-check' }, seat, 'Give Omixa Pro (uses a seat)'));
    }
    const sup = h('select', { class: 'qe-input' }, h('option', { value: '' }, 'No supervisor'), supervisors.filter((s) => s.uid !== p.uid).map((s) => h('option', { value: s.uid, selected: s.uid === p.supervisor }, s.name || s.email)));
    fields.push(h('label', { class: 'in-field' }, 'Supervisor', sup));
    const remove = admin ? h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm in-danger', type: 'button', onclick: async () => {
      if (!await Omixa.confirm(`${p.email} leaves ${D.institution.name}. They keep their account and their work.`, { title: 'Remove this person?', confirmLabel: 'Remove' })) return;
      try { await call(`/api/institution/${D.institution.id}/members/${encodeURIComponent(p.uid)}/remove`); dlg.close(); load(); } catch (ex) { Omixa.toast(ex.message, { type: 'error' }); }
    } }, 'Remove from university') : null;
    ask(p.name || p.email, [...fields, remove], 'Save', async () => {
      const base = `/api/institution/${D.institution.id}/members/${encodeURIComponent(p.uid)}`;
      if (admin && role.value !== p.role) await call(base, { role: role.value });
      if (admin && (unit.value || null) !== (p.unit || null)) await call(base, { unit: unit.value || null });
      if (admin && seat.checked !== !!p.seat) await call(base, { seat: seat.checked });
      if ((sup.value || null) !== (p.supervisor || null)) await call(base, { supervisor: sup.value || null });
      load();
    });
  }

  function units() {
    const body = document.getElementById('inBody');
    const fac = M.units.filter((u) => u.kind === 'faculty');
    const name = h('input', { class: 'qe-input', type: 'text', maxlength: 100, placeholder: 'For example: Faculty of Basic Medical Sciences' });
    const parent = h('select', { class: 'qe-input' }, h('option', { value: '' }, 'It’s a faculty'), fac.map((f) => h('option', { value: f.id }, `A department in ${f.name}`)));
    const msg = h('p', { class: 'in-err', hidden: true });
    body.append(h('section', { class: 'in-card' }, h('h2', {}, 'Add a faculty or department'),
      h('form', { class: 'in-row', onsubmit: async (e) => { e.preventDefault(); msg.hidden = true;
        try { await call(`/api/institution/${D.institution.id}/units`, { kind: parent.value ? 'department' : 'faculty', name: name.value, parent: parent.value || null }); await reloadMembers(); }
        catch (ex) { msg.textContent = ex.message; msg.hidden = false; } } }, name, parent, h('button', { class: 'kz-btn', type: 'submit' }, 'Add')), msg));
    body.append(h('section', { class: 'in-card' }, fac.length ? fac.map((f) => h('div', { class: 'in-unit' },
      h('div', { class: 'in-unit-head' }, h('b', { text: f.name }), delBtn(f)),
      h('ul', {}, M.units.filter((u) => u.parent === f.id).map((d) => h('li', {}, h('span', { text: d.name }), h('small', { text: `${num(M.members.filter((m) => m.unit === d.id).length)} people` }), delBtn(d)))))) : h('p', { class: 'in-muted' }, 'Add your first faculty, then its departments.')));
  }
  const delBtn = (u) => h('button', { class: 'in-link', type: 'button', onclick: async () => { try { await call(`/api/institution/${D.institution.id}/units/${u.id}/remove`); await reloadMembers(); } catch (ex) { Omixa.toast(ex.message, { type: 'error' }); } } }, 'Remove');
  async function reloadMembers() { const m = await Omixa.api(`/api/institution/${D.institution.id}/members`); if (m.ok) M = m.json; render(); }

  async function invites() {
    const body = document.getElementById('inBody');
    const lecturer = D.member.role === 'lecturer';
    const role = h('select', { class: 'qe-input' }, Object.entries(M.roles).filter(([k]) => !lecturer || k === 'student').map(([k, v]) => h('option', { value: k, selected: k === 'student' }, v)));
    const unit = h('select', { class: 'qe-input', disabled: lecturer }, h('option', { value: '' }, lecturer ? 'Your department' : 'No department'), M.units.filter((u) => u.kind === 'department').map((u) => h('option', { value: u.id }, u.name)));
    const uses = h('input', { class: 'qe-input in-small', type: 'number', min: 1, max: 5000, value: 200, 'aria-label': 'How many people can use it' });
    const msg = h('p', { class: 'in-err', hidden: true });
    const list = h('div', {}, h('p', { class: 'in-muted' }, 'Loading…'));
    body.append(h('section', { class: 'in-card' }, h('h2', {}, 'Make an invite link'),
      h('p', { class: 'in-muted' }, 'Share it in your class WhatsApp group or by email. People sign in with their own account and join with the role you choose. Links last 30 days.'),
      h('form', { class: 'in-row', onsubmit: async (e) => { e.preventDefault(); msg.hidden = true;
        try { const r = await call(`/api/institution/${D.institution.id}/invites`, { role: role.value, unit: unit.value || null, uses: parseInt(uses.value, 10) }); copy(r.invite.link); render(); }
        catch (ex) { msg.textContent = ex.message; msg.hidden = false; } } },
        h('label', { class: 'in-field' }, 'Role', role), h('label', { class: 'in-field' }, 'Department', unit), h('label', { class: 'in-field' }, 'People', uses), h('button', { class: 'kz-btn', type: 'submit' }, 'Make link')), msg),
      h('section', { class: 'in-card' }, h('h2', {}, 'Links in use'), list));
    const r = await Omixa.api(`/api/institution/${D.institution.id}/invites`);
    const unitName = Object.fromEntries(M.units.map((u) => [u.id, u.name]));
    list.replaceChildren(r.ok && r.json.invites.length ? h('ul', { class: 'in-invites' }, r.json.invites.map((i) => h('li', {},
      h('div', {}, h('b', { text: `${M.roles[i.role]}${i.unit ? ', ' + unitName[i.unit] : ''}` }), h('small', { text: `${num(i.uses_left)} places left · until ${day(i.expires_at)}` }), h('code', { text: i.link })),
      h('span', { class: 'in-inline' }, h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => copy(i.link) }, 'Copy'),
        h('button', { class: 'in-link', type: 'button', onclick: async () => { await call(`/api/institution/${D.institution.id}/invites/${i.code}/revoke`); render(); } }, 'Cancel'))))) : h('p', { class: 'in-muted' }, 'No links yet.'));
  }
  function copy(text) {
    (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(() => toast('Link copied.')).catch(() => prompt('Copy this link:', text));
  }
  function toast(t) { const el = h('div', { class: 'in-toast', role: 'status', text: t }); document.body.append(el); setTimeout(() => el.remove(), 2200); }

  load().catch(() => { root.replaceChildren(h('p', { class: 'in-err', text: 'Could not load. Reload the page to try again.' })); });
})();
