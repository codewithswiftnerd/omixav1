// One research project: overview, data, automated analysis, expert help and supervisor feedback.
(function () {
  const { h, ask, post, day, naira, toast, field } = RUI;
  const root = document.getElementById('rpRoot');
  const pid = root.dataset.pid;
  let P = null, W = null, tab = new URLSearchParams(location.search).get('tab') || 'overview', lastResult = null;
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
    const tabs = [['overview', 'Overview'], ['details', 'Study details'], ['sources', 'Sources'], ['data', `Data (${P.datasets.length})`], ['analyse', 'Analyse'], ['help', `Expert help${P.requests.length ? ` (${P.requests.length})` : ''}`], ['feedback', `Supervisor${P.comments.length ? ` (${P.comments.length})` : ''}`], ['history', 'History']];
    root.replaceChildren(...[
      h('a', { class: 'qn-back', href: '/research' }, 'All research'),
      h('div', { class: 'qn-head' }, h('div', {}, h('h1', { text: P.title }),
        h('p', { class: 'qn-sub' }, [P.levels[P.level], P.field, P.stages[P.stage]].filter(Boolean).join(' · '),
          P.owner ? ` · ${P.owner.name || P.owner.email}’s project (you can read and comment)` : ''))),
      pay === 'success' ? h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'Payment received' }), h('p', { text: 'We’re assigning a specialist now. You’ll get a notice when they start.' }))) : null,
      pay === 'failed' ? h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'The payment didn’t go through' }), h('p', { text: 'Nothing was charged. You can try again from Expert help.' }))) : null,
      h('nav', { class: 'qe-tabs', role: 'tablist' }, tabs.map(([k, label]) => h('button', { type: 'button', role: 'tab', 'aria-selected': tab === k ? 'true' : 'false', onclick: () => { tab = k; render(); } }, label))),
      h('div', { id: 'rpBody' })].filter(Boolean));
    const views = { overview, details, sources, data, analyse, help, feedback, history };
    if (!views[tab]) tab = 'overview';
    views[tab](document.getElementById('rpBody'));
    const on = root.querySelector('[role=tab][aria-selected=true]'); if (on) on.scrollIntoView({ block: 'nearest', inline: 'center' });
  }

  // ---------------------------------------------------------------- overview, study details, history (research-plan.js)
  const go = (t) => { tab = t; render(); window.scrollTo({ top: 0 }); };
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
    basics.save = async () => {
      const now = { title: title.value, field: fieldIn.value, level: level.value, stage: stage.value, summary: summary.value };
      if (Object.entries(now).some(([k, v]) => v !== (P[k] || ''))) await post(`/api/research/${pid}`, now);
    };
    RPlan.details(body, W, { pid, reload, basics });
    body.append(h('p', {}, h('button', { class: 'in-link in-danger', type: 'button', onclick: () => ask('Delete this project?', [h('p', {}, 'Its study details, datasets, comments and history are deleted. Your questionnaires and files elsewhere in Omixa aren’t affected.')], 'Delete',
      async () => { window.onbeforeunload = null; await post(`/api/research/${pid}/delete`); location.href = '/research'; }) }, 'Delete project')));
  }

  // ---------------------------------------------------------------- data
  function data(body) {
    if (owner()) {
      const file = h('input', { type: 'file', accept: '.csv,.xlsx,.xls', class: 'rs-file' });
      const qsel = h('select', { class: 'qe-input' }, h('option', { value: '' }, P.questionnaires.length ? 'Choose a questionnaire' : 'You have no questionnaires yet'),
        P.questionnaires.map((q) => h('option', { value: q.id }, `${q.title || 'Untitled'} (${q.responses} responses)`)));
      body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Add data' }),
        h('div', { class: 'rs-add' },
          h('div', {}, h('b', { text: 'From your questionnaire' }), h('p', { class: 'in-muted', text: 'A copy of the responses as they are now.' }), qsel,
            h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: async (e) => { if (!qsel.value) return; e.target.disabled = true;
              try { await post(`/api/research/${pid}/datasets`, { questionnaire: qsel.value }); toast('Added.'); await load(); } catch (ex) { toast(ex.message); e.target.disabled = false; } } }, 'Add responses')),
          h('div', {}, h('b', { text: 'A file' }), h('p', { class: 'in-muted', text: 'CSV or Excel, up to 25 MB. Cleaned it in Omixa Data? Use “Add to research” there.' }), file,
            h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: async (e) => { if (!file.files[0]) return; e.target.disabled = true;
              const fd = new FormData(); fd.append('file', file.files[0]);
              const r = await fetch(`/api/research/${pid}/datasets`, { method: 'POST', body: fd, credentials: 'include' });
              const j = await r.json().catch(() => ({}));
              if (r.ok) { toast('Added.'); await load(); } else { toast(j.error || 'Could not add the file.'); e.target.disabled = false; } } }, 'Upload')))));
    }
    body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Datasets' }), P.datasets.length ? h('ul', { class: 'in-invites' }, P.datasets.map((d) => h('li', {},
      h('div', {}, h('b', { text: d.name }), h('small', { text: `${d.rows.toLocaleString()} rows · ${d.columns.length} columns · ${({ questionnaire: 'from a questionnaire', cleaned: 'cleaned in Omixa Data', upload: 'uploaded' })[d.source.kind] || ''} · ${day(d.added_at)}` }),
        h('small', { class: 'rs-cols', text: d.columns.slice(0, 12).join(', ') + (d.columns.length > 12 ? ', …' : '') })),
      h('span', { class: 'in-inline' }, h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => { tab = 'analyse'; render(); } }, 'Analyse'),
        owner() ? h('a', { class: 'kz-btn kz-btn-soft kz-btn-sm', href: `/api/research/${pid}/datasets/${d.id}/download` }, 'Download') : null,
        owner() ? h('button', { class: 'in-link', type: 'button', onclick: async () => { try { await post(`/api/research/${pid}/datasets/${d.id}/remove`); await load(); } catch (ex) { toast(ex.message); } } }, 'Remove') : null)))) : h('p', { class: 'in-muted', text: owner() ? 'No data yet. Add your questionnaire responses or a file.' : 'No data yet.' })));
  }

  // ---------------------------------------------------------------- analyse (automated)
  const TOOLS = {
    frequencies: { label: 'How often each answer came up', args: [['col', 'Question']] },
    crosstab: { label: 'Are two answers related? (cross-tab, chi-square)', args: [['row', 'First question'], ['col', 'Second question']] },
    compare_groups: { label: 'Do groups differ on a score? (t-test, ANOVA)', args: [['group', 'Groups'], ['value', 'Score (numbers)']] },
    correlation: { label: 'Do two scores move together? (correlation)', args: [['x', 'First score'], ['y', 'Second score']] },
  };
  async function analyse(body) {
    if (!P.datasets.length) { body.append(h('div', { class: 'in-card' }, h('p', { text: 'Add a dataset first.' }))); return; }
    const ds = h('select', { class: 'qe-input' }, P.datasets.map((d) => h('option', { value: d.id }, d.name)));
    const tool = h('select', { class: 'qe-input' }, Object.entries(TOOLS).map(([k, t]) => h('option', { value: k }, t.label + (P.tools[k] ? '' : ' (Pro)'))));
    const argBox = h('div', { class: 'rs-two' });
    const out = h('div', {});
    let vars = [];
    async function loadVars() {
      const r = await Omixa.api(`/api/research/${pid}/datasets/${ds.value}/variables`);
      vars = r.ok ? r.json.variables.filter((v) => v.kind !== 'identifier' && v.kind !== 'text' || v.distinct <= 30) : [];
      drawArgs();
    }
    function drawArgs() {
      const t = TOOLS[tool.value];
      argBox.replaceChildren(...t.args.map(([k, label]) => field(label, h('select', { class: 'qe-input', 'data-arg': k },
        vars.map((v) => h('option', { value: v.name }, `${v.name} (${v.kind === 'numeric' ? 'numbers' : v.kind === 'likert' ? 'scale' : v.kind})`))))));
      const sels = argBox.querySelectorAll('select'); if (sels[1] && sels[1].options.length > 1) sels[1].selectedIndex = 1;
    }
    ds.onchange = loadVars; tool.onchange = drawArgs;
    const run = h('button', { class: 'kz-btn', type: 'button', onclick: async (e) => {
      if (!P.tools[tool.value]) { out.replaceChildren(h('div', { class: 'in-card' }, h('p', {}, 'Comparing groups and correlation come with Omixa Pro.'), h('a', { class: 'kz-btn kz-btn-sm', href: '/pricing' }, 'See Pro'))); return; }
      const args = {}; argBox.querySelectorAll('select').forEach((s) => { args[s.dataset.arg] = s.value; });
      e.target.disabled = true;
      const r = await Omixa.api(`/api/research/${pid}/datasets/${ds.value}/analyse`, { method: 'POST', body: { tool: tool.value, args } });
      e.target.disabled = false;
      if (!r.ok) { out.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'Could not run that.' })); return; }
      lastResult = r.json.result; out.replaceChildren(result(lastResult));
      Omixa.api(`/api/research/${pid}/workspace`).then((w) => { if (w.ok) W = w.json.workspace; });
    } }, 'Run');
    body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Run an analysis' }),
      h('p', { class: 'in-muted', text: 'Omixa picks the usual test for your data and explains the result in plain words. These are automated results: check them with your supervisor.' }),
      h('div', { class: 'rs-two' }, field('Dataset', ds), field('What do you want to know?', tool)), argBox, run), out);
    await loadVars();
    if (lastResult) out.replaceChildren(result(lastResult));
  }
  function result(r) {
    const tbl = h('div', { class: 'in-table-wrap' }, h('table', { class: 'in-table' }, h('thead', {}, h('tr', {}, r.columns.map((c) => h('th', { text: c })))),
      h('tbody', {}, r.rows.map((row) => h('tr', {}, row.map((c, i) => h('td', { class: i ? 'in-num' : null, text: c == null ? '–' : typeof c === 'number' ? c.toLocaleString() : c })))))));
    return h('section', { class: 'in-card rs-result' }, h('div', { class: 'rs-result-head' }, h('h2', { text: r.title }), h('span', { class: 'in-pill', text: 'Automated' })), tbl,
      h('p', { class: 'rs-reading', text: r.reading }),
      ...(r.warnings || []).map((w) => h('p', { class: 'rs-warn', text: w })),
      h('p', { class: 'in-muted', text: r.note }),
      h('p', { class: 'rs-learn' }, 'Not sure how to report this? ', h('a', { href: '/academy' }, 'Short courses in Omixa Academy'), ' or ',
        h('button', { class: 'in-link', type: 'button', onclick: () => { tab = 'help'; render(); } }, 'ask a specialist'), '.'));
  }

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
