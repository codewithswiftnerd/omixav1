// Research home: what you're working on, what needs you, and what to do next. Also the step-by-step "new project" form.
(function () {
  const { h, ask, post, day, field } = RUI;
  const root = document.getElementById('rsRoot'), newBtn = document.getElementById('rsNew'), DRAFT = 'omx-new-project';
  const many = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  let D = null;

  const at = (p, tab) => `/research/${p.id}${tab ? `?tab=${tab}` : ''}`;
  function card(p) {
    const g = p.glance || {}, now = (g.stages || []).find((s) => s.state === 'now') || (g.stages || []).slice(-1)[0], next = g.next;
    return h('li', { class: 'rh-row' }, h('div', {}, h('a', { class: 'rh-title', href: at(p) }, p.title),
      h('p', { class: 'rs-meta', text: [D.levels[p.level], p.field, now ? now.title : D.stages[p.stage], many(p.datasets, 'dataset'), p.shared ? 'shared' : null].filter(Boolean).join(' · ') }),
      next ? h('p', { class: 'rh-next' }, h('span', { text: 'Next: ' }), next.title) : null,
      g.last && g.last.text ? h('p', { class: 'rs-meta', text: `${g.last.text}, ${day(g.last.at)}` }) : null),
      h('a', { class: 'kz-btn kz-btn-soft kz-btn-sm', href: at(p, next && next.tab), 'aria-label': `Continue ${p.title}` }, 'Continue'));
  }
  async function load() {
    const r = await Omixa.api('/api/research/');
    if (r.status === 401) { Omixa.goLogin(); return; }
    if (!r.ok) throw new Error('load');
    D = r.json;
    ['levels', 'stages'].forEach((k) => { if (Array.isArray(D[k])) D[k] = Object.fromEntries(D[k]); });
    home();
  }
  function home() {
    newBtn.hidden = false; window.onbeforeunload = null;
    const pay = new URLSearchParams(location.search).get('payment'), parts = [];
    if (pay === 'unknown' || pay === 'pending') parts.push(h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: pay === 'pending' ? 'We’re still confirming your payment' : 'We couldn’t match that payment' }), h('p', { text: 'Refresh in a minute. If it doesn’t show as paid, write to omixa.team@gmail.com with your Paystack receipt.' }))));
    const wants = D.mine.flatMap((p) => ((p.glance || {}).attention || []).map((t) => [p, t])).slice(0, 5);
    if (wants.length) parts.push(h('section', { class: 'in-card' }, h('h2', { text: 'Needs your attention' }), h('ul', { class: 'rh-wants' }, wants.map(([p, t]) => h('li', {}, h('a', { href: at(p) }, t), D.mine.length > 1 ? h('small', { text: p.title }) : null)))));
    parts.push(D.mine.length
      ? h('section', { class: 'in-card' }, h('h2', { text: 'Your projects' }), h('ul', { class: 'rh-list' }, D.mine.map(card)), h('p', { class: 'in-muted rs-limit', text: `${D.mine.length} of ${D.limit} projects on your plan.` }))
      : h('section', { class: 'in-card' }, h('h2', { text: 'Start with your topic' }), h('p', { text: 'Give your research a title. Omixa then helps you plan it, bring in your data, pick the right test and write it up. You can fill in the details as you go.' }), h('button', { class: 'kz-btn', type: 'button', onclick: create }, 'Start a project')));
    if (D.shared.length) parts.push(h('section', { class: 'in-card' }, h('h2', { text: 'Shared with you' }), h('ul', { class: 'rh-list' }, D.shared.map((p) => h('li', { class: 'rh-row' }, h('div', {}, h('a', { class: 'rh-title', href: at(p) }, p.title), h('p', { class: 'rs-meta', text: `From ${p.owner_name || p.owner_email}` })), h('a', { class: 'kz-btn kz-btn-soft kz-btn-sm', href: at(p) }, 'Open'))))));
    parts.push(h('details', { class: 'in-card rh-help' }, h('summary', { text: 'Get help from a specialist' }),
      h('p', { class: 'in-muted', text: 'Open a project and choose Get help. These have fixed prices. Anything else gets a price before you pay.' }),
      h('ul', { class: 'rs-services' }, (D.packages || []).map((p) => h('li', {}, h('b', { text: p.label }), h('span', { text: p.about }), h('em', { class: 'rs-price', text: `${RUI.naira(p.price)} · delivered in ${p.days} days` })))),
      h('p', { class: 'in-muted', text: 'Specialists help you understand, check and improve your own work. They don’t write your project for you.' })));
    root.replaceChildren(...parts);
  }

  // ---------------------------------------------------------------- a new project, one small step at a time
  const STEPS = ['Your topic', 'What you want to find out', 'What you’re measuring', 'Who you’re studying', 'Check it'];
  const LISTS = [['objectives', 'Objectives, one per line', 'To find out how many hours students sleep on weekdays'], ['questions', 'Research questions, one per line', 'How many hours do students sleep on weekdays?'], ['hypotheses', 'Hypotheses, one per line, if you have them', 'There is no significant relationship between sleep and CGPA']];
  const DESIGN = { '': 'Not decided yet', survey: 'Survey or questionnaire', experiment: 'Experiment or laboratory work', secondary: 'Existing records or datasets', qualitative: 'Interviews or focus groups', mixed: 'Survey plus interviews', review: 'Review of published studies' };
  const ROLES = { iv: 'Influence', dv: 'Outcome', other: 'Other' }, KINDS = { '': 'Not sure', numbers: 'Numbers', groups: 'Groups', scale: 'Rating scale' };
  function create() {
    if (D.mine.length >= D.limit) { ask('You’ve reached your project limit', [h('p', { text: `Your plan holds ${D.limit} projects. Omixa Pro allows more.` })], 'See Pro', async () => { location.href = '/pricing'; }); return; }
    let X = { title: '', summary: '', field: '', level: 'undergraduate', spec: { objectives: [], questions: [], hypotheses: [], design: '', iv: [], dv: [], other: [], population: '', population_size: '', sample_size: '', sampling: '', location: '' } };
    try { X = JSON.parse(sessionStorage.getItem(DRAFT)) || X; } catch (e) { /* private window */ }
    let step = 0; newBtn.hidden = true;
    const keep = () => { try { sessionStorage.setItem(DRAFT, JSON.stringify(X)); } catch (e) { /* private window */ } };
    const text = (o, k, a) => h('input', { class: 'qe-input', type: 'text', value: o[k] || '', maxlength: 300, ...a, oninput: (e) => { o[k] = e.target.value; keep(); } });
    const pick = (o, k, opts) => h('select', { class: 'qe-input', onchange: (e) => { o[k] = e.target.value; keep(); } }, Object.entries(opts).map(([v, l]) => h('option', { value: v, selected: v === (o[k] || '') }, l)));
    const S = () => X.spec;
    const pages = [
      () => [field('Research title', text(X, 'title', { maxlength: 160, required: true, placeholder: 'Effect of sleep on CGPA among undergraduates' })), field('Short description (optional)', h('textarea', { class: 'qe-input', rows: 3, maxlength: 3000, oninput: (e) => { X.summary = e.target.value; keep(); } }, X.summary)),
        h('div', { class: 'rs-two' }, field('Research field (optional)', text(X, 'field', { maxlength: 120, placeholder: 'Biochemistry' })), field('Level', pick(X, 'level', D.levels)))],
      () => [field('Type of study', pick(S(), 'design', DESIGN)), ...LISTS.map(([k, l, ph]) => field(l, h('textarea', { class: 'qe-input', rows: 3, maxlength: 4000, placeholder: ph, oninput: (e) => { S()[k] = e.target.value.split('\n').map((x) => x.trim()).filter(Boolean); keep(); } }, S()[k].join('\n'))))],
      () => {
        const box = h('div', { class: 'rh-vars' });
        const all = () => ['iv', 'dv', 'other'].flatMap((r) => S()[r].map((v) => ({ ...v, role: r })));
        let vs = all(); if (!vs.length) vs = [{ name: '', kind: '', role: 'dv' }];
        const store = () => { ['iv', 'dv', 'other'].forEach((r) => { S()[r] = vs.filter((v) => v.role === r && v.name.trim()).map((v) => ({ name: v.name.trim(), kind: v.kind })); }); keep(); };
        const sel = (v, k, opts, label) => h('select', { class: 'qe-input', 'aria-label': label, onchange: (e) => { v[k] = e.target.value; store(); } }, Object.entries(opts).map(([x, l]) => h('option', { value: x, selected: x === v[k] }, l)));
        const draw = () => box.replaceChildren(...vs.map((v) => h('div', { class: 'rh-var' }, h('input', { class: 'qe-input', value: v.name, maxlength: 120, 'aria-label': 'Variable', placeholder: 'Hours of sleep', oninput: (e) => { v.name = e.target.value; store(); } }), sel(v, 'role', ROLES, 'Its part in the study'), sel(v, 'kind', KINDS, 'How it’s recorded'),
          h('button', { class: 'in-link', type: 'button', onclick: () => { vs = vs.filter((x) => x !== v); store(); draw(); } }, 'Remove'))));
        draw();
        return [h('p', { class: 'in-muted', text: 'A variable is anything you’ll record about each person or sample. The outcome (dependent variable) is what you’re trying to explain. An influence (independent variable) is what might explain it. How each is recorded decides which test fits.' }), box,
          h('button', { class: 'in-link rd-add', type: 'button', onclick: () => { vs.push({ name: '', kind: '', role: 'iv' }); draw(); box.lastChild.querySelector('input').focus(); } }, 'Add a variable')];
      },
      () => [h('div', { class: 'rs-two' }, field('Who or what you’re studying', text(S(), 'population', { placeholder: 'Undergraduates' })), field('Where', text(S(), 'location', { maxlength: 200, placeholder: 'University of Port Harcourt' })),
        field('How many exist in total, if known', text(S(), 'population_size', { inputmode: 'numeric', maxlength: 13, placeholder: '1200' })), field('How many you’ll include', text(S(), 'sample_size', { inputmode: 'numeric', maxlength: 13, placeholder: '150' })), field('How you’ll choose them', text(S(), 'sampling', { placeholder: 'Simple random sampling' })))],
      () => {
        const row = (l, v, i) => h('div', {}, h('dt', {}, l, ' ', h('button', { class: 'in-link', type: 'button', onclick: () => go(i) }, v ? 'Change' : 'Add')), h('dd', { text: v || 'Not filled in yet. You can do it later.' }));
        const vars = ['iv', 'dv', 'other'].flatMap((r) => S()[r].map((v) => `${v.name}, ${ROLES[r].toLowerCase()}${v.kind ? `, ${KINDS[v.kind].toLowerCase()}` : ''}`)).join('\n');
        return [h('dl', { class: 'rp-found' }, row('Title', X.title, 0), row('Type of study', S().design ? DESIGN[S().design] : '', 1), row('Objectives', S().objectives.join('\n'), 1), row('Research questions', S().questions.join('\n'), 1), row('Hypotheses', S().hypotheses.join('\n'), 1), row('Variables', vars, 2),
          row('Who and where', [S().population, S().location].filter(Boolean).join(', '), 3), row('How many you’ll include', String(S().sample_size || ''), 3))];
      }];
    const err = h('p', { class: 'in-err', role: 'alert', hidden: true });
    const wrong = (m) => { err.textContent = m; err.hidden = false; };
    const titled = () => X.title.trim().length >= 3;
    async function finish(e) {
      if (!titled()) { go(0); wrong('Give your project a working title. You can change it later.'); return; }
      e.target.disabled = true;
      try {
        const r = await post('/api/research/', { title: X.title, summary: X.summary, level: X.level, field: X.field, spec: S() });
        window.onbeforeunload = null; try { sessionStorage.removeItem(DRAFT); } catch (ex) { /* private window */ }
        location.href = `/research/${r.project.id}?new=1`;
      } catch (ex) { wrong(ex.message); e.target.disabled = false; }
    }
    function go(i) {
      step = i; err.hidden = true; const last = i === STEPS.length - 1, head = h('h2', { tabindex: -1, text: STEPS[i] });
      root.replaceChildren(h('form', { class: 'in-card rh-new', onsubmit: (e) => { e.preventDefault(); if (i === 0 && !titled()) { wrong('Give your project a working title. You can change it later.'); return; } if (!last) go(i + 1); } },
        h('p', { class: 'in-muted', text: `Step ${i + 1} of ${STEPS.length}${i > 0 && !last ? '. Everything here is optional' : ''}` }), head, ...pages[i](), err,
        h('div', { class: 'rh-foot' }, i ? h('button', { class: 'kz-btn kz-btn-soft', type: 'button', onclick: () => go(i - 1) }, 'Back') : h('button', { class: 'kz-btn kz-btn-soft', type: 'button', onclick: home }, 'Cancel'),
          last ? h('button', { class: 'kz-btn', type: 'button', onclick: finish }, 'Create project') : h('button', { class: 'kz-btn', type: 'submit' }, 'Next'),
          last ? null : h('button', { class: 'in-link', type: 'button', onclick: finish }, 'Create now, fill in the rest later'))));
      head.focus({ preventScroll: true }); window.scrollTo({ top: 0 });
    }
    go(step);
  }
  newBtn.addEventListener('click', () => { if (D) create(); });
  load().then(() => { if (new URLSearchParams(location.search).has('new')) create(); }).catch(() => root.replaceChildren(h('p', { class: 'in-err', text: 'Could not load. Reload the page to try again.' })));
})();
