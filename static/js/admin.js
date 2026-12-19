/* Omixa admin dashboard. Every number comes from /admin/api/* (real records); every permission is checked again
   on the server, so the hidden buttons here are only a convenience. Text from accounts is always set with
   textContent (never innerHTML). */
(function () {
  'use strict';
  const ME = window.OMX_ADMIN || { sections: [], permissions: [] };
  const can = (p) => ME.role === 'super_admin' || (ME.permissions || []).includes(p);
  const root = document.getElementById('adm');
  const CSRF = root.dataset.csrf;
  const view = document.getElementById('admView');
  const tools = document.getElementById('admTools');
  const title = document.getElementById('admTitle');
  const TZ = new Date().getTimezoneOffset();

  // ---------------------------------------------------------------- helpers
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return el;
  }
  const svg = (tag, attrs) => { const e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); return e; };
  const nf = new Intl.NumberFormat();
  const num = (n) => n == null ? '–' : nf.format(Math.round(n));
  const pct = (n) => n == null ? '–' : `${Math.round(n)}%`;
  function money(v, cur) {
    if (v == null) return '–';
    try { return new Intl.NumberFormat(undefined, { style: 'currency', currency: cur || 'NGN', maximumFractionDigits: 0 }).format(v); }
    catch (e) { return `${cur || ''} ${nf.format(Math.round(v))}`; }
  }
  function when(ts) {
    if (!ts) return '–';
    const d = (Date.now() / 1000) - ts;
    if (d < 60) return 'just now';
    if (d < 3600) return `${Math.floor(d / 60)} min ago`;
    if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
    if (d < 86400 * 7) return `${Math.floor(d / 86400)} days ago`;
    return new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }
  const date = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '–';
  const bytes = (b) => b == null ? '–' : b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} KB` : `${(b / 1048576).toFixed(1)} MB`;
  const PLAN = { free: 'Free', pro_monthly: 'Pro monthly', pro_annual: 'Pro yearly', pro_team: 'Team', pro_team_member: 'Team member', pro_pilot: 'Free Pro', pro_institution: 'Institution seat', pro_pass: 'Pro pass' };
  const ROLE = { super_admin: 'Super Admin', admin: 'Administrator', support: 'Support', finance: 'Finance', specialist: 'Research specialist' };

  async function api(path, opts) {
    opts = opts || {};
    const init = { credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (opts.body) { init.method = 'POST'; init.headers['Content-Type'] = 'application/json'; init.headers['X-CSRF-Token'] = CSRF; init.body = JSON.stringify(opts.body); }
    const r = await fetch(path, init);
    if (r.status === 401) { window.location.href = '/admin/login'; throw new Error('Signed out'); }
    let data = {};
    try { data = await r.json(); } catch (e) { /* non-JSON */ }
    if (!r.ok) throw new Error(data.error || `Something went wrong (${r.status}).`);
    return data;
  }
  function toast(msg) {
    const t = document.getElementById('admToast');
    t.textContent = msg; t.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, 3200);
  }
  const loading = (text) => h('div', { class: 'adm-loading', text: text || 'Loading…' });
  const empty = (text) => h('div', { class: 'adm-empty', text });
  const errorBox = (e, retry) => h('div', { class: 'adm-error' }, e.message || String(e), retry ? h('div', {}, h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: retry, style: 'margin-top:10px' }, 'Try again')) : null);
  const card = (heading, ...body) => h('section', { class: 'adm-card' }, heading ? h('h2', {}, heading) : null, ...body);
  const kpi = (label, value, foot, lead) => h('article', { class: 'adm-kpi' + (lead ? ' is-lead' : '') }, h('span', { text: label }), h('b', { text: value }), foot ? h('small', { text: foot }) : null);

  // ---------------------------------------------------------------- confirm dialog
  const dlg = document.getElementById('admDialog');
  function confirmBox({ title, body, ok, danger, onConfirm }) {
    document.getElementById('admDialogTitle').textContent = title;
    const b = document.getElementById('admDialogBody'); b.replaceChildren(...(Array.isArray(body) ? body : [body]));
    const err = document.getElementById('admDialogErr'); err.hidden = true;
    const okBtn = document.getElementById('admDialogOk');
    okBtn.textContent = ok || 'Confirm'; okBtn.className = 'adm-btn' + (danger ? ' adm-btn-danger' : ''); okBtn.disabled = false;
    document.getElementById('admDialogForm').onsubmit = async (e) => {
      e.preventDefault(); okBtn.disabled = true; err.hidden = true;
      try { await onConfirm(); dlg.close(); }
      catch (ex) { err.textContent = ex.message; err.hidden = false; okBtn.disabled = false; }
    };
    document.getElementById('admDialogCancel').onclick = () => dlg.close();
    dlg.showModal();
  }

  // ---------------------------------------------------------------- charts (plain SVG)
  function barChart(labels, series, opts) {
    opts = opts || {};
    const W = opts.width || 640, H = opts.height || 200, pad = { l: opts.fmt ? 70 : 34, r: 6, t: 10, b: 24 };
    const max = niceMax(Math.max(0, ...series.flatMap((s) => s.values)));
    const n = labels.length || 1, bw = (W - pad.l - pad.r) / n;
    const s = svg('svg', { viewBox: `0 0 ${W} ${H}`, class: 'adm-chart', role: 'img', 'aria-label': opts.label || 'Chart' });
    for (let i = 0; i <= 3; i++) {
      const y = pad.t + (H - pad.t - pad.b) * (i / 3);
      s.append(svg('line', { x1: pad.l, x2: W - pad.r, y1: y, y2: y, class: 'grid' }));
      const t = svg('text', { x: pad.l - 6, y: y + 4, 'text-anchor': 'end' }); t.textContent = opts.fmt ? opts.fmt(max * (1 - i / 3)) : num(max * (1 - i / 3)); s.append(t);
    }
    series.forEach((ser, si) => ser.values.forEach((v, i) => {
      if (!v) return;
      const hgt = (H - pad.t - pad.b) * (v / max), inset = si === 0 ? 0.12 : 0.3;
      const r = svg('rect', { x: pad.l + i * bw + bw * inset, width: Math.max(1, bw * (1 - inset * 2)), y: H - pad.b - hgt, height: hgt, rx: Math.min(3, bw / 4), class: 'bar ' + (ser.cls || '') });
      const tt = svg('title'); tt.textContent = `${labels[i]}: ${opts.fmt ? opts.fmt(v) : num(v)} ${ser.name || ''}`; r.append(tt); s.append(r);
    }));
    const every = Math.ceil(n / 8);
    labels.forEach((lb, i) => { if (i % every) return; const t = svg('text', { x: pad.l + i * bw + bw / 2, y: H - 6, 'text-anchor': 'middle' }); t.textContent = lb; s.append(t); });
    return s;
  }
  function niceMax(v) {
    if (v <= 3) return 3;
    const step = Math.pow(10, Math.floor(Math.log10(v / 3)));
    for (const m of [1, 2, 2.5, 5, 10]) if (step * m * 3 >= v) return step * m * 3;
    return v;
  }
  const legend = (...items) => h('div', { class: 'adm-legend' }, items.map(([name, cls]) => h('span', {}, h('i', { class: cls || '' }), name)));

  // ---------------------------------------------------------------- navigation
  const SECTIONS = { overview: renderOverview, users: renderUsers, jobs: renderJobs, feedback: renderFeedback, system: renderSystem, staff: renderStaff, audit: renderAudit, plans: renderPlans, institutions: renderInstitutions, research: renderResearch, academy: renderAcademy };
  const allowed = (ME.sections || []).map((s) => s.id);
  function go() {
    let id = (location.hash || '').slice(1);
    if (!allowed.includes(id)) id = allowed[0];
    document.querySelectorAll('#admNav a').forEach((a) => { if (a.dataset.section === id) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    title.textContent = (ME.sections.find((s) => s.id === id) || {}).label || 'Admin';
    tools.replaceChildren(); view.replaceChildren();
    closeNav(); drawer.hidden = true;
    if (!id) { view.append(empty('Your role has no sections yet.')); return; }
    SECTIONS[id]();
  }
  window.addEventListener('hashchange', go);
  const menuBtn = document.getElementById('admMenu');
  function closeNav() { root.classList.remove('nav-open'); menuBtn.setAttribute('aria-expanded', 'false'); document.getElementById('admScrim').hidden = true; }
  menuBtn.addEventListener('click', () => { const open = !root.classList.contains('nav-open'); root.classList.toggle('nav-open', open); menuBtn.setAttribute('aria-expanded', String(open)); document.getElementById('admScrim').hidden = !open; });
  document.getElementById('admScrim').addEventListener('click', closeNav);

  // ---------------------------------------------------------------- overview
  const RANGES = [['today', 'Today'], ['yesterday', 'Yesterday'], ['7d', '7 days'], ['30d', '30 days'], ['90d', '90 days'], ['year', 'This year'], ['all', 'All time'], ['custom', 'Custom']];
  const ov = { range: sessionStorage.getItem('adm-range') || '30d', start: '', end: '' };
  function renderOverview() {
    const chips = h('div', { class: 'adm-chips', role: 'group', 'aria-label': 'Date range' });
    const custom = h('div', { class: 'adm-filters', hidden: ov.range !== 'custom' },
      h('input', { class: 'adm-input', type: 'date', 'aria-label': 'Start date', value: ov.start, onchange: (e) => { ov.start = e.target.value; if (ov.start && ov.end) load(); } }),
      h('input', { class: 'adm-input', type: 'date', 'aria-label': 'End date', value: ov.end, onchange: (e) => { ov.end = e.target.value; if (ov.start && ov.end) load(); } }));
    RANGES.forEach(([id, label]) => chips.append(h('button', { class: 'adm-chip', type: 'button', 'aria-pressed': String(ov.range === id), onclick: (ev) => {
      ov.range = id; sessionStorage.setItem('adm-range', id); chips.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b === ev.currentTarget)));
      custom.hidden = id !== 'custom'; if (id !== 'custom' || (ov.start && ov.end)) load();
    } }, label)));
    tools.append(chips, custom);
    const body = h('div', { class: 'adm-view' }); view.append(body);
    function load() {
      body.replaceChildren(h('div', { class: 'adm-kpis' }, [1, 2, 3, 4].map(() => h('div', { class: 'adm-skeleton' }))));
      const q = new URLSearchParams({ range: ov.range, tz: TZ }); if (ov.range === 'custom') { q.set('start', ov.start); q.set('end', ov.end); }
      api('/admin/api/overview?' + q).then((d) => drawOverview(body, d)).catch((e) => body.replaceChildren(errorBox(e, load)));
    }
    load();
  }
  function drawOverview(body, d) {
    const a = d.accounts, p = d.processing, r = d.revenue;
    const kpis = h('div', { class: 'adm-kpis' },
      kpi('Accounts', num(a.total), a.available ? `${num(a.new)} new · ${d.range.label.toLowerCase()}` : 'Accounts not connected', true),
      kpi('Active', num(a.active), 'signed in during this period'),
      kpi('On Pro now', num(a.pro_now), `${num(a.free_now)} on Free`),
      kpi('Files processed', num(p.jobs), p.success_rate == null ? 'no finished jobs yet' : `${pct(p.success_rate)} succeeded`),
      kpi('Failed jobs', num(p.failed), `${num(p.errors)} errors logged`),
      kpi('Rows processed', num(p.rows), `${num(p.batches)} batches`),
      r ? kpi('Revenue', money((r.by_currency || {})[r.currency] || 0, r.currency), `${num(r.payments)} payments`) : null);
    const out = [kpis];
    if (!a.available) out.push(h('p', { class: 'adm-note', text: d.accounts_error || 'Accounts are not connected yet, so account figures show as zero.' }));
    const s = d.series, unit = { day: 'per day', week: 'per week', month: 'per month' }[s.unit];
    const grid = h('div', { class: 'adm-grid' },
      h('div', { class: 'adm-span-6' }, card(h('span', {}, 'New accounts ', h('small', { text: unit })), barChart(s.labels, [{ values: s.signups, name: 'new accounts' }], { label: 'New accounts' }))),
      h('div', { class: 'adm-span-6' }, card(h('span', {}, 'Files processed ', h('small', { text: unit })),
        barChart(s.labels, [{ values: s.jobs, name: 'files' }, { values: s.failed, cls: 'is-bad', name: 'failed' }], { label: 'Files processed' }),
        legend(['Files', ''], ['Failed', 'is-bad']))));
    if (r) grid.append(h('div', { class: 'adm-span-12' }, card(h('span', {}, `Revenue (${r.currency}) `, h('small', { text: unit })),
      r.series.some((v) => v) ? barChart(s.labels, [{ values: r.series, cls: 'is-alt', name: r.currency }], { label: 'Revenue', width: 1280, fmt: (v) => money(v, r.currency) }) : empty('No payments in this period.'))));
    const signups = d.recent_signups.length ? h('ul', { class: 'adm-list' }, d.recent_signups.map((u) => h('li', {}, h('span', { text: u.email || u.name || u.uid }), h('span', { text: when(u.created_at) })))) : empty('No accounts yet.');
    grid.append(h('div', { class: 'adm-span-4' }, card('Newest accounts', signups)));
    if (r) grid.append(h('div', { class: 'adm-span-4' }, card('Recent payments', r.recent.length ? h('ul', { class: 'adm-list' }, r.recent.map((x) => h('li', {}, h('span', { text: `${x.email || x.uid} · ${PLAN[x.plan] || x.plan || ''}` }), h('span', { text: money(x.amount, x.currency) })))) : empty('No payments in this period.'))));
    const fmts = Object.entries(p.by_format || {}).sort((x, y) => y[1] - x[1]); const fmtTotal = fmts.reduce((t, [, v]) => t + v, 0);
    grid.append(h('div', { class: 'adm-span-4' }, card('File types', fmts.length ? h('ul', { class: 'adm-list' }, fmts.map(([k, v]) => h('li', {}, h('span', { text: k.toUpperCase() }), h('span', { text: `${num(v)} · ${pct(v / fmtTotal * 100)}` })))) : empty('No files in this period.'))));
    if (p.top_issues && p.top_issues.length) grid.append(h('div', { class: 'adm-span-4' }, card('Most common problems found', h('ul', { class: 'adm-list' }, p.top_issues.map(([k, v]) => h('li', {}, h('span', { text: k.replace(/_/g, ' ') }), h('span', { text: num(v) })))))));
    grid.append(h('div', { class: 'adm-span-4' }, card('Quality', h('ul', { class: 'adm-list' },
      h('li', {}, h('span', { text: 'Average score before' }), h('span', { text: num(p.avg_score_before) })),
      h('li', {}, h('span', { text: 'Average score after' }), h('span', { text: num(p.avg_score_after) })),
      h('li', {}, h('span', { text: 'Average time per file' }), h('span', { text: p.avg_ms == null ? '–' : `${(p.avg_ms / 1000).toFixed(1)} s` })),
      h('li', {}, h('span', { text: 'Suspended or banned accounts' }), h('span', { text: num(a.suspended) })),
      h('li', {}, h('span', { text: 'Staff accounts' }), h('span', { text: num(a.staff) }))))));
    if (d.recent_activity) grid.append(h('div', { class: 'adm-span-8' }, card('Recent admin activity', d.recent_activity.length ? auditTable(d.recent_activity) : empty('Nothing yet.'))));
    out.push(grid);
    body.replaceChildren(...out);
  }

  // ---------------------------------------------------------------- users
  const uf = { q: '', plan: '', status: '', joined_from: '', joined_to: '', sort: 'newest', offset: 0, limit: 25 };
  function userQuery() { const q = new URLSearchParams({ tz: TZ }); for (const [k, v] of Object.entries(uf)) if (v !== '' && v != null) q.set(k, v); return q; }
  function renderUsers() {
    if (can('users.export')) tools.append(h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => { const q = userQuery(); q.delete('offset'); q.delete('limit'); window.location.href = '/admin/api/users/export.csv?' + q; } }, 'Export CSV'));
    let t;
    const filters = h('div', { class: 'adm-filters' },
      h('input', { class: 'adm-input adm-search', type: 'search', placeholder: 'Search name, email or id', value: uf.q, 'aria-label': 'Search accounts', oninput: (e) => { clearTimeout(t); t = setTimeout(() => { uf.q = e.target.value; uf.offset = 0; load(); }, 300); } }),
      select('Plan', [['', 'All plans'], ['pro', 'Pro'], ['free', 'Free'], ['staff', 'Staff']], uf.plan, (v) => { uf.plan = v; uf.offset = 0; load(); }),
      select('Status', [['', 'Any status'], ['active', 'Active'], ['suspended', 'Suspended'], ['banned', 'Banned']], uf.status, (v) => { uf.status = v; uf.offset = 0; load(); }),
      h('label', {}, 'Joined', h('input', { class: 'adm-input', type: 'date', value: uf.joined_from, 'aria-label': 'Joined from', onchange: (e) => { uf.joined_from = e.target.value; uf.offset = 0; load(); } }), 'to',
        h('input', { class: 'adm-input', type: 'date', value: uf.joined_to, 'aria-label': 'Joined to', onchange: (e) => { uf.joined_to = e.target.value; uf.offset = 0; load(); } })),
      select('Sort', [['newest', 'Newest first'], ['oldest', 'Oldest first'], ['active', 'Recently active'], ['email', 'Email A to Z']], uf.sort, (v) => { uf.sort = v; load(); }));
    const list = h('div', {});
    view.append(card(null, filters), card(null, list));
    function load() {
      list.replaceChildren(loading());
      api('/admin/api/users/list?' + userQuery()).then((d) => {
        if (!d.users.length) { list.replaceChildren(empty(d.total_all ? 'No accounts match these filters.' : 'No accounts yet.')); return; }
        const rows = d.users.map((u) => h('tr', { class: 'is-click', tabindex: '0', onclick: () => openUser(u.uid), onkeydown: (e) => { if (e.key === 'Enter') openUser(u.uid); } },
          h('td', {}, u.name || '(no name)', h('small', { text: u.email || u.uid }), h('span', { class: 'adm-show-sm' }, planTag(u), u.status !== 'active' ? statusTag(u.status) : null)),
          h('td', { class: 'adm-hide-sm' }, planTag(u)), h('td', { class: 'adm-hide-sm' }, statusTag(u.status), u.staff_role ? [' ', h('span', { class: 'adm-tag is-staff', text: ROLE[u.staff_role] })] : null),
          h('td', { class: 'adm-hide-sm' }, date(u.created_at)), h('td', { class: 'adm-hide-sm' }, when(u.last_seen))));
        list.replaceChildren(h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' },
          h('thead', {}, h('tr', {}, h('th', {}, 'Account'), h('th', { class: 'adm-hide-sm' }, 'Plan'), h('th', { class: 'adm-hide-sm' }, 'Status'), h('th', { class: 'adm-hide-sm' }, 'Joined'), h('th', { class: 'adm-hide-sm' }, 'Last seen'))),
          h('tbody', {}, rows))), pager(d, uf, load, 'accounts'));
      }).catch((e) => list.replaceChildren(errorBox(e, load)));
    }
    load();
  }
  function select(label, options, value, onchange) {
    return h('select', { class: 'adm-select', 'aria-label': label, onchange: (e) => onchange(e.target.value) }, options.map(([v, t]) => h('option', { value: v, selected: v === value }, t)));
  }
  function pager(d, state, load, noun) {
    const from = d.total ? d.offset + 1 : 0, to = Math.min(d.offset + d.limit, d.total);
    return h('div', { class: 'adm-pager' }, h('span', { text: `${num(from)} to ${num(to)} of ${num(d.total)} ${noun}` }), h('div', {},
      h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', disabled: d.offset <= 0, onclick: () => { state.offset = Math.max(0, d.offset - d.limit); load(); } }, 'Previous'),
      h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', disabled: to >= d.total, onclick: () => { state.offset = d.offset + d.limit; load(); } }, 'Next')));
  }
  const planTag = (u) => h('span', { class: 'adm-tag' + (u.is_pro ? ' is-pro' : ''), text: PLAN[u.plan] || u.plan || 'Free' });
  const statusTag = (s) => h('span', { class: 'adm-tag ' + ({ active: 'is-good', suspended: 'is-warn', banned: 'is-bad' }[s] || ''), text: { active: 'Active', suspended: 'Suspended', banned: 'Banned' }[s] || s });

  const drawer = document.getElementById('admDrawer'), dBody = document.getElementById('admDrawerBody');
  document.getElementById('admDrawerClose').addEventListener('click', () => { drawer.hidden = true; });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !drawer.hidden && !dlg.open) drawer.hidden = true; });
  function openUser(uid) {
    drawer.hidden = false; dBody.replaceChildren(loading('Opening account…'));
    api('/admin/api/users/' + encodeURIComponent(uid)).then((u) => drawUser(u)).catch((e) => dBody.replaceChildren(errorBox(e, () => openUser(uid))));
  }
  function drawUser(u) {
    const fact = (k, v) => h('div', {}, h('dt', { text: k }), h('dd', { text: v }));
    const usage = u.usage || {}, byS = usage.jobs_by_status || {};
    const done = (byS.processed || 0) + (byS.downloaded || 0);
    const sec = [
      h('div', { class: 'adm-prof-head' }, h('h2', { text: u.name || '(no name)' }), h('p', { text: u.email || '' })),
      h('div', { class: 'adm-prof-tags' }, planTag(u), statusTag(u.status), u.staff_role ? h('span', { class: 'adm-tag is-staff', text: ROLE[u.staff_role] }) : null,
        h('span', { class: 'adm-tag' + (u.email_verified ? ' is-good' : ' is-warn'), text: u.email_verified ? 'Email verified' : 'Email not verified' })),
      h('dl', { class: 'adm-facts' },
        fact('Joined', date(u.created_at)), fact('Last seen', when(u.last_seen)),
        fact('Signs in with', ({ 'google.com': 'Google', password: 'Email and password' }[u.provider]) || u.provider || '–'),
        fact('Plan ends', u.is_pro ? date(u.expires) : '–'), fact('Renews', u.is_pro ? (u.renews ? 'Yes' : 'No') : '–'),
        fact('Last payment', u.last_payment_at ? date(u.last_payment_at) : '–'),
        u.pilot_until && u.pilot_until * 1000 > Date.now() ? fact('Free Pro until', date(u.pilot_until) + (u.pilot_note ? ` (${u.pilot_note})` : '')) : null,
        ...Object.entries(u.grace || {}).map(([k, g]) => fact('Keeps old terms: ' + k.split(':')[1], g.until === null ? 'for good' : 'until ' + date(g.until))),
        fact('Account id', u.uid))];
    if (u.status !== 'active' && u.status_reason) sec.push(h('p', { class: 'adm-note', text: `Reason: ${u.status_reason}` }));
    sec.push(h('div', { class: 'adm-prof-sec' }, h('h3', {}, 'Usage'), h('dl', { class: 'adm-facts' },
      fact('Files processed', num(done)), fact('Failed', num(byS.failed || 0)),
      fact('Rows processed', num(usage.rows_processed)), fact('Quality Profiles', num(usage.quality_profiles)))));
    if (usage.recent_jobs && usage.recent_jobs.length) sec.push(h('div', { class: 'adm-prof-sec' }, h('h3', {}, 'Recent files'), h('p', { class: 'adm-hint', text: '' }),
      h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, 'Type'), h('th', {}, 'Status'), h('th', { class: 'adm-num' }, 'Score'), h('th', {}, 'When'))),
        h('tbody', {}, usage.recent_jobs.map((j) => h('tr', {}, h('td', { text: (j.original_ext || '').toUpperCase() + (j.file_size_bytes ? ` · ${bytes(j.file_size_bytes)}` : '') }), h('td', { text: j.status }),
          h('td', { class: 'adm-num', text: j.quality_score_after != null ? `${j.quality_score_before} → ${j.quality_score_after}` : '–' }), h('td', { text: when(j.created_at) }))))))));
    if (u.payments) sec.push(h('div', { class: 'adm-prof-sec' }, h('h3', {}, 'Payments'), u.payments.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Date'), h('th', {}, 'Plan'), h('th', {}, 'Status'), h('th', { class: 'adm-num' }, 'Amount'))),
      h('tbody', {}, u.payments.map((p) => h('tr', {}, h('td', { text: date(p.paid_at) }), h('td', { text: PLAN[p.plan] || p.plan || '–' }), h('td', { text: p.status }), h('td', { class: 'adm-num', text: money(p.amount, p.currency) })))))) : empty('No payments.')));
    if (u.admin_history && u.admin_history.length) sec.push(h('div', { class: 'adm-prof-sec' }, h('h3', {}, 'Admin history'), auditTable(u.admin_history.filter((x) => x.action !== 'user.viewed').slice(0, 10), true) || empty('Only views so far.')));
    const acts = h('div', { class: 'adm-actions' });
    if (u.status === 'active') {
      if (can('users.suspend')) acts.append(h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => statusDialog(u, 'suspended') }, 'Suspend'));
      if (can('users.ban')) acts.append(h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => statusDialog(u, 'banned') }, 'Ban'));
    } else {
      if (can(u.status === 'banned' ? 'users.ban' : 'users.suspend')) acts.append(h('button', { class: 'adm-btn', type: 'button', onclick: () => statusDialog(u, 'active') }, 'Restore account'));
      if (u.status === 'suspended' && can('users.ban')) acts.append(h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => statusDialog(u, 'banned') }, 'Ban'));
    }
    if (can('plans.manage') && Object.keys(u.grace || {}).length) acts.append(h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => graceDialog(u) }, 'Extend old terms'));
    if (can('users.grant') && u.status === 'active') {
      const onPilot = u.pilot_until && u.pilot_until * 1000 > Date.now();
      acts.append(h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => pilotDialog(u, onPilot) }, onPilot ? 'Change free Pro' : 'Give free Pro'));
    }
    if (can('users.delete')) acts.append(h('button', { class: 'adm-btn adm-btn-danger', type: 'button', onclick: () => deleteDialog(u) }, 'Delete account'));
    if (acts.children.length) sec.push(h('div', { class: 'adm-prof-sec' }, h('h3', {}, 'Actions'), acts));
    dBody.replaceChildren(...sec);
  }
  function statusDialog(u, to) {
    const reason = h('textarea', { maxlength: '300', placeholder: 'Optional: why (saved in the audit log)' });
    const copy = {
      suspended: ['Suspend this account?', `${u.email} will be signed out everywhere and can't sign in until you restore the account. Their files and payments are kept.`, 'Suspend'],
      banned: ['Ban this account?', `${u.email} will be signed out everywhere and blocked from signing in. Use this for abuse. You can restore it later.`, 'Ban'],
      active: ['Restore this account?', `${u.email} will be able to sign in again.`, 'Restore'],
    }[to];
    confirmBox({ title: copy[0], body: [h('p', { text: copy[1] }), to === 'active' ? null : h('label', {}, 'Reason', reason)].filter(Boolean), ok: copy[2], danger: to !== 'active',
      onConfirm: async () => { await api(`/admin/api/users/${encodeURIComponent(u.uid)}/status`, { body: { status: to, reason: reason.value } }); toast('Done.'); openUser(u.uid); refreshList(); } });
  }
  function graceDialog(u) {
    const key = h('select', { class: 'adm-select' }, Object.keys(u.grace).map((k) => h('option', { value: k }, k.split(':')[1])));
    const until = h('input', { class: 'adm-input', type: 'date' });
    const forever = h('input', { type: 'checkbox' });
    confirmBox({ title: 'Extend old terms', ok: 'Save', body: [h('p', { text: `${u.email} keeps what they had before a plan change for longer.` }),
      h('label', {}, 'Which change', key), h('label', {}, 'Until', until), h('label', { class: 'is-check' }, forever, 'For good')],
      onConfirm: async () => { await api(`/admin/api/users/${encodeURIComponent(u.uid)}/grace`, { body: { key: key.value, until: forever.checked ? 'forever' : until.value } }); toast('Saved.'); openUser(u.uid); } });
  }
  const GRANT_KINDS = [['pilot', 'Pilot (for example the UniPort pilot)'], ['make_good', 'Making up for a problem'], ['partner', 'Partner'], ['staff', 'Omixa staff']];
  function pilotDialog(u, onPilot) {
    const d = new Date(Date.now() + 90 * 864e5);
    const until = h('input', { class: 'adm-input', type: 'date', value: (onPilot ? new Date(u.pilot_until * 1000) : d).toISOString().slice(0, 10) });
    const kind = h('select', { class: 'adm-select' }, GRANT_KINDS.map(([k, v]) => h('option', { value: k, selected: (u.pilot_kind || 'pilot') === k }, v)));
    const note = h('input', { class: 'adm-input', type: 'text', maxlength: '120', value: u.pilot_note || '', placeholder: 'For example: UniPort pilot, Biochemistry' });
    const end = h('input', { type: 'checkbox' });
    confirmBox({ title: onPilot ? 'Change free Pro' : 'Give free Pro', ok: 'Save',
      body: [h('p', { text: `${u.email} gets everything in Pro until the date you choose, at no cost. It ends by itself and nothing is charged. A paid plan they have carries on underneath.` }),
        h('label', {}, 'Why', kind), h('label', {}, 'Until', until), h('label', {}, 'Note (shown in the audit log)', note),
        onPilot ? h('label', { class: 'is-check' }, end, 'End free Pro now') : null].filter(Boolean),
      onConfirm: async () => {
        await api(`/admin/api/users/${encodeURIComponent(u.uid)}/pilot`, { body: { until: end.checked ? null : until.value, note: note.value, kind: kind.value } });
        toast(end.checked ? 'Free Pro ended.' : 'Free Pro saved.'); openUser(u.uid); refreshList();
      } });
  }
  function deleteDialog(u) {
    const typed = h('input', { class: 'adm-input', type: 'email', autocomplete: 'off', placeholder: u.email });
    const paid = h('input', { type: 'checkbox' });
    confirmBox({ title: 'Delete this account for good?', danger: true, ok: 'Delete account',
      body: [h('p', { text: 'This removes the account, its Quality Profiles, history, recipes and connections, and its sign-in. It cannot be undone. Payment records are kept for accounting.' }),
        h('label', {}, `Type ${u.email} to confirm`, typed), u.is_pro ? h('label', { class: 'is-check' }, paid, 'This account has an active paid plan. Delete it anyway.') : null].filter(Boolean),
      onConfirm: async () => { await api(`/admin/api/users/${encodeURIComponent(u.uid)}/delete`, { body: { confirm_email: typed.value, acknowledge_paid: paid.checked } }); drawer.hidden = true; toast('Account deleted.'); refreshList(); } });
  }
  function refreshList() { if ((location.hash || '#').slice(1) === 'users' || (!location.hash && allowed[0] === 'users')) go(); }

  // ---------------------------------------------------------------- processing
  const jf = { status: '', format: '', q: '', offset: 0, limit: 25, window: 'all' };
  function renderJobs() {
    if (can('jobs.purge')) tools.append(h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => confirmBox({ title: 'Purge expired files now?', body: h('p', { text: 'Deletes uploaded and cleaned files that are past the 30-minute limit. The same clean-up also runs on its own.' }), ok: 'Purge',
      onConfirm: async () => { await api('/admin/api/jobs/purge', { body: {} }); toast('Expired files purged.'); go(); } }) }, 'Purge expired files'));
    const stats = h('div', {}), list = h('div', {});
    const filters = h('div', { class: 'adm-filters' },
      h('input', { class: 'adm-input adm-search', type: 'search', placeholder: 'Search job id or file name', value: jf.q, 'aria-label': 'Search jobs', oninput: debounce((e) => { jf.q = e.target.value; jf.offset = 0; load(); }) }),
      select('Status', [['', 'Any status'], ['processed', 'Processed'], ['downloaded', 'Downloaded'], ['failed', 'Failed'], ['queued', 'Queued'], ['running', 'Running'], ['uploaded', 'Uploaded'], ['expired', 'Expired']], jf.status, (v) => { jf.status = v; jf.offset = 0; load(); }),
      select('Format', [['', 'Any format'], ['csv', 'CSV'], ['xlsx', 'XLSX'], ['xls', 'XLS']], jf.format, (v) => { jf.format = v; jf.offset = 0; load(); }),
      select('Period', [['24h', 'Last 24 hours'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['all', 'All time']], jf.window, (v) => { jf.window = v; loadStats(); }));
    view.append(stats, card(null, filters), card(null, list));
    function loadStats() {
      api('/admin/api/stats?window=' + jf.window).then((s) => stats.replaceChildren(h('div', { class: 'adm-kpis' },
        kpi('Files', num(s.total_jobs), `${num(s.distinct_sessions)} visitors`), kpi('Succeeded', pct(s.processing_success_rate_pct), `${num(s.processing_success_count)} files`),
        kpi('Failed', num(s.processing_failure_count), `${num(s.error_count)} errors logged`), kpi('Average time', s.avg_processing_ms == null ? '–' : `${(s.avg_processing_ms / 1000).toFixed(1)} s`, 'per file'))))
        .catch((e) => stats.replaceChildren(errorBox(e)));
    }
    function load() {
      list.replaceChildren(loading());
      const q = new URLSearchParams({ limit: jf.limit, offset: jf.offset }); if (jf.status) q.set('status', jf.status); if (jf.format) q.set('format', jf.format); if (jf.q) q.set('q', jf.q);
      api('/admin/api/jobs?' + q).then((d) => {
        if (!d.jobs.length) { list.replaceChildren(empty('No jobs match.')); return; }
        list.replaceChildren(h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' },
          h('thead', {}, h('tr', {}, h('th', {}, 'Job'), h('th', {}, 'Type'), h('th', {}, 'Status'), h('th', { class: 'adm-num' }, 'Rows'), h('th', { class: 'adm-num' }, 'Score'), h('th', { class: 'adm-num adm-hide-sm' }, 'Time'), h('th', {}, 'Created'))),
          h('tbody', {}, d.jobs.map((j) => h('tr', {}, h('td', {}, j.job_id.slice(0, 8), j.error_type ? h('small', { text: j.error_type }) : null), h('td', { text: (j.original_ext || '').toUpperCase() + (j.file_size_bytes ? ` · ${bytes(j.file_size_bytes)}` : '') }),
            h('td', {}, h('span', { class: 'adm-tag ' + ({ failed: 'is-bad', processed: 'is-good', downloaded: 'is-good' }[j.status] || ''), text: j.status })), h('td', { class: 'adm-num', text: num(j.rows_in) }),
            h('td', { class: 'adm-num', text: j.quality_score_after != null ? `${j.quality_score_before} → ${j.quality_score_after}` : '–' }), h('td', { class: 'adm-num adm-hide-sm', text: j.processing_ms ? `${(j.processing_ms / 1000).toFixed(1)} s` : '–' }), h('td', { text: when(j.created_at) })))))),
          pager(d, jf, load, 'jobs'));
      }).catch((e) => list.replaceChildren(errorBox(e, load)));
    }
    loadStats(); load();
  }
  function debounce(fn) { let t; return (e) => { clearTimeout(t); t = setTimeout(() => fn(e), 300); }; }

  // ---------------------------------------------------------------- feedback
  const ff = { rating: '', offset: 0, limit: 20 };
  function renderFeedback() {
    const list = h('div', { class: 'adm-view' });
    const chips = h('div', { class: 'adm-chips' }, [['', 'All'], ['5', '5'], ['4', '4'], ['3', '3'], ['2', '2'], ['1', '1']].map(([v, t]) => h('button', { class: 'adm-chip', type: 'button', 'aria-pressed': String(ff.rating === v), onclick: (e) => { ff.rating = v; ff.offset = 0; chips.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b === e.currentTarget))); load(); } }, v ? `${t} of 5` : t)));
    tools.append(chips); view.append(list);
    function load() {
      list.replaceChildren(loading());
      const q = new URLSearchParams({ limit: ff.limit, offset: ff.offset }); if (ff.rating) q.set('rating', ff.rating);
      api('/admin/api/feedback?' + q).then((d) => {
        const sm = d.summary || {};
        const top = h('div', { class: 'adm-kpis' }, kpi('Messages', num(sm.count), null, true), kpi('Average rating', sm.average == null ? '–' : `${Number(sm.average).toFixed(1)} of 5`, null));
        const items = d.items.length ? d.items.map((f) => card(null, h('p', { style: 'margin:0 0 6px;font-weight:700', text: `${f.rating} of 5 · ${f.category}` }), h('p', { style: 'margin:0 0 8px;white-space:pre-wrap', text: f.message }),
          h('small', { style: 'color:var(--text-muted)', text: [f.name, f.email, when(f.ts)].filter(Boolean).join(' · ') }))) : [empty('No feedback here yet.')];
        list.replaceChildren(top, ...items, d.total > d.limit ? card(null, pager(d, ff, load, 'messages')) : null);
      }).catch((e) => list.replaceChildren(errorBox(e, load)));
    }
    load();
  }

  // ---------------------------------------------------------------- system
  function renderSystem() {
    const errs = h('div', {}, loading()), logins = h('div', {}, loading()), store = h('div', {}, loading());
    view.append(card('File storage for research and Academy', store));
    const flag = new URLSearchParams(location.search).get('storage');
    api('/admin/api/storage').then((d) => {
      const parts = [];
      if (flag === 'connected') parts.push(h('p', { class: 'adm-note', text: 'Google Drive is connected. New research and Academy files are saved there.' }));
      if (flag === 'error') parts.push(h('p', { class: 'adm-dialog-err', text: 'Google Drive didn’t connect. Try again, and allow access when Google asks.' }));
      if (flag === 'no_google') parts.push(h('p', { class: 'adm-dialog-err', text: 'Set OMIXA_GOOGLE_CLIENT_ID and OMIXA_GOOGLE_CLIENT_SECRET on Railway first (the same Google sign-in used for Google Forms).' }));
      if (d.connected) {
        const u = d.usage || {};
        parts.push(h('ul', { class: 'adm-list is-wrap' },
          h('li', {}, h('span', { text: 'Saved in' }), h('span', { text: `Google Drive (${d.email || 'connected account'}), folder “Omixa storage (do not delete)”` })),
          u.limit ? h('li', {}, h('span', { text: 'Space used' }), h('span', { text: `${(u.used / 1e9).toFixed(2)} GB of ${(u.limit / 1e9).toFixed(0)} GB (shared with Gmail and Photos)` })) : null,
          h('li', {}, h('span', { text: 'Connected' }), h('span', { text: date(d.connected_at) }))),
          d.problem ? h('p', { class: 'adm-dialog-err', text: d.problem }) : null,
          d.can_manage ? h('div', { class: 'adm-row-end' }, h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => confirmBox({ title: 'Disconnect Google Drive?', danger: true, ok: 'Disconnect',
            body: h('p', { text: 'Files already in Drive stay there but Omixa can’t open them until you connect the same Google account again. New files go to the server’s disk, which Railway wipes on each deploy.' }),
            onConfirm: async () => { await api('/admin/api/storage/disconnect', { body: {} }); toast('Disconnected.'); go(); } }) }, 'Disconnect')) : null);
      } else {
        parts.push(h('p', { class: 'adm-note', text: d.default_backend === 's3' ? 'Files are saved in S3.' : 'Files are saved on the server’s disk. Railway wipes it on every deploy, so research datasets, deliverables and course files would be lost. Connect Google Drive to keep them, free.' }),
          h('p', { text: 'Omixa only gets access to the files it creates, in one folder. It can’t see anything else in the Drive. Use the Google account you want to own these files.' }),
          d.can_manage ? h('div', { class: 'adm-row-end' }, h('a', { class: 'adm-btn', href: '/admin/storage/google/start' }, 'Connect Google Drive')) : h('p', { text: 'Ask a Super Admin to connect it.' }));
      }
      store.replaceChildren(...parts.filter(Boolean));
    }).catch((e) => store.replaceChildren(errorBox(e)));
    view.append(h('div', { class: 'adm-grid' }, h('div', { class: 'adm-span-7' }, card('Recent errors', errs)), h('div', { class: 'adm-span-5' }, card('Operator sign-in attempts', logins))));
    api('/admin/api/errors').then((d) => errs.replaceChildren(d.errors.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, 'When'), h('th', {}, 'Where'), h('th', {}, 'What'))),
      h('tbody', {}, d.errors.map((e) => h('tr', {}, h('td', { text: when(e.ts) }), h('td', { text: e.route || '–' }), h('td', {}, e.error_type || '', h('small', { text: e.message || '' }))))))) : empty('No errors recorded. Nice.'))).catch((e) => errs.replaceChildren(errorBox(e)));
    api('/admin/api/logins').then((d) => logins.replaceChildren(d.attempts.length ? h('ul', { class: 'adm-list' }, d.attempts.map((a) => h('li', {}, h('span', { text: a.success ? 'Signed in' : 'Wrong password' }), h('span', { text: when(a.ts) })))) : empty('No attempts recorded.'))).catch((e) => logins.replaceChildren(errorBox(e)));
  }

  // ---------------------------------------------------------------- plans and limits
  const isoDay = (ts) => new Date(ts * 1000).toISOString().slice(0, 10);
  function renderPlans() {
    const body = h('div', { class: 'adm-view' }, loading()); view.append(body);
    function load() {
      api('/admin/api/plans').then((d) => {
        const S = d.settings, manage = d.can_manage, parts = [];
        // limits
        const inputs = {};
        const rows = S.limits.map((l) => {
          const f = h('input', { class: 'adm-input adm-num', type: 'number', min: l.free, step: 1, value: l.free, disabled: !manage, 'aria-label': `${l.label}, Free` });
          const p = h('input', { class: 'adm-input adm-num', type: 'number', min: 1, step: 1, value: l.pro, disabled: !manage, 'aria-label': `${l.label}, Pro` });
          inputs[l.name] = { f, p, l };
          return h('tr', {}, h('td', {}, l.label, h('small', { text: l.changed ? `Changed. Default: ${num(l.free_default)} Free, ${num(l.pro_default)} Pro` : `Default (${l.unit})` })), h('td', {}, f), h('td', {}, p));
        });
        const msg = h('p', { class: 'adm-dialog-err', hidden: true });
        parts.push(card('Limits',
          h('p', { class: 'adm-note', text: 'Raising a limit takes effect within a minute. Lowering a Free limit takes away something people have, so it goes through a plan change with 30 days’ notice (below).' }),
          h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, ''), h('th', {}, 'Free'), h('th', {}, 'Pro'))), h('tbody', {}, rows))),
          manage ? h('div', { class: 'adm-row-end' }, msg, h('button', { class: 'adm-btn', type: 'button', onclick: async (e) => {
            const limits = {};
            for (const [k, v] of Object.entries(inputs)) {
              const fv = parseInt(v.f.value, 10), pv = parseInt(v.p.value, 10);
              if (fv !== v.l.free || pv !== v.l.pro) limits[k] = { free: fv, pro: pv };
            }
            if (!Object.keys(limits).length) return toast('Nothing changed.');
            e.target.disabled = true; msg.hidden = true;
            try { await api('/admin/api/plans', { body: { limits } }); toast('Limits saved.'); load(); }
            catch (ex) { msg.textContent = ex.message; msg.hidden = false; e.target.disabled = false; }
          } }, 'Save limits')) : null));
        // prices (naira, one-off): loaded separately so a pricing error never hides the limits
        const priceBody = h('div', {}, loading()); const priceCard = card('Prices (naira)', priceBody);
        parts.push(priceCard);
        api('/admin/api/prices').then((pd) => {
          const pin = {};
          const groups = [['Passes (paid once, never renew)', /^pass/], ['Expert help packages (0 = not offered)', /^pkg\./], ['Team and auto-renew', /^(team|subscriptions)/]];
          const blocks = groups.map(([title, re]) => h('div', { class: 'adm-price-group' }, h('h4', { text: title }),
            h('div', { class: 'adm-price-grid' }, pd.prices.filter((p) => re.test(p.name)).map((p) => {
              const inp = h('input', { class: 'adm-input adm-num', type: 'number', min: 0, step: 1, value: p.value, disabled: !pd.can_manage, 'aria-label': p.label });
              pin[p.name] = { inp, p };
              return h('label', { class: 'adm-price' }, h('span', { text: p.label }), inp, p.changed || !p.name.endsWith('.price') ? null : h('small', { text: 'Example price: set yours before launch' }));
            }))));
          const pmsg = h('p', { class: 'adm-dialog-err', hidden: true });
          priceBody.replaceChildren(
            h('p', { class: 'adm-note', text: 'What people pay, in naira, through Paystack. New prices apply to the next checkout; nobody already paid is affected.' }),
            ...blocks,
            pd.can_manage ? h('div', { class: 'adm-row-end' }, pmsg, h('button', { class: 'adm-btn', type: 'button', onclick: async (e) => {
              const out = {};
              for (const [k, v] of Object.entries(pin)) { const n = parseInt(v.inp.value, 10); if (n !== v.p.value) out[k] = n; }
              if (!Object.keys(out).length) return toast('Nothing changed.');
              e.target.disabled = true; pmsg.hidden = true;
              try { await api('/admin/api/prices', { body: { prices: out } }); toast('Prices saved.'); load(); }
              catch (ex) { pmsg.textContent = ex.message; pmsg.hidden = false; e.target.disabled = false; }
            } }, 'Save prices')) : null);
        }).catch((ex) => { priceBody.replaceChildren(h('p', { class: 'adm-note', text: ex.message })); });
        // features
        parts.push(card('What Free includes',
          h('ul', { class: 'adm-list is-wrap' }, S.features.map((f) => h('li', {}, h('span', { text: f.label }),
            h('span', { class: 'adm-inline' }, h('span', { class: 'adm-tag ' + (f.free ? 'is-good' : 'is-pro'), text: f.free ? 'Free' : 'Pro only' }),
              manage && !f.free ? h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => confirmBox({ title: `Make “${f.label}” free?`, ok: 'Make it free',
                body: h('p', { text: 'Everyone on Free gets it straight away. Taking it back later needs 30 days’ notice.' }),
                onConfirm: async () => { await api('/admin/api/plans', { body: { features: { [f.name]: true } } }); toast('Now free.'); load(); } }) }, 'Make free') : null)))),
          h('p', { class: 'adm-note', text: 'Always free, and can’t be changed: ' + S.protected.map((p) => p.label.toLowerCase()).join('; ') + '.' })));
        // transitions
        const tr = d.transitions;
        const tRows = tr.map((t) => h('tr', {},
          h('td', {}, t.title, h('small', { text: t.kind === 'feature' ? (S.features.find((f) => f.name === t.feature) || {}).label + ' moves to Pro' : `${(S.limits.find((l) => l.name === t.limit) || {}).label}: Free from ${num(t.old_free_limit)} to ${num(t.new_free_limit)}` })),
          h('td', {}, date(t.announced_at), h('small', { text: 'takes effect ' + date(t.effective_at) })),
          h('td', {}, h('span', { class: 'adm-tag ' + (t.state === 'cancelled' ? '' : t.state === 'in effect' ? 'is-warn' : 'is-good'), text: t.state })),
          h('td', {}, `${num(t.affected)} kept on old terms`, h('small', { text: t.grace_until === null ? 'for good' : t.grace_until > t.effective_at ? 'until ' + date(t.grace_until) : 'until it takes effect' })),
          h('td', {}, h('span', { class: 'adm-inline' },
            h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => peopleDialog(t) }, 'People'),
            manage && t.state === 'announced' ? h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => confirmBox({ title: 'Cancel this change?', danger: true, ok: 'Cancel the change',
              body: h('p', { text: 'Nothing will change for anyone. People who were told get a note saying so.' }),
              onConfirm: async () => { await api(`/admin/api/plans/transitions/${t.id}/cancel`, { body: {} }); toast('Cancelled.'); load(); } }) }, 'Cancel') : null))));
        parts.push(card('Plan changes',
          h('p', { class: 'adm-note', text: `The only way to take something away from Free. People get at least ${d.notice_days} days’ notice by email and in the app. Anyone who already used it keeps the old terms until the grace date you choose. Their data is never touched.` }),
          manage ? h('div', { class: 'adm-row-end' }, h('button', { class: 'adm-btn', type: 'button', onclick: () => changeDialog(S, d.notice_days, load) }, 'Announce a change')) : null,
          tRows.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, 'Change'), h('th', {}, 'Announced'), h('th', {}, 'State'), h('th', {}, 'Existing users'), h('th', {}, ''))), h('tbody', {}, tRows))) : empty('No plan changes yet.')));
        body.replaceChildren(...parts);
      }).catch((e) => body.replaceChildren(errorBox(e, load)));
    }
    load();
  }
  function changeDialog(S, noticeDays, after) {
    const freeFeatures = S.features.filter((f) => f.free);
    const what = h('select', { class: 'adm-select' },
      h('optgroup', { label: 'Move a free feature to Pro' }, freeFeatures.map((f) => h('option', { value: 'feature:' + f.name }, f.label))),
      h('optgroup', { label: 'Lower a Free limit' }, S.limits.map((l) => h('option', { value: 'limit:' + l.name }, `${l.label} (now ${num(l.free)})`))));
    const newLimit = h('input', { class: 'adm-input', type: 'number', min: 1, step: 1 });
    const limitRow = h('label', { hidden: true }, 'New Free limit', newLimit);
    what.onchange = () => { limitRow.hidden = !what.value.startsWith('limit:'); };
    const minDay = isoDay(Date.now() / 1000 + noticeDays * 86400 + 86400);
    const eff = h('input', { class: 'adm-input', type: 'date', min: minDay, value: minDay });
    const grace = h('select', { class: 'adm-select' }, h('option', { value: 'same' }, 'Until it takes effect'), h('option', { value: 'date' }, 'Until a later date'), h('option', { value: 'forever' }, 'For good (never take it away from them)'));
    const graceDate = h('input', { class: 'adm-input', type: 'date', min: minDay });
    const graceRow = h('label', { hidden: true }, 'Keep the old terms until', graceDate);
    grace.onchange = () => { graceRow.hidden = grace.value !== 'date'; };
    const title = h('input', { class: 'adm-input', type: 'text', maxlength: 120, placeholder: 'For example: Free live forms go from 10 to 5' });
    const message = h('textarea', { class: 'adm-input', rows: 4, maxlength: 1200, placeholder: 'What changes, why, and what people can do. Plain words.' });
    const count = h('p', { class: 'adm-note', text: 'Check who is affected before you announce.' });
    const args = () => {
      const [kind, name] = what.value.split(':');
      return { kind, feature: kind === 'feature' ? name : null, limit: kind === 'limit' ? name : null, new_free_limit: kind === 'limit' ? parseInt(newLimit.value, 10) : null,
        effective: eff.value, grace: grace.value, grace_date: graceDate.value, title: title.value, message: message.value };
    };
    const check = h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: async () => {
      try { const p = await api('/admin/api/plans/transitions/preview', { body: args() }); count.textContent = p.affected === 1 ? '1 account already uses this. It will be emailed and kept on the old terms.' : `${num(p.affected)} accounts already use this. They will be emailed and kept on the old terms.`; }
      catch (ex) { count.textContent = ex.message; }
    } }, 'Check who is affected');
    confirmBox({ title: 'Announce a plan change', ok: 'Announce and email people',
      body: [h('label', {}, 'What changes', what), limitRow, h('label', {}, 'Takes effect on', eff), h('label', {}, 'People who already use it keep the old terms', grace), graceRow,
        h('label', {}, 'Title', title), h('label', {}, 'Message (goes in the email and the app)', message), h('div', { class: 'adm-inline' }, check), count],
      onConfirm: async () => { const r = await api('/admin/api/plans/transitions', { body: args() }); toast(r.transition.affected === 1 ? 'Announced. 1 person told.' : `Announced. ${num(r.transition.affected)} people told.`); after(); } });
  }
  function peopleDialog(t) {
    const list = h('div', {}, loading());
    confirmBox({ title: t.title, ok: 'Close', body: [list], onConfirm: async () => {} });
    api(`/admin/api/plans/transitions/${t.id}/people`).then((d) => list.replaceChildren(d.people.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Account'), h('th', {}, 'Old terms until'), h('th', {}, 'Told'))),
      h('tbody', {}, d.people.map((p) => h('tr', {}, h('td', { text: p.email || p.uid }), h('td', { text: p.grace_until === null ? 'For good' : date(p.grace_until) }),
        h('td', {}, p.emailed ? 'Email sent' : 'In the app only', h('small', { text: p.read_at ? 'Read ' + when(p.read_at) : 'Not read yet' }))))))) : empty('Nobody had used it before the announcement.')))
      .catch((e) => list.replaceChildren(errorBox(e)));
  }

  // ---------------------------------------------------------------- institutions
  const INST_STATUS = { pilot: 'Pilot', active: 'Active (paid)', suspended: 'Paused', ended: 'Ended' };
  function renderInstitutions() {
    const body = h('div', { class: 'adm-view' }, loading()); view.append(body);
    function load() {
      api('/admin/api/institutions').then((d) => {
        const rows = d.institutions.map((i) => h('tr', { class: 'is-click', tabindex: 0, onclick: () => instDialog(i.id, d.can_manage, load) },
          h('td', {}, i.name, h('small', { text: (i.email_domains || []).join(', ') || i.short_name })),
          h('td', {}, h('span', { class: 'adm-tag ' + (i.status === 'active' || i.status === 'pilot' ? 'is-good' : 'is-bad'), text: INST_STATUS[i.status] })),
          h('td', { class: 'adm-num', text: `${num(i.seats_used)} of ${num(i.seats)}` }),
          h('td', { class: 'adm-num', text: num(i.members) }),
          h('td', { text: date(i.until) })));
        body.replaceChildren(card(null,
          d.can_manage ? h('div', { class: 'adm-row-end' }, h('button', { class: 'adm-btn', type: 'button', onclick: () => newInstDialog(load) }, 'Add an institution')) : null,
          rows.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, 'Institution'), h('th', {}, 'Status'), h('th', {}, 'Pro seats used'), h('th', {}, 'Members'), h('th', {}, 'Until'))), h('tbody', {}, rows)))
            : empty('No institutions yet. Add the University of Port Harcourt to start the pilot.')));
      }).catch((e) => body.replaceChildren(errorBox(e, load)));
    }
    load();
  }
  function newInstDialog(after) {
    const name = h('input', { class: 'adm-input', type: 'text', value: 'University of Port Harcourt' });
    const short = h('input', { class: 'adm-input', type: 'text', value: 'UniPort', maxlength: 20 });
    const doms = h('input', { class: 'adm-input', type: 'text', placeholder: 'uniport.edu.ng' });
    const status = h('select', { class: 'adm-select' }, h('option', { value: 'pilot' }, 'Pilot (free)'), h('option', { value: 'active' }, 'Active (paid)'));
    const seats = h('input', { class: 'adm-input', type: 'number', min: 1, value: 100 });
    const until = h('input', { class: 'adm-input', type: 'date', value: isoDay(Date.now() / 1000 + 84 * 86400) });
    const contact = h('input', { class: 'adm-input', type: 'text', placeholder: 'Name, title, phone or email of your contact there' });
    confirmBox({ title: 'Add an institution', ok: 'Add', body: [h('label', {}, 'Full name', name), h('label', {}, 'Short name', short), h('label', {}, 'Email domains (optional)', doms),
      h('label', {}, 'Start as', status), h('label', {}, 'Pro seats', seats), h('label', {}, 'Until', until), h('label', {}, 'Contact', contact)],
      onConfirm: async () => { await api('/admin/api/institutions', { body: { name: name.value, short_name: short.value, domains: doms.value, status: status.value, seats: parseInt(seats.value, 10), until: until.value, contact: contact.value } }); toast('Institution added.'); after(); } });
  }
  function instDialog(iid, manage, after) {
    const box = h('div', {}, loading());
    confirmBox({ title: 'Institution', ok: 'Close', body: [box], onConfirm: async () => {} });
    api(`/admin/api/institutions/${iid}`).then((d) => {
      const i = d.institution;
      document.getElementById('admDialogTitle').textContent = i.name;
      const parts = [h('ul', { class: 'adm-list is-wrap' },
        h('li', {}, h('span', { text: 'Status' }), h('span', { text: INST_STATUS[i.status] + (d.paid_up ? '' : ' (no Pro for members now)') })),
        h('li', {}, h('span', { text: 'Pro seats' }), h('span', { text: `${num(d.seats_used)} used of ${num(i.seats)}` })),
        h('li', {}, h('span', { text: 'Members' }), h('span', { text: num(d.members) })),
        h('li', {}, h('span', { text: 'Until' }), h('span', { text: date(i.until) })),
        h('li', {}, h('span', { text: 'Institution admins' }), h('span', { text: d.admins.map((a) => a.email).join(', ') || 'None yet' })),
        h('li', {}, h('span', { text: 'Contact' }), h('span', { text: i.contact || '–' })))];
      if (manage) {
        const status = h('select', { class: 'adm-select' }, Object.entries(INST_STATUS).map(([k, v]) => h('option', { value: k, selected: k === i.status }, v)));
        const seats = h('input', { class: 'adm-input', type: 'number', min: 1, value: i.seats });
        const until = h('input', { class: 'adm-input', type: 'date', value: isoDay(i.until) });
        const err = h('p', { class: 'adm-dialog-err', hidden: true });
        const run = async (fn, ok) => { err.hidden = true; try { await fn(); toast(ok); after(); instDialogReload(); } catch (ex) { err.textContent = ex.message; err.hidden = false; } };
        const instDialogReload = () => { dlg.close(); instDialog(iid, manage, after); };
        const adminEmail = h('input', { class: 'adm-input', type: 'email', placeholder: 'Their Omixa account email' });
        const amount = h('input', { class: 'adm-input', type: 'number', min: 1, placeholder: 'Amount (NGN)' });
        const ref = h('input', { class: 'adm-input', type: 'text', placeholder: 'Invoice or transfer reference' });
        const to = h('input', { class: 'adm-input', type: 'date', value: isoDay((i.until || Date.now() / 1000) + 365 * 86400) });
        parts.push(h('h3', { class: 'adm-sub' }, 'Plan'), h('label', {}, 'Status', status), h('label', {}, 'Pro seats', seats), h('label', {}, 'Until', until),
          h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => run(() => api(`/admin/api/institutions/${iid}`, { body: { status: status.value, seats: parseInt(seats.value, 10), until: until.value } }), 'Saved.') }, 'Save plan'),
          h('h3', { class: 'adm-sub' }, 'Appoint an institution admin'), h('label', {}, 'Email', adminEmail),
          h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => run(() => api(`/admin/api/institutions/${iid}/admin`, { body: { email: adminEmail.value } }), 'Admin added.') }, 'Make admin'),
          h('h3', { class: 'adm-sub' }, 'Record a payment'), h('label', {}, 'Amount', amount), h('label', {}, 'Reference', ref), h('label', {}, 'Paid up until', to),
          h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => run(() => api(`/admin/api/institutions/${iid}/payments`, { body: { amount: parseFloat(amount.value), currency: 'NGN', reference: ref.value, period_to: to.value } }), 'Payment recorded.') }, 'Record payment'), err);
      }
      if (d.payments.length) parts.push(h('h3', { class: 'adm-sub' }, 'Payments'), h('ul', { class: 'adm-list' }, d.payments.map((p) => h('li', {}, h('span', { text: `${money(p.amount, p.currency)} · ${p.reference}` }), h('span', { text: 'to ' + date(p.period_to) })))));
      box.replaceChildren(...parts);
    }).catch((e) => box.replaceChildren(errorBox(e)));
  }

  // ---------------------------------------------------------------- research help (people, not automated tools)
  const rf = { status: '' };
  function renderResearch() {
    const list = h('div', {});
    view.append(card(null, list));
    function load() {
      list.replaceChildren(loading());
      api('/admin/api/research' + (rf.status ? '?status=' + rf.status : '')).then((d) => {
        tools.replaceChildren(select('Show', [['', 'Everything']].concat(Object.entries(d.statuses)), rf.status, (v) => { rf.status = v; load(); }));
        const rows = d.requests.map((r) => h('tr', { class: 'is-click', tabindex: 0, onclick: () => researchDialog(r.id, d, load) },
          h('td', {}, d.services[r.service], h('small', { text: r.owner_email || '' })),
          h('td', {}, h('span', { class: 'adm-tag ' + (['completed'].includes(r.status) ? 'is-good' : ['declined', 'cancelled', 'refunded'].includes(r.status) ? 'is-bad' : ['submitted', 'paid', 'revision'].includes(r.status) ? 'is-warn' : ''), text: r.status_label })),
          h('td', { class: 'adm-num', text: r.quote ? money(r.quote.amount, 'NGN') : '–' }),
          h('td', { text: r.specialist ? ((d.specialists.find((s) => s.uid === r.specialist) || {}).name || (r.specialist === d.me ? 'You' : 'Assigned')) : '–' }),
          h('td', { text: r.deadline ? date(r.deadline) : '–' }),
          h('td', { text: when(r.updated_at) })));
        list.replaceChildren(rows.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, 'Request'), h('th', {}, 'Status'), h('th', {}, 'Quote'), h('th', {}, 'Specialist'), h('th', {}, 'Client deadline'), h('th', {}, 'Updated'))), h('tbody', {}, rows)))
          : empty(d.can_manage ? 'No requests yet.' : 'Nothing is assigned to you yet.'));
      }).catch((e) => list.replaceChildren(errorBox(e, load)));
    }
    load();
  }
  function researchDialog(rid, L, after) {
    const box = h('div', {}, loading());
    confirmBox({ title: 'Research request', ok: 'Close', body: [box], onConfirm: async () => {} });
    api(`/admin/api/research/${rid}`).then((d) => {
      const r = d.request;
      document.getElementById('admDialogTitle').textContent = `${L.services[r.service]} · ${L.statuses[r.status]}`;
      const err = h('p', { class: 'adm-dialog-err', hidden: true });
      const act = async (action, body, ok) => { err.hidden = true; try { await api(`/admin/api/research/${rid}/${action}`, { body: body || {} }); toast(ok); after(); dlg.close(); researchDialog(rid, L, after); } catch (ex) { err.textContent = ex.message; err.hidden = false; } };
      const mine = r.specialist && r.specialist === L.me;
      const parts = [
        h('ul', { class: 'adm-list is-wrap' },
          h('li', {}, h('span', { text: 'Client' }), h('span', { text: r.owner_email || '–' })),
          h('li', {}, h('span', { text: 'Project' }), h('span', { text: `${r.project.title || ''} (${r.project.level || ''}${r.project.field ? ', ' + r.project.field : ''})` })),
          h('li', {}, h('span', { text: 'Deadline' }), h('span', { text: r.deadline ? date(r.deadline) : 'None given' })),
          r.payment ? h('li', {}, h('span', { text: 'Paid' }), h('span', { text: `${money(r.payment.amount, 'NGN')} · ${r.payment.reference}` })) : null),
        h('h3', { class: 'adm-sub' }, 'What they need'), h('p', { class: 'adm-pre', text: r.details }),
        r.project.summary ? h('details', {}, h('summary', {}, 'Project summary'), h('p', { class: 'adm-pre', text: r.project.summary })) : null];
      if (r.datasets.length) parts.push(h('h3', { class: 'adm-sub' }, 'Data the client shared'), h('ul', { class: 'adm-list' }, r.datasets.map((ds) => h('li', {},
        h('span', { text: `${ds.name} · ${num(ds.rows)} rows` }), mine ? h('a', { class: 'adm-btn adm-btn-ghost adm-btn-sm', href: `/admin/api/research/${rid}/datasets/${ds.id}` }, 'Download') : h('span', { text: 'Assigned specialist only' })))));
      if (r.files.length) parts.push(h('h3', { class: 'adm-sub' }, 'Files'), h('ul', { class: 'adm-list' }, r.files.map((f) => h('li', {},
        h('a', { href: `/admin/api/research/${rid}/files/${f.id}` }, f.name), h('span', { text: f.kind === 'deliverable' ? 'Deliverable' : 'From the client' })))));
      if (L.can_manage && ['submitted', 'quoted'].includes(r.status)) {
        const amount = h('input', { class: 'adm-input', type: 'number', min: 1000, step: 500, value: r.quote ? r.quote.amount : '' });
        const days = h('input', { class: 'adm-input', type: 'number', min: 1, max: 120, value: r.quote ? r.quote.days : 7 });
        const note = h('textarea', { class: 'adm-input', rows: 3, maxlength: 1500, placeholder: 'What’s included' }, r.quote ? r.quote.note : '');
        const reason = h('input', { class: 'adm-input', type: 'text', placeholder: 'Why we can’t take it on' });
        parts.push(h('h3', { class: 'adm-sub' }, r.quote ? 'Change the quote' : 'Send a quote'), h('label', {}, 'Price (₦)', amount), h('label', {}, 'Days after payment', days), h('label', {}, 'What’s included', note),
          h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => act('quote', { amount: parseFloat(amount.value), days: parseInt(days.value, 10), note: note.value }, 'Quote sent.') }, 'Send quote'),
          h('h3', { class: 'adm-sub' }, 'Or decline'), h('label', {}, 'Reason (the client sees this)', reason),
          h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => act('decline', { reason: reason.value }, 'Declined.') }, 'Decline'));
      }
      if (L.can_manage && ['paid', 'assigned', 'in_progress', 'revision'].includes(r.status)) {
        const who = h('select', { class: 'adm-select' }, h('option', { value: '' }, 'Choose a specialist'), L.specialists.map((s) => h('option', { value: s.uid, selected: s.uid === r.specialist }, `${s.name || ''} ${s.email}`)));
        parts.push(h('h3', { class: 'adm-sub' }, 'Specialist'), h('label', {}, 'Assign to', who),
          h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => act('assign', { specialist: who.value }, 'Assigned.') }, 'Assign'));
      }
      if (mine && ['assigned', 'revision'].includes(r.status)) parts.push(h('h3', { class: 'adm-sub' }, 'Your work'), h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => act('start', {}, 'Started.') }, r.status === 'revision' ? 'Start the changes' : 'Start work'));
      if (mine && r.status === 'in_progress') {
        const file = h('input', { type: 'file' });
        const note = h('textarea', { class: 'adm-input', rows: 3, placeholder: 'A note for the client (optional)' });
        parts.push(h('h3', { class: 'adm-sub' }, 'Deliver'), h('label', {}, 'Add a deliverable', file),
          h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: async () => {
            if (!file.files[0]) return; const fd = new FormData(); fd.append('file', file.files[0]);
            const res = await fetch(`/admin/api/research/${rid}/files`, { method: 'POST', body: fd, credentials: 'include', headers: { 'X-CSRF-Token': CSRF } });
            const j = await res.json().catch(() => ({})); if (!res.ok) { err.textContent = j.error || 'Upload failed.'; err.hidden = false; return; }
            toast('Added.'); dlg.close(); researchDialog(rid, L, after); } }, 'Upload'),
          h('label', {}, 'Note', note), h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => act('deliver', { note: note.value }, 'Delivered to the client.') }, 'Deliver to the client'));
      }
      if (L.can_manage && r.payment && !['refunded', 'submitted', 'quoted'].includes(r.status)) {
        const ref = h('input', { class: 'adm-input', type: 'text', placeholder: 'Paystack refund reference' });
        const amt = h('input', { class: 'adm-input', type: 'number', value: r.payment.amount });
        parts.push(h('details', {}, h('summary', {}, 'Record a refund'), h('p', { class: 'adm-note', text: 'Make the refund in Paystack first, then record it here.' }), h('label', {}, 'Reference', ref), h('label', {}, 'Amount (₦)', amt),
          h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => act('refund', { reference: ref.value, amount: parseFloat(amt.value) }, 'Refund recorded.') }, 'Record refund')));
      }
      parts.push(err, h('details', {}, h('summary', {}, 'History'), h('ul', { class: 'adm-list' }, (r.history || []).map((x) => h('li', {}, h('span', { text: x.what }), h('span', { text: when(x.at) }))))));
      box.replaceChildren(...parts.filter(Boolean));
    }).catch((e) => box.replaceChildren(errorBox(e)));
  }

  // ---------------------------------------------------------------- academy
  const AC_STATUS = { draft: 'Draft', review: 'Waiting for review', published: 'Live', archived: 'Archived' };
  function renderAcademy() {
    const body = h('div', { class: 'adm-view' }, loading()); view.append(body);
    function load() {
      api('/admin/api/academy').then((d) => {
        const m = d.can_manage, parts = [];
        const catName = Object.fromEntries(d.categories.map((c) => [c.id, c.name]));
        const review = d.courses.filter((c) => c.status === 'review');
        const total = d.courses.reduce((a, c) => a + (c.revenue || 0), 0);
        parts.push(h('div', { class: 'adm-kpis' }, [['Live courses', d.courses.filter((c) => c.status === 'published').length], ['Waiting for review', review.length],
          ['Learners', d.courses.reduce((a, c) => a + c.learners, 0)], ['Completed', d.courses.reduce((a, c) => a + c.completed, 0)], ['Course sales', money(total, 'NGN')]]
          .map(([k, v]) => h('div', { class: 'adm-kpi' }, h('span', { text: k }), h('b', { text: typeof v === 'number' ? num(v) : v })))));
        const rows = d.courses.map((c) => h('tr', {},
          h('td', {}, h('a', { href: `/academy/learn/${c.id}`, target: '_blank', rel: 'noopener' }, c.title), h('small', { text: `${catName[c.category] || 'No category'} · ${(c.instructor_emails || []).join(', ')}` })),
          h('td', {}, h('span', { class: 'adm-tag ' + (c.status === 'published' ? 'is-good' : c.status === 'review' ? 'is-warn' : ''), text: AC_STATUS[c.status] })),
          h('td', { class: 'adm-num', text: c.price ? money(c.price, 'NGN') : 'Free' }),
          h('td', { class: 'adm-num', text: `${num(c.learners)} / ${num(c.completed)}` }),
          h('td', { class: 'adm-num', text: money(c.revenue, 'NGN') }),
          h('td', {}, m ? h('span', { class: 'adm-inline' },
            c.status !== 'published' ? h('button', { class: 'adm-btn adm-btn-sm', type: 'button', onclick: () => setStatus(c, 'published') }, 'Publish') : null,
            c.status === 'review' ? h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => {
              const note = h('textarea', { class: 'adm-input', rows: 4, placeholder: 'What the instructor should change' });
              confirmBox({ title: 'Send back to the instructor', ok: 'Send back', body: [note], onConfirm: async () => { await api(`/admin/api/academy/courses/${c.id}/status`, { body: { status: 'draft', note: note.value } }); toast('Sent back.'); load(); } });
            } }, 'Ask for changes') : null,
            c.status === 'published' ? h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => setStatus(c, 'archived') }, 'Archive') : null,
            h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: () => {
              const email = h('input', { class: 'adm-input', type: 'email', placeholder: 'Their Omixa account email' });
              confirmBox({ title: `Enrol someone in “${c.title}”`, ok: 'Enrol', body: [h('p', { text: 'For scholarships, partners, or making up for a problem. No payment is taken.' }), email],
                onConfirm: async () => { await api(`/admin/api/academy/courses/${c.id}/enroll`, { body: { email: email.value } }); toast('Enrolled.'); load(); } });
            } }, 'Enrol someone')) : null)));
        async function setStatus(c, status) { try { await api(`/admin/api/academy/courses/${c.id}/status`, { body: { status } }); toast(status === 'published' ? 'Live.' : 'Archived.'); load(); } catch (ex) { toast(ex.message); } }
        parts.push(card('Courses', rows.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, 'Course'), h('th', {}, 'Status'), h('th', {}, 'Price'), h('th', {}, 'Learners / completed'), h('th', {}, 'Sales'), h('th', {}, ''))), h('tbody', {}, rows)))
          : empty('No courses yet. Add an instructor, and they can start building.')));
        const catIn = h('input', { class: 'adm-input', type: 'text', placeholder: 'For example: Research methods' });
        const insIn = h('input', { class: 'adm-input', type: 'email', placeholder: 'Their Omixa account email' });
        const catList = h('ul', { class: 'adm-list' }, d.categories.map((c) => h('li', {}, h('span', { text: c.name }),
          m ? h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: async () => { try { await api('/admin/api/academy/categories', { body: { remove: c.id } }); load(); } catch (ex) { toast(ex.message); } } }, 'Remove') : null)));
        const catForm = m ? h('form', { class: 'adm-filters', onsubmit: async (e) => { e.preventDefault(); try { await api('/admin/api/academy/categories', { body: { name: catIn.value } }); load(); } catch (ex) { toast(ex.message); } } }, catIn, h('button', { class: 'adm-btn', type: 'submit' }, 'Add')) : null;
        const insList = h('ul', { class: 'adm-list' }, d.instructors.map((i) => h('li', {}, h('span', { text: `${i.name || ''} ${i.email}` }),
          m ? h('button', { class: 'adm-btn adm-btn-ghost adm-btn-sm', type: 'button', onclick: async () => { await api('/admin/api/academy/instructors', { body: { email: i.email, on: false } }); load(); } }, 'Remove') : null)));
        const insForm = m ? h('form', { class: 'adm-filters', onsubmit: async (e) => { e.preventDefault(); try { await api('/admin/api/academy/instructors', { body: { email: insIn.value, on: true } }); toast('They can now build courses at /academy/teach.'); load(); } catch (ex) { toast(ex.message); } } }, insIn, h('button', { class: 'adm-btn', type: 'submit' }, 'Make instructor')) : null;
        parts.push(h('div', { class: 'adm-grid' }, h('div', { class: 'adm-span-6' }, card('Categories', catList, catForm)), h('div', { class: 'adm-span-6' }, card('Instructors', insList, insForm))));
        body.replaceChildren(...parts);
      }).catch((e) => body.replaceChildren(errorBox(e, load)));
    }
    load();
  }

  // ---------------------------------------------------------------- staff
  function renderStaff() {
    const body = h('div', { class: 'adm-view' }, loading()); view.append(body);
    function load() {
      api('/admin/api/staff').then((d) => {
        const roleOpts = Object.entries(d.roles).filter(([k]) => k !== 'super_admin');
        const parts = [];
        if (d.can_manage) {
          const email = h('input', { class: 'adm-input adm-search', type: 'email', placeholder: 'Their Omixa account email', 'aria-label': 'Email' });
          const role = h('select', { class: 'adm-select', 'aria-label': 'Role' }, roleOpts.map(([k, v]) => h('option', { value: k }, v)));
          const msg = h('p', { class: 'adm-dialog-err', hidden: true });
          parts.push(card('Add a team member', h('p', { style: 'margin:0 0 10px;color:var(--text-muted)', text: 'They must have signed in to Omixa at least once. They then open getomixa.com/admin with their normal sign-in.' }),
            h('form', { class: 'adm-filters', onsubmit: async (e) => { e.preventDefault(); msg.hidden = true; try { await api('/admin/api/staff', { body: { email: email.value, role: role.value } }); toast('Role given.'); load(); } catch (ex) { msg.textContent = ex.message; msg.hidden = false; } } },
              email, role, h('button', { class: 'adm-btn', type: 'submit' }, 'Give access')), msg));
        }
        parts.push(card('Roles', h('ul', { class: 'adm-list is-wrap' },
          h('li', {}, h('span', { text: 'Super Admin' }), h('span', { text: 'Everything, including staff and deleting accounts' })),
          h('li', {}, h('span', { text: 'Administrator' }), h('span', { text: 'Accounts, processing, revenue, system, audit' })),
          h('li', {}, h('span', { text: 'Support' }), h('span', { text: 'Accounts (suspend and restore), processing, feedback' })),
          h('li', {}, h('span', { text: 'Finance' }), h('span', { text: 'Overview, revenue, accounts and payments' })))));
        const rows = d.staff.map((s) => h('tr', {}, h('td', {}, s.name || '(no name)', h('small', { text: s.email })),
          h('td', {}, d.can_manage && s.staff_role !== 'super_admin' ? h('select', { class: 'adm-select', 'aria-label': 'Role', onchange: (e) => setRole(s.email, e.target.value, load) }, roleOpts.map(([k, v]) => h('option', { value: k, selected: k === s.staff_role }, v))) : h('span', { class: 'adm-tag is-staff', text: ROLE[s.staff_role] })),
          h('td', { class: 'adm-hide-sm', text: when(s.last_seen) }),
          h('td', {}, d.can_manage && s.staff_role !== 'super_admin' ? h('button', { class: 'adm-btn adm-btn-ghost', type: 'button', onclick: () => confirmBox({ title: 'Remove admin access?', body: h('p', { text: `${s.email} keeps their Omixa account but can no longer open the admin dashboard.` }), ok: 'Remove access', danger: true, onConfirm: async () => { await api('/admin/api/staff', { body: { email: s.email, role: null } }); toast('Access removed.'); load(); } }) }, 'Remove') : null)));
        parts.push(card('Team', rows.length ? h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' }, h('thead', {}, h('tr', {}, h('th', {}, 'Person'), h('th', {}, 'Role'), h('th', { class: 'adm-hide-sm' }, 'Last seen'), h('th', {}, ''))), h('tbody', {}, rows)))
          : empty('No staff accounts yet. Super Admins set in OMIXA_SUPER_ADMIN_EMAILS appear here once they sign in.')));
        body.replaceChildren(...parts);
      }).catch((e) => body.replaceChildren(errorBox(e, load)));
    }
    load();
  }
  async function setRole(email, role, after) { try { await api('/admin/api/staff', { body: { email, role } }); toast('Role updated.'); } catch (e) { toast(e.message); } after(); }

  // ---------------------------------------------------------------- audit
  const ACTIONS = { 'user.viewed': 'Opened an account', 'user.suspended': 'Suspended an account', 'user.banned': 'Banned an account', 'user.restored': 'Restored an account', 'user.deleted': 'Deleted an account', 'user.pilot_granted': 'Gave free Pro', 'user.pilot_removed': 'Ended free Pro', 'payment.old_subscription_closed': 'Closed the old plan after a switch', 'payment.old_subscription_pending': 'Old plan not closed yet (will retry)',
    'users.exported': 'Exported accounts', 'staff.role_changed': 'Changed a staff role', 'admin.login': 'Operator signed in', 'jobs.purged': 'Purged expired files', 'payment.granted': 'Payment gave Pro',
    'plan.settings_changed': 'Changed plan limits', 'inst.created': 'Added an institution', 'academy.course_published': 'Published a course', 'academy.course_draft': 'Sent a course back', 'academy.course_archived': 'Archived a course', 'academy.instructor_added': 'Made someone an instructor', 'academy.instructor_removed': 'Removed an instructor', 'academy.paid': 'Course bought', 'academy.enrolled': 'Enrolled in a course', 'academy.completed': 'Completed a course', 'academy.staff_enrolled': 'Enrolled someone in a course', 'academy.category_added': 'Added a course category', 'storage.drive_connected': 'Connected Google Drive storage', 'storage.drive_disconnected': 'Disconnected Google Drive storage', 'research.requested': 'Asked for research help', 'research.quoted': 'Quoted a research request', 'research.declined': 'Declined a research request', 'research.paid': 'Research request paid', 'research.assigned': 'Assigned a specialist', 'research.delivered': 'Delivered research work', 'research.refunded': 'Recorded a research refund', 'research.file_opened': 'Opened a research file', 'research.dataset_opened': 'Opened data shared by a client', 'research.payment_mismatch': 'Research payment amount didn’t match', 'inst.updated': 'Changed an institution', 'inst.payment_recorded': 'Recorded an institution payment', 'inst.member_joined': 'Someone joined an institution', 'inst.role_changed': 'Changed an institution role', 'inst.member_removed': 'Removed someone from an institution', 'inst.member_left': 'Someone left an institution', 'inst.invite_created': 'Made an institution invite', 'inst.member_updated': 'Changed an institution member', 'inst.unit_added': 'Added a faculty or department', 'inst.unit_removed': 'Removed a faculty or department', 'plan.transition_created': 'Announced a plan change', 'plan.transition_cancelled': 'Cancelled a plan change', 'user.grace_extended': 'Extended old terms for an account' };
  function auditTable(rows, compact) {
    if (!rows.length) return null;
    return h('div', { class: 'adm-table-wrap' }, h('table', { class: 'adm-table' },
      h('thead', {}, h('tr', {}, h('th', {}, 'When'), compact ? null : h('th', {}, 'Who'), h('th', {}, 'What'), h('th', { class: 'adm-hide-sm' }, 'Details'))),
      h('tbody', {}, rows.map((r) => h('tr', {}, h('td', { text: when(r.ts) }), compact ? null : h('td', { text: r.actor_label || r.actor || '–' }),
        h('td', {}, ACTIONS[r.action] || r.action, r.target_label ? h('small', { text: r.target_label }) : null),
        h('td', { class: 'adm-hide-sm' }, h('small', { text: Object.entries(r.meta || {}).filter(([, v]) => v != null && v !== '').map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ') })))))));
  }
  const af = { action: '', offset: 0, limit: 50 };
  function renderAudit() {
    const list = h('div', {});
    tools.append(select('Show', [['', 'Everything'], ['user.', 'Account actions'], ['staff.', 'Staff changes'], ['users.exported', 'Exports'], ['admin.', 'Operator sign-ins'], ['payment.', 'Payments'], ['plan.', 'Plan changes'], ['inst.', 'Institutions'], ['research.', 'Research help'], ['academy.', 'Academy'], ['storage.', 'File storage'], ['jobs.', 'File clean-up']], af.action, (v) => { af.action = v; af.offset = 0; load(); }));
    view.append(card(null, list));
    function load() {
      list.replaceChildren(loading());
      const q = new URLSearchParams({ limit: af.limit, offset: af.offset }); if (af.action) q.set('action', af.action);
      api('/admin/api/audit?' + q).then((d) => list.replaceChildren(d.items.length ? auditTable(d.items) : empty('Nothing recorded yet.'), d.total > af.limit ? pager({ total: d.total, offset: af.offset, limit: af.limit }, af, load, 'entries') : null))
        .catch((e) => list.replaceChildren(errorBox(e, load)));
    }
    load();
  }

  go();
})();
