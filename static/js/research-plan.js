// Research project: the plan (Overview), study design and history. Used by research-project.js.
window.RPlan = (function () {
  const { h, ask, post, toast, field } = RUI;
  const when = (ts) => new Date(ts * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  const STATUS = { done: 'Done', ready: 'Ready', approve: 'Needs your approval', waiting: 'Not yet' };

  // ---------------------------------------------------------------- overview: the plan
  function plan(body, W, { pid, go, reload, summary }) {
    const owner = W.role === 'owner';
    if (summary) body.append(h('section', { class: 'in-card' }, h('h2', { text: 'About this project' }), h('p', { class: 'rs-details', text: summary })));
    const act = async (e, path, data) => {
      e.target.disabled = true;
      try { await reload((await post(`/api/research/${pid}${path}`, data)).workspace); } catch (ex) { toast(ex.message); e.target.disabled = false; }
    };
    const actions = (s) => {
      if (!owner) return null;
      const a = [];
      if (s.status === 'approve') a.push(h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: (e) => act(e, '/plan/approve', { version: W.version }) }, 'Approve plan'));
      if (s.status === 'ready' && s.tab) a.push(h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: () => go(s.tab) }, { sources: 'Open Literature', writeup: 'Open Writing', details: 'Open study design', data: 'Add data', analyse: 'Open Analysis', feedback: 'Open Supervisor', help: 'Get help' }[s.tab]));
      if (s.status === 'ready' && s.link) a.push(h('a', { class: 'kz-btn kz-btn-sm', href: s.link }, { '/questionnaires': 'Open questionnaires', '/clean': 'Clean a file' }[s.link]));
      if (s.manual && s.status === 'ready') a.push(h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => act(e, `/plan/steps/${s.key}`, { done: true }) }, 'Mark as done'));
      if (s.manual && s.marked_at) a.push(h('button', { class: 'in-link', type: 'button', onclick: (e) => act(e, `/plan/steps/${s.key}`, { done: false }) }, 'Not done after all'));
      return a.length ? h('div', { class: 'in-inline' }, a) : null;
    };
    const n = W.next, step = n && W.steps.find((s) => s.key === n.key), SAY = { done: 'Done', later: 'Not started' };
    body.append(h('section', { class: 'in-card rp-next' }, h('h2', { text: owner ? 'Do this next' : 'Where it stands' }), step ? [h('b', { text: step.title }), h('p', { text: step.note }), actions(step)] : h('p', { text: 'Every step is done.' })));
    if (W.attention.length) body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Needs your attention' }), h('ul', { class: 'rp-wants' }, W.attention.map((a) => h('li', {}, h('span', { text: a.text }), h('button', { class: 'in-link', type: 'button', onclick: () => go(a.tab) }, a.action))))));
    const flagged = new Set(W.attention.map((x) => x.tab));
    body.append(h('section', { class: 'in-card' }, h('h2', { text: 'What’s in this project' }), h('ul', { class: 'rp-facts' }, W.facts.map((f) => h('li', {}, h('button', { type: 'button', onclick: () => go(f.tab) }, h('b', { text: f.title }), h('span', { text: f.text }), h('small', { class: flagged.has(f.tab) ? 'is-look' : null, text: flagged.has(f.tab) ? 'Needs a look' : f.done ? 'Done' : '' })))))));
    body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Progress' }),
      h('ol', { class: 'rp-stages' }, W.stages.map((s) => h('li', { class: `is-${s.state}` }, h('b', { text: s.title }), h('span', { text: SAY[s.state] || (s.of > 1 ? `In progress, ${s.done} of ${s.of} steps done` : 'In progress') })))),
      h('details', { class: 'sr-abs' }, h('summary', {}, 'See every step'), h('ol', { class: 'rp-plan' }, W.steps.map((s) => h('li', { class: `is-${s.status}` },
        h('div', { class: 'rp-step' }, h('b', { text: s.title }), h('span', { class: 'rp-status', text: STATUS[s.status] })),
        h('p', { text: s.after.length ? `After: ${s.after.map((x) => x.charAt(0).toLowerCase() + x.slice(1)).join(', ')}.` : s.note }),
        actions(s)))))));
    if (W.history.length) body.append(h('section', { class: 'in-card' }, h('div', { class: 'sr-refhead' }, h('h2', { text: 'Lately' }), h('button', { class: 'in-link', type: 'button', onclick: () => go('history') }, 'All history')), h('ul', { class: 'rp-history' }, W.history.slice(0, 4).map((e) => h('li', {}, h('span', { text: e.text }), h('small', { text: `${e.who}, ${when(e.at)}` }))))));
    if (W.checks.length) body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Worth checking' }), h('ul', { class: 'rp-list' }, W.checks.map((c) => h('li', { text: c })))));
  }

  // ---------------------------------------------------------------- study design
  const memory = {};
  function drafts(key, v) {               // what's typed but not saved survives a change of tab, a reload and a dead battery
    try { if (v === undefined) return memory[key] || JSON.parse(localStorage.getItem(key) || 'null'); if (v === null) { delete memory[key]; localStorage.removeItem(key); } else { memory[key] = v; localStorage.setItem(key, JSON.stringify(v)); } } catch (e) { /* private window: memory still has it */ }
    return null;
  }
  function details(body, W, { pid, reload, basics, go }) {
    const KEY = `omx-sd-${pid}`, held = drafts(KEY);
    const S = { ...JSON.parse(JSON.stringify(W.spec)), ...(held ? held.spec : {}) }, O = Object.fromEntries(Object.entries(W.options).map(([k, v]) => [k, v]));
    if (W.role !== 'owner') { readOnly(body, W); return; }
    let dirty = !!held, timer = 0;
    const touch = () => { dirty = true; clearTimeout(timer); timer = setTimeout(hold, 250); };
    const hold = () => { if (dirty) drafts(KEY, { spec: collect(), basics: basics.read(), version: W.version, at: Date.now() }); };
    const form = h('div', { oninput: touch, onchange: touch });
    if (held) basics.write(held.basics);
    if (held) body.append(h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'You have changes you haven’t saved' }), h('p', { text: held.version === W.version ? 'They’re filled in below, as you left them.' : 'Your study design was saved again since you typed these. Check them before you save.' }),
      h('button', { class: 'in-link', type: 'button', onclick: () => { drafts(KEY, null); dirty = false; reload(W); } }, 'Throw them away'))));
    const area = (k, rows, ph) => h('textarea', { class: 'qe-input', rows, maxlength: 1500, placeholder: ph, 'data-k': k }, S[k] || '');
    const list = (k, ph) => h('textarea', { class: 'qe-input', rows: 4, placeholder: ph, 'data-list': k }, S[k].join('\n'));
    const input = (k, ph, num) => h('input', { class: 'qe-input', value: S[k] == null ? '' : S[k], placeholder: ph, 'data-k': k, inputmode: num ? 'numeric' : null, maxlength: num ? 13 : 300 });
    const pick = (k) => h('select', { class: 'qe-input', 'data-k': k }, O[k].map(([v, l]) => h('option', { value: v, selected: v === S[k] }, l)));
    const boxes = {};
    function vars(k, label) {
      const box = h('div', { class: 'rp-vars' }); boxes[k] = box;
      const row = (v) => {
        const el = h('div', { class: 'rp-var' }, h('input', { class: 'qe-input', value: v.name, maxlength: 120, 'aria-label': `${label}: name` }),
          h('select', { class: 'qe-input', 'aria-label': `${label}: how it is recorded` }, O.kinds.map(([x, l]) => h('option', { value: x, selected: x === v.kind }, l))),
          h('button', { class: 'in-link', type: 'button', onclick: () => { el.remove(); touch(); } }, 'Remove'));
        return el;
      };
      S[k].forEach((v) => box.append(row(v)));
      box.addRow = (v) => { const r = row(v || { name: '', kind: '' }); box.append(r); return r; };
      return h('div', { class: 'rp-group' }, h('b', { text: label }), box,
        h('button', { class: 'in-link', type: 'button', onclick: () => { box.addRow().querySelector('input').focus(); touch(); } }, 'Add a variable'));
    }

    // what the title seems to say
    const G = W.suggestions, label = (k, v) => (O[k].find(([x]) => x === v) || [])[1];
    const found = [G.iv && ['Influence (independent)', G.iv.map((v) => v.name).join(', ')], G.dv && ['Outcome (dependent)', G.dv.map((v) => v.name).join(', ')],
      G.population && ['Who or what', G.population], G.location && ['Where', G.location], G.design && ['Type of study', label('design', G.design)]].filter(Boolean);
    if (found.length) {
      const box = h('section', { class: 'in-card' }, h('h2', { text: 'From your title' }), h('p', { class: 'in-muted', text: 'This is how Omixa reads it. Use it as a start, then correct anything that’s wrong.' }),
        h('dl', { class: 'rp-found' }, found.map(([a, b]) => h('div', {}, h('dt', { text: a }), h('dd', { text: b })))),
        h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => {
          ['iv', 'dv'].forEach((k) => (G[k] || []).forEach((v) => boxes[k].addRow(v)));
          ['population', 'location', 'design'].forEach((k) => { if (G[k]) form.querySelector(`[data-k="${k}"]`).value = G[k]; });
          touch(); shape(); box.remove(); toast('Filled in below. Check it, then save.');
        } }, 'Fill these in'));
      body.append(box);
    }
    if (W.version && W.gaps.length) body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Still to answer' }),
      h('ul', { class: 'rp-list' }, W.gaps.map((g) => h('li', {}, h('b', { text: g.question }), ` ${g.why}`, g.must ? '' : ' You can approve the plan without this.')))));

    const n_ = (x, w) => `${x} ${w}${x === 1 ? '' : 's'}`, some = (t) => t || 'Not filled in yet';
    const counted = [['objectives', 'objective'], ['questions', 'question'], ['hypotheses', 'hypothesis']].filter(([k]) => S[k].length).map(([k, w]) => (k === 'hypotheses' && S[k].length > 1 ? `${S[k].length} hypotheses` : n_(S[k].length, w))).join(', ');
    const measured = S.iv.length + S.dv.length + S.other.length;
    const fold = (title, said, open, ...kids) => h('details', { class: 'in-card rp-fold', open }, h('summary', {}, h('h2', { text: title }), h('span', { text: said })), ...kids);
    const first = !S.objectives.length ? 0 : !measured ? 1 : !S.population || !S.design ? 2 : 3;
    const PART = { collection: ['How you’ll collect the data', { survey: 'Paper questionnaires given out in lecture halls in March', secondary: 'Hospital records from 2020 to 2024', '': 'When, where and by whom' }],
      instruments: ['Instruments or equipment', { survey: 'A 20-item questionnaire in three sections, tested on 15 students', experiment: 'Spectrophotometer, incubator, Mueller-Hinton agar', qualitative: 'An interview guide with eight open questions', '': 'What you measure with, and how you checked it works' }],
      criteria: ['Who or what is included, and left out', { review: 'English studies from 2015 onward; case reports left out', '': 'Full-time students; visiting students left out' }],
      treatments: ['Groups and treatments', { '': 'Control and three extract concentrations, each repeated three times' }], searched: ['Where you searched, and with which words', { '': 'PubMed and DOAJ, with “mosquito” and “adult emergence”, June 2026' }] };
    let every = false;
    const rowsOf = Object.fromEntries(Object.keys(PART).map((k) => [k, field(PART[k][0], area(k, 3, ''))])), extras = h('div', {}, Object.values(rowsOf));
    const shape = () => { const d = form.querySelector('[data-k="design"]').value, want = W.options.parts[d] || []; Object.entries(rowsOf).forEach(([k, el]) => { const t = el.querySelector('textarea'); el.hidden = !(every || want.includes(k) || t.value.trim()); t.placeholder = PART[k][1][d] || PART[k][1]['']; }); };
    const size = input('sample_size', 'For example: 150', true);
    form.append(
      fold('Title and objectives', some(counted), first === 0, basics,
        field('Aim: the one thing this study is for (optional)', area('aim', 2, 'To find out whether sleep affects how students perform')),
        field('Objectives, one per line', list('objectives', 'To find out how many hours students sleep on weekdays')),
        field('Research questions, one per line', list('questions', 'How many hours do students sleep on weekdays?')),
        field('Hypotheses, one per line (if you have them)', list('hypotheses', 'There is no significant relationship between sleep and CGPA'))),
      fold('What you’re measuring', some(measured ? n_(measured, 'variable') : ''), first === 1, h('p', { class: 'in-muted', text: 'Say how each one is recorded and Omixa can tell you which test usually fits.' }),
        vars('iv', 'Influences (independent variables)'), vars('dv', 'Outcomes (dependent variables)'), vars('other', 'Anything else you’ll record')),
      fold('Who, where and how', some([S.population, S.sample_size ? `sample of ${S.sample_size}` : ''].filter(Boolean).join(', ')), first === 2,
        h('div', { class: 'rs-two' }, field('Who or what you’re studying', input('population', 'Undergraduates')), field('Where', input('location', 'University of Port Harcourt')),
          field('Type of study', pick('design')), field('The data', pick('source')),
          field('Describe the place (optional)', area('area', 3, 'Where it is, its people, and why you chose it')),
          field('How many exist in total (if known)', input('population_size', 'For example: 1200', true)), field('How many you’ll include', size),
          field('How you arrived at this number (optional)', area('sample_basis', 3, 'The formula you used, or every record that was available')),
          field('How you’ll choose them', input('sampling', 'Simple random sampling')), field('Ethics approval', pick('ethics'))),
        G.sample_size ? h('p', { class: 'rp-hint' }, `For a population of ${W.spec.population_size.toLocaleString()}, Yamane’s formula at a 5% margin of error gives ${G.sample_size.toLocaleString()}. `,
          h('button', { class: 'in-link', type: 'button', onclick: () => { size.value = G.sample_size; touch(); } }, 'Use this')) : null),
      fold('How you’ll carry it out', some(['collection', 'instruments', 'criteria', 'treatments', 'searched'].some((k) => S[k]) ? 'Started' : ''), false, h('p', { class: 'in-muted', text: 'These go into your methodology. Omixa shows the ones your type of study usually needs.' }), extras,
        h('button', { class: 'in-link rd-add', type: 'button', onclick: (e) => { every = true; shape(); e.target.remove(); } }, 'Show every field')),
      fold('Scope and limits', S.scope || S.methods || S.constraints ? 'Filled in' : 'Optional', false, field('What the study covers and leaves out', area('scope', 3, '')),
        field('Analysis you already have in mind', input('methods', 'Leave blank if you’re not sure')), field('Limits: time, money, access', area('constraints', 2, ''))));
    function collect() {
      const out = {};
      form.querySelectorAll('[data-k]').forEach((el) => { out[el.dataset.k] = el.value; });
      form.querySelectorAll('[data-list]').forEach((el) => { out[el.dataset.list] = el.value.split('\n').map((x) => x.trim()).filter(Boolean); });
      Object.entries(boxes).forEach(([k, box]) => { out[k] = [...box.children].map((r) => ({ name: r.querySelector('input').value, kind: r.querySelector('select').value })); });
      return out;
    }
    const save = h('button', { class: 'kz-btn', type: 'button', onclick: async () => {
      const out = collect(); save.disabled = true;
      try {
        await basics.save();
        const r = await post(`/api/research/${pid}/details`, { spec: out, version: W.version });
        dirty = false; clearTimeout(timer); drafts(KEY, null); toast('Saved.'); await reload(r.workspace, true);
      } catch (ex) { toast(ex.message); save.disabled = false; }
    } }, 'Save study design');
    body.append(form, h('div', { class: 'rp-save' }, save), h('p', { class: 'in-muted' }, 'Background, problem statement and significance are written in ', h('button', { class: 'in-link rd-in', type: 'button', onclick: () => go('writeup') }, 'Writing'), ', beside your sources.'));
    shape(); form.querySelector('[data-k="design"]').addEventListener('change', shape);
    if (W.tests.length) body.append(testsCard(W));
    window.onbeforeunload = () => (dirty && document.contains(form) ? true : undefined);
  }
  function testsCard(W) {
    return h('section', { class: 'in-card' }, h('h2', { text: 'Tests that usually fit' }),
      h('ul', { class: 'rp-tests' }, W.tests.map((t) => h('li', {}, h('b', { text: t.test }), h('p', { text: `For ${t.iv} and ${t.dv}, because ${t.why}.` }), h('p', { class: 'in-muted', text: `It assumes: ${t.assumes}` })))),
      h('p', { class: 'in-muted', text: 'Agree the test with your supervisor before you collect data.' }));
  }
  function readOnly(body, W) {
    const S = W.spec, name = (k, v) => (W.options[k].find(([x]) => x === v) || [])[1];
    if (!W.version) { body.append(h('div', { class: 'in-card' }, h('p', { text: 'No study design yet.' }))); return; }
    const v = (k) => S[k].map((x) => x.name + (x.kind ? ` (${name('kinds', x.kind).toLowerCase()})` : '')).join(', ');
    const rows = [['Aim', S.aim], ['Objectives', S.objectives], ['Research questions', S.questions], ['Hypotheses', S.hypotheses], ['Independent variables', v('iv')], ['Dependent variables', v('dv')], ['Other variables', v('other')],
      ['Population', S.population], ['Population size', S.population_size && S.population_size.toLocaleString()], ['Location', S.location], ['The place', S.area], ['Type of study', S.design && name('design', S.design)], ['The data', S.source && name('source', S.source)],
      ['Sample size', S.sample_size && S.sample_size.toLocaleString()], ['How they arrived at it', S.sample_basis], ['Sampling', S.sampling], ['Data collection', S.collection], ['Instruments', S.instruments], ['Groups and treatments', S.treatments], ['Included and left out', S.criteria], ['Where they searched', S.searched], ['Ethics approval', S.ethics && name('ethics', S.ethics)], ['Scope', S.scope], ['Planned analysis', S.methods], ['Limits', S.constraints]].filter(([, x]) => x && x.length !== 0);
    body.append(h('section', { class: 'in-card' }, h('dl', { class: 'rp-found' }, rows.map(([a, b]) => h('div', {}, h('dt', { text: a }), h('dd', {}, Array.isArray(b) ? h('ol', { class: 'rp-list' }, b.map((x) => h('li', { text: x }))) : String(b)))))));
    if (W.tests.length) body.append(testsCard(W));
  }

  // ---------------------------------------------------------------- history
  const SORTS = [['', 'Everything'], ['details', 'Study design'], ['source', 'Literature'], ['dataset', 'Data and cleaning'], ['analysis', 'Analysis'], ['writeup', 'Writing'], ['export', 'Downloads']];
  const GROUP = { title: 'details', approved: 'details', stage: 'details', data: 'dataset', cleaning: 'dataset', origin: 'dataset' };
  function history(body, W) {
    const list = h('div', {}), have = new Set(W.history.map((e) => GROUP[e.kind] || e.kind)); let kind = '', shown = 40;
    const draw = () => {
      const rows = W.history.filter((e) => !kind || (GROUP[e.kind] || e.kind) === kind), days = [];
      rows.slice(0, shown).forEach((e) => { const d = new Date(e.at * 1000).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' }); if (!days.length || days[days.length - 1][0] !== d) days.push([d, []]); days[days.length - 1][1].push(e); });
      const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
      const change = (c) => h('div', {}, h('dt', { text: c.what }), h('dd', {}, h('p', {}, h('b', { text: 'Before: ' }), c.from || 'nothing'), h('p', {}, h('b', { text: 'After: ' }), c.to || 'nothing')));
      const event = (e) => h('li', {}, h('span', { text: e.text }), h('small', { text: `${e.who}, ${clock(e.at)}` }), (e.change || []).length ? h('details', { class: 'sr-abs' }, h('summary', {}, 'What changed'), h('dl', { class: 'rp-diff' }, e.change.map(change))) : null);
      list.replaceChildren(...days.map(([d, es]) => h('div', {}, h('h3', { class: 'rp-day', text: d }), h('ul', { class: 'rp-history' }, es.map(event)))));
      if (rows.length > shown) list.append(h('button', { class: 'in-link', type: 'button', onclick: () => { shown += 60; draw(); } }, 'Show earlier'));
      if (!rows.length) list.append(h('p', { class: 'in-muted', text: 'Nothing here yet.' }));
    };
    const pick = h('select', { class: 'qe-input', 'aria-label': 'Show', onchange: () => { kind = pick.value; shown = 40; draw(); } }, SORTS.filter(([k]) => !k || have.has(k)).map(([k, l]) => h('option', { value: k }, l)));
    body.append(h('section', { class: 'in-card' }, h('div', { class: 'sr-refhead' }, h('h2', { text: 'History' }), W.history.length ? pick : null), W.history.length ? list : h('p', { class: 'in-muted', text: 'Nothing recorded yet. Changes from now on will show here.' })));
    if (W.history.length) draw();
  }
  return { plan, details, history };
})();
