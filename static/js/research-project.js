// One research project: overview, data, automated analysis, expert help and supervisor feedback.
(function () {
  const { h, ask, post, day, naira, toast, field } = RUI;
  const root = document.getElementById('rpRoot');
  const pid = root.dataset.pid;
  let P = null, W = null, tab = new URLSearchParams(location.search).get('tab') || 'overview';
  const owner = () => P.role === 'owner';

  async function load() {
    const [r, w] = await Promise.all([Omixa.api(`/api/research/${pid}`), Omixa.api(`/api/research/${pid}/workspace`)]);
    if (r.status === 401) { Omixa.goLogin(); return; }
    if (!r.ok) { root.replaceChildren(h('div', { class: 'in-card' }, h('p', {}, 'This project doesn’t exist or isn’t shared with you.'), h('a', { class: 'kz-btn kz-btn-soft kz-btn-sm', href: '/research' }, 'Back to Research'))); return; }
    P = r.json.project; W = w.ok ? w.json.workspace : null;
    ['levels', 'stages'].forEach((k) => { if (Array.isArray(P[k])) P[k] = Object.fromEntries(P[k]); });
    if (Array.isArray(P.services)) P.services = Object.fromEntries(P.services.map((x) => [x.key, x]));
    P.packages = P.packages || [];
    render();
  }

  function render() {
    const pay = new URLSearchParams(location.search).get('payment');
    const q = new URLSearchParams(location.search);
    const tabs = [['overview', 'Overview'], ['details', 'Study design'], ['data', 'Data'], ['analyse', 'Analysis'], ['sources', 'Literature'], ['writeup', 'Writing'], ['history', 'History']];
    const side = (k, label) => h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', 'aria-pressed': tab === k ? 'true' : 'false', onclick: () => go(tab === k ? 'overview' : k) }, label);
    root.replaceChildren(...[
      h('a', { class: 'qn-back', href: '/research' }, 'All research'),
      h('div', { class: 'qn-head' }, h('div', {}, h('h1', { text: P.title }),
        h('p', { class: 'qn-sub' }, [P.levels[P.level], P.field, W ? (W.stages.find((s) => s.state === 'now') || { title: P.stages[P.stage] }).title : P.stages[P.stage]].filter(Boolean).join(' · '),
          P.owner ? ` · ${P.owner.name || P.owner.email}’s project (you can read and comment)` : '')),
        h('div', { class: 'rp-people' }, side('feedback', `Supervisor${P.comments.length ? ` (${P.comments.length})` : ''}`), owner() || P.requests.length ? side('help', `Get help${P.requests.length ? ` (${P.requests.length})` : ''}`) : null)),
      q.has('new') ? h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'Your project is ready' }), h('p', { text: 'Finish your study design, or add data if you already have it.' }), h('div', { class: 'in-inline' }, h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: () => go('details') }, 'Open study design'), h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => go('data') }, 'Add data')))) : null,
      pay === 'success' ? h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'Payment received' }), h('p', { text: 'We’re assigning a specialist now. You’ll get a notice when they start.' }))) : null,
      pay === 'failed' ? h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'The payment didn’t go through' }), h('p', { text: 'Nothing was charged. You can try again from Expert help.' }))) : null,
      h('nav', { class: 'qe-tabs', role: 'tablist' }, tabs.map(([k, label]) => { const n = W ? W.attention.filter((a) => a.tab === k).length : 0; return h('button', { type: 'button', role: 'tab', 'aria-selected': tab === k ? 'true' : 'false', onclick: () => go(k) }, label, n ? h('span', { class: 'rp-flag', title: 'Needs a look', 'aria-label': `, ${n} need${n === 1 ? 's' : ''} a look`, text: n }) : null); })),
      h('div', { id: 'rpBody' })].filter(Boolean));
    const views = { overview, details, sources, data, analyse, writeup, help, feedback, history };
    if (!views[tab]) tab = 'overview';
    views[tab](document.getElementById('rpBody'));
    const on = root.querySelector('[role=tab][aria-selected=true]'); if (on) on.scrollIntoView({ block: 'nearest', inline: 'center' });
  }

  // ---------------------------------------------------------------- overview, study design, history (research-plan.js)
  const go = async (t) => {
    if (tab === 'writeup' && t !== 'writeup') { await Promise.race([RWriteup.flushAll(), new Promise((r) => { setTimeout(r, 2000); })]); await refresh().catch(() => {}); }
    tab = t; const u = new URL(location.href); u.search = t === 'overview' ? '' : `?tab=${t}`; window.history.replaceState(null, '', u); render(); window.scrollTo({ top: 0 }); };
  const missing = (body) => body.append(h('div', { class: 'in-card' }, h('p', { text: 'This part couldn’t load. Reload the page to try again.' })));
  const reload = async (w, top) => { W = w; await load(); if (top) window.scrollTo({ top: 0 }); };
  function overview(body) { if (!W) { missing(body); return; } RPlan.plan(body, W, { pid, go, reload, summary: owner() ? '' : P.summary }); }
  function sources(body) { RSources.show(body, { pid, spec: W && W.spec, changed: () => Omixa.api(`/api/research/${pid}/workspace`).then((w) => { if (w.ok) W = w.json.workspace; }) }); }
  function history(body) { if (!W) { missing(body); return; } RPlan.history(body, W); }
  function details(body) {
    if (!W) { missing(body); return; }
    if (!owner()) { RPlan.details(body, W, { pid }); return; }
    const title = h('input', { class: 'qe-input', value: P.title, maxlength: 160 });
    const fieldIn = h('input', { class: 'qe-input', value: P.field || '', maxlength: 120 });
    const level = h('select', { class: 'qe-input' }, Object.entries(P.levels).map(([k, v]) => h('option', { value: k, selected: k === P.level }, v)));
    const stage = h('select', { class: 'qe-input' }, Object.entries(P.stages).map(([k, v]) => h('option', { value: k, selected: k === P.stage }, v)));
    const summary = h('textarea', { class: 'qe-input', rows: 4, maxlength: 3000, placeholder: 'A few lines your supervisor or a specialist can read first.' }, P.summary || '');
    const basics = h('div', {}, field('Title', title), h('div', { class: 'rs-two' }, field('Subject', fieldIn), field('Level', level), field('Stage', stage)), field('Summary', summary));
    basics.read = () => ({ title: title.value, field: fieldIn.value, level: level.value, stage: stage.value, summary: summary.value });
    basics.write = (v) => { if (v) { title.value = v.title; fieldIn.value = v.field; level.value = v.level; stage.value = v.stage; summary.value = v.summary; } };
    basics.save = async () => {
      const now = basics.read();
      if (Object.entries(now).some(([k, v]) => v !== (P[k] || ''))) await post(`/api/research/${pid}`, now);
    };
    RPlan.details(body, W, { pid, reload, basics, go });
    body.append(h('p', {}, h('button', { class: 'in-link in-danger', type: 'button', onclick: () => ask('Delete this project?', [h('p', {}, 'Its study design, datasets, comments and history are deleted. Your questionnaires and files elsewhere in Omixa aren’t affected.')], 'Delete',
      async () => { window.onbeforeunload = null; await post(`/api/research/${pid}/delete`); try { Object.keys(localStorage).filter((k) => k === `omx-sd-${pid}` || k.startsWith(`omx-w-${pid}-`)).forEach((k) => localStorage.removeItem(k)); } catch (e) { /* private window */ } location.href = '/research'; }) }, 'Delete project')));
  }

  // ---------------------------------------------------------------- data (research-data.js)
  function data(body) { RData.show(body, P, { pid, owner: owner(), go, reload: load, changed: refresh, attention: (W && W.attention) || [] }); }

  // ---------------------------------------------------------------- analyse (research-analyse.js), write-up (research-writeup.js)
  const refresh = () => Omixa.api(`/api/research/${pid}/workspace`).then((w) => { if (w.ok) W = w.json.workspace; });
  function analyse(body) { RAnalyse.show(body, P, { pid, owner: owner(), go, changed: refresh, objectives: (W && W.spec.objectives) || [] }); }
  function writeup(body) { RWriteup.show(body, { pid, go, changed: refresh }); }

  // ---------------------------------------------------------------- expert help (people)
  const STEP = ['submitted', 'quoted', 'paid', 'assigned', 'in_progress', 'delivered', 'completed'];
  function help(body) {
    if (owner()) body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Get expert help' }),
      h('p', { class: 'in-muted', text: 'A specialist from the Omixa team works on it with you. Pick a fixed-price package, or describe what you need and get a price first. Specialists help you understand, check and improve your own work; they don’t write it for you.' }),
      (P.packages || []).length ? h('ul', { class: 'rq-prices' }, P.packages.map((p) => h('li', {}, h('b', { text: p.label }), h('span', { text: `${naira(p.price)} · ${p.days} days` })))) : null,
      h('button', { class: 'kz-btn', type: 'button', onclick: newRequest }, 'Get help')));
    if (!P.requests.length) { body.append(h('p', { class: 'in-muted', text: 'No requests yet.' })); return; }
    P.requests.forEach((r) => {
      const actions = [];
      if (owner() && r.status === 'quoted') actions.push(h('button', { class: 'kz-btn', type: 'button', onclick: async (e) => { e.target.disabled = true;
        try { const j = await post(`/api/research/requests/${r.id}/pay`); location.href = j.authorization_url; } catch (ex) { toast(ex.message); e.target.disabled = false; } } }, `Accept and pay ${naira(r.quote.amount)}`));
      if (owner() && ['submitted', 'quoted'].includes(r.status)) actions.push(h('button', { class: 'in-link', type: 'button', onclick: async () => { await post(`/api/research/requests/${r.id}/cancel`); load(); } }, 'Cancel request'));
      if (owner() && r.status === 'delivered') {
        actions.push(h('button', { class: 'kz-btn', type: 'button', onclick: async () => { await post(`/api/research/requests/${r.id}/approve`); toast('Thanks. Marked as completed.'); load(); } }, 'Approve'),
          h('button', { class: 'kz-btn kz-btn-soft', type: 'button', onclick: () => { const note = h('textarea', { class: 'qe-input', rows: 4, maxlength: 2000, placeholder: 'What should change?' });
            ask('Ask for changes', [note, h('p', { class: 'in-muted', text: 'Up to 2 rounds of changes are included.' })], 'Send', async () => { await post(`/api/research/requests/${r.id}/changes`, { note: note.value }); load(); }); } }, 'Ask for changes'));
      }
      const idx = STEP.indexOf(r.status);
      body.append(h('section', { class: 'in-card rs-req' },
        h('div', { class: 'rs-result-head' }, h('h2', { text: r.service_label }), h('span', { class: 'in-pill' + (['completed'].includes(r.status) ? ' is-active' : ['declined', 'cancelled', 'refunded'].includes(r.status) ? ' is-ended' : ''), text: r.status_label })),
        idx >= 0 ? h('ol', { class: 'rs-steps' }, ['Sent', 'Quoted', 'Paid', 'Specialist', 'Working', 'Delivered', 'Done'].map((s, i) => h('li', { class: i < idx ? 'is-done' : i === idx ? 'is-now' : null, text: s }))) : null,
        h('p', { class: 'rs-details', text: r.details }),
        r.quote ? h('p', {}, h('b', { text: `Quote: ${naira(r.quote.amount)}` }), ` · delivered within ${r.quote.days} days of payment`, r.quote.note ? h('span', { class: 'in-muted', text: ` · ${r.quote.note}` }) : null) : null,
        r.files.length ? h('ul', { class: 'rs-files' }, r.files.map((f) => h('li', {}, h('a', { href: `/api/research/requests/${r.id}/files/${f.id}` }, f.name), h('small', { text: `${f.kind === 'deliverable' ? 'From the specialist' : 'From you'} · ${day(f.at)}` })))) : null,
        actions.length ? h('div', { class: 'in-inline' }, actions) : null,
        h('details', { class: 'rs-history' }, h('summary', {}, 'History'), h('ul', {}, r.history.map((x) => h('li', {}, h('span', { text: day(x.at) }), ' ', x.what))))));
    });
  }
  function newRequest() {
    const pk = P.packages || [];
    let choice = pk.length ? pk[0].key : '__quote';
    const svc = h('select', { class: 'qe-input', 'aria-label': 'Kind of help' }, Object.entries(P.services).map(([k, s]) => h('option', { value: k }, s.label)));
    const about = h('p', { class: 'in-muted' });
    const showAbout = () => { about.textContent = P.services[svc.value].about; }; svc.onchange = showAbout; showAbout();
    const quoteBox = h('div', { class: 'rq-quote' }, h('label', { class: 'in-field' }, 'What kind of help', svc), about);
    const opts = h('div', { class: 'rq-opts', role: 'radiogroup', 'aria-label': 'Choose the help you need' });
    const drawOpts = () => {
      opts.replaceChildren(...pk.map((p) => h('label', { class: 'rq-opt' + (choice === p.key ? ' is-on' : '') },
        h('input', { type: 'radio', name: 'rqpkg', value: p.key, checked: choice === p.key, onchange: () => { choice = p.key; drawOpts(); } }),
        h('span', {}, h('b', { text: p.label }), h('small', { text: p.about })),
        h('em', { text: `${naira(p.price)} · ${p.days} days` }))),
        h('label', { class: 'rq-opt' + (choice === '__quote' ? ' is-on' : '') },
          h('input', { type: 'radio', name: 'rqpkg', value: '__quote', checked: choice === '__quote', onchange: () => { choice = '__quote'; drawOpts(); } }),
          h('span', {}, h('b', { text: 'Something else' }), h('small', { text: 'Describe it and we’ll send you a price before you pay anything.' })),
          h('em', { text: 'Quote' })));
      quoteBox.hidden = choice !== '__quote';
    };
    drawOpts();
    const details = h('textarea', { class: 'qe-input', rows: 5, maxlength: 4000, placeholder: 'What you need, what you’ve done so far, and anything your supervisor asked for.' });
    const deadline = h('input', { class: 'qe-input', type: 'date' });
    const boxes = P.datasets.map((d) => h('label', { class: 'in-check' }, h('input', { type: 'checkbox', value: d.id }), d.name));
    ask('Get help from a specialist', [opts, quoteBox, field('Tell the specialist about it', details), field('Your deadline (optional)', deadline),
      boxes.length ? h('div', {}, h('b', { text: 'Share data with the specialist' }), h('p', { class: 'in-muted', text: 'Only the datasets you tick. Only the specialist on this request can open them.' }), ...boxes) : null].filter(Boolean),
      'Continue', async () => {
        const body = { details: details.value, deadline: deadline.value || null,
          share_datasets: boxes.map((b) => b.querySelector('input')).filter((i) => i.checked).map((i) => i.value) };
        if (choice === '__quote') body.service = svc.value; else body.package = choice;
        const r = await post(`/api/research/${pid}/requests`, body);
        if (choice !== '__quote') {
          const j = await post(`/api/research/requests/${r.request.id}/pay`);
          location.href = j.authorization_url; return;
        }
        toast('Sent. You’ll get a quote soon.'); await load();
      });
  }

  // ---------------------------------------------------------------- supervisor
  function feedback(body) {
    if (owner()) {
      const email = h('input', { class: 'qe-input', type: 'email', 'aria-label': 'Supervisor’s email', placeholder: 'Your supervisor’s Omixa email', value: (P.suggested_supervisor && !P.supervisors.length && P.suggested_supervisor.email) || '' });
      body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Share with your supervisor' }),
        h('p', { class: 'in-muted', text: 'They can read this project, see your datasets’ columns and run analyses, see specialist deliverables, and leave comments. They can’t download your raw data or change anything.' }),
        P.suggested_supervisor && !P.supervisors.length ? h('p', { class: 'in-muted', text: `Your university lists ${P.suggested_supervisor.name || P.suggested_supervisor.email} as your supervisor.` }) : null,
        h('form', { class: 'in-row', onsubmit: async (e) => { e.preventDefault(); try { await post(`/api/research/${pid}/share`, { email: email.value }); toast('Shared.'); await load(); } catch (ex) { toast(ex.message); } } }, email, h('button', { class: 'kz-btn', type: 'submit' }, 'Share')),
        P.supervisors.length ? h('ul', { class: 'rs-files' }, P.supervisors.map((s) => h('li', {}, h('span', { text: `${s.name || ''} ${s.email}` }), h('button', { class: 'in-link', type: 'button', onclick: async () => { await post(`/api/research/${pid}/unshare`, { uid: s.uid }); load(); } }, 'Stop sharing')))) : null));
    }
    const text = h('textarea', { class: 'qe-input', rows: 3, maxlength: 3000, 'aria-label': 'Your comment', placeholder: owner() ? 'Reply to your supervisor' : 'Leave feedback for the student' });
    body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Comments' }),
      P.comments.length ? h('ul', { class: 'rs-comments' }, P.comments.map((c) => h('li', {}, h('b', { text: c.author_name }), h('small', { text: day(c.created_at) }), h('p', { text: c.text })))) : h('p', { class: 'in-muted', text: 'No comments yet.' }),
      h('form', { onsubmit: async (e) => { e.preventDefault(); try { await post(`/api/research/${pid}/comments`, { text: text.value }); await load(); } catch (ex) { toast(ex.message); } } }, text, h('button', { class: 'kz-btn kz-btn-sm', type: 'submit' }, 'Post'))));
  }

  load().catch(() => root.replaceChildren(h('p', { class: 'in-err', text: 'Could not load. Reload the page to try again.' })));
})();
