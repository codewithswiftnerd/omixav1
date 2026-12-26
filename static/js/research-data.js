// Research project: data. Add it, keep every version, check it against the study, clean it, or make practice data.
window.RData = (function () {
  const { h, ask, post, toast, field, day } = RUI;
  const KIND = { questionnaire: 'from a questionnaire', cleaned: 'cleaned in Omixa', upload: 'uploaded', simulated: 'made by Omixa', library: 'from a public library', connection: 'from a connected form' };
  const many = (n, w) => `${Number(n || 0).toLocaleString()} ${w}${n === 1 ? '' : 's'}`;
  const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
  async function send(path, file) {
    const fd = new FormData(); fd.append('file', file);
    const r = await fetch(path, { method: 'POST', body: fd, credentials: 'include' });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'The file didn’t upload. Try again.');
    return j;
  }

  function show(body, P, ctx) {
    const { pid, owner, go, reload } = ctx;
    const U = `/api/research/${pid}`;
    const busy = async (e, fn, said) => { e.target.disabled = true; try { await fn(); if (said) toast(said); await reload(); } catch (ex) { toast(ex.message); e.target.disabled = false; } };
    const q = new URLSearchParams(location.search), at = (k) => { const v = q.get(k); if (v) { const u = new URL(location.href); u.searchParams.delete(k); window.history.replaceState(null, '', u); } return v; };
    const list = h('section', { class: 'in-card' }, h('h2', { text: 'Your datasets' }), P.datasets.length ? h('ul', { class: 'sr-list' }, P.datasets.map(item))
      : h('p', { class: 'in-muted', text: owner ? 'No data yet. Choose how you want to add it below.' : 'No data yet.' }));
    body.append(list); if (owner) body.append(adder());
    const review = at('review'), just = at('added');
    if (review) { const d = P.datasets.find((x) => x.id === review); if (d) bring(d); }
    if (just && P.datasets.length) toast('Added to this project.');

    function adder() {
      const file = h('input', { type: 'file', accept: '.csv,.xlsx,.xls', class: 'rs-file', 'aria-label': 'Choose a file' });
      const forms = [...P.questionnaires.map((x) => [`q:${x.id}`, `${x.title || 'Untitled'} (${many(x.responses, 'response')})`]), ...(P.connections || []).map((c) => [`c:${c.id}`, `${c.name || 'Connected form'}, ${c.provider === 'google' ? 'Google Forms' : 'KoboToolbox'} (${many(c.rows, 'response')})`])];
      const sel = h('select', { class: 'qe-input', 'aria-label': 'Form' }, h('option', { value: '' }, 'Choose a form'), forms.map(([v, l]) => h('option', { value: v }, l)));
      const use = (e) => { const [k, id] = [sel.value.slice(0, 1), sel.value.slice(2)]; if (!id) return;
        const had = P.datasets.find((d) => d.live && d.live.id === id); if (had) { bring(had); return; }
        busy(e, () => post(`${U}/datasets`, k === 'q' ? { questionnaire: id } : { connection: id }), 'Added.'); };
      const way = (title, open, ...kids) => h('details', { class: 'rw-part', open }, h('summary', {}, h('b', { text: title })), ...kids);
      return h('section', { class: 'in-card' }, h('h2', { text: P.datasets.length ? 'Add more data' : 'Add data' }),
        way('Upload a file', !P.datasets.length, h('p', { class: 'in-muted', text: 'CSV or Excel, up to 25 MB.' }), h('div', { class: 'in-inline' }, file, h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: (e) => file.files[0] && busy(e, () => send(`${U}/datasets`, file.files[0]), 'Added.') }, 'Upload'))),
        way('Use responses from a form', false, forms.length ? [h('p', { class: 'in-muted', text: 'Later responses can be brought in when you’re ready. Omixa never changes the form.' }), sel, h('button', { class: 'kz-btn kz-btn-sm rd-use', type: 'button', onclick: use }, 'Add responses')] : h('p', { class: 'in-muted', text: 'You have no forms with Omixa yet.' }),
          h('p', { class: 'sr-other' }, h('a', { href: '/questionnaires' }, 'Build a questionnaire'), ' or ', h('a', { href: '/connect' }, 'connect Google Forms or KoboToolbox'), '.')),
        way('Find data other researchers have shared', false, RLibrary.card(pid, reload, true)),
        way('Make practice data', false, h('p', { class: 'in-muted', text: 'Try your analysis before the real responses arrive. It’s always marked as simulated.' }), h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: practice }, 'Make practice data')));
    }

    function item(d) {
      const v = d.versions[0], older = d.versions.slice(1), report = h('div', { role: 'status' }), had = (k) => d.versions.some((x) => x.kind === k);
      const state = d.simulated ? 'Simulated' : v.cleaning || v.kind === 'cleaned' ? 'Cleaned' : 'Original';
      const from = d.simulated ? null : d.origin === 'existing' ? `Already existed: ${d.origin_note}` : d.origin === 'collected' ? `Collected for this study${d.origin_note ? `: ${d.origin_note}` : ''}` : null;
      const where = d.live ? { questionnaire: 'Omixa questionnaire', connection: d.live.provider === 'google' ? 'Google Forms' : 'KoboToolbox' }[d.live.kind] : had('library') ? 'Public data' : null;
      const open = (e, fn) => { const on = report.dataset.on === fn.name; report.replaceChildren(); report.dataset.on = on ? '' : fn.name; if (!on) fn(e, d, report); };
      return h('li', {}, h('div', { class: 'rd-head' }, h('b', { text: d.name }), h('span', { class: 'rd-tags' }, h('span', { class: 'in-pill is-none', text: state }), older.length ? h('span', { class: 'in-pill is-none', text: `Version ${d.version}` }) : null, where ? h('span', { class: 'in-pill is-none', text: where }) : null)),
        h('p', { class: 'sr-by', text: `${many(d.rows, 'row')}, ${many(v.ncols, 'column')}. Updated ${day(v.added_at)}.` }),
        d.simulated ? h('p', { class: 'rs-warn' }, 'Simulated. These are not real responses, so don’t report them as findings.',
          d.simulation ? h('details', { class: 'sr-abs' }, h('summary', {}, 'How it was made'), h('p', { text: `${d.simulation.summary.join('. ')}. Seed ${d.simulation.seed}.` })) : null) : null,
        ...ctx.attention.filter((a) => a.dataset === d.id).map((a) => h('div', { class: 'rd-do' }, h('span', { text: a.short || a.text }), h('button', { class: 'in-link', type: 'button', onclick: (e) => (a.kind === 'responses' ? bring(d) : a.kind === 'results' ? go('analyse') : open(e, vars)) }, a.action))),
        owner && d.clean_again ? h('div', { class: 'rd-do' }, h('span', { text: 'You cleaned the version before this one.' }), h('button', { class: 'in-link', type: 'button', onclick: (e) => busy(e, () => post(`${U}/datasets/${d.id}/clean-again`), 'Cleaned. Check what changed below.') }, 'Clean this one the same way')) : null,
        d.cleaning_sent && owner ? h('p', { class: 'rd-note', text: 'You opened this in the cleaner. When it’s cleaned, choose “Add to a research project” there and it comes back here as a new version.' }) : null,
        h('div', { class: 'sr-act' }, h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: () => { P.pick = d.id; go('analyse'); } }, 'Analyse'),
          owner ? h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => open(e, view) }, 'View') : null,
          owner ? h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => clean(e, d) }, 'Clean') : null,
          h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => open(e, check) }, 'Check quality'),
          h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => open(e, vars) }, 'Your variables')),
        report,
        h('details', { class: 'sr-abs' }, h('summary', {}, 'Where this data came from'),
          from ? h('p', { text: from + (d.library && d.library.licence ? `. Licence: ${d.library.licence}` : d.library ? '. No licence is stated, so ask the owner before you publish from it' : '') + '.' }) : d.simulated ? null : h('p', { text: 'You haven’t said where this came from.' }),
          owner && !d.simulated ? h('button', { class: 'in-link rd-in', type: 'button', onclick: () => origin(d) }, d.origin ? 'Edit this' : 'Add it') : null,
          h('ul', { class: 'rd-old' }, d.versions.map((o) => h('li', {}, h('span', {}, `Version ${o.n}: ${many(o.rows, 'row')}, ${KIND[o.kind] || 'added'}, ${day(o.added_at)}${o === v ? ' (in use)' : ''}`), changed(o),
            owner ? h('div', { class: 'sr-act' }, h('a', { href: `${U}/datasets/${d.id}/versions/${o.n}/download` }, 'Download'), o === v ? null : h('button', { class: 'in-link', type: 'button', onclick: (e) => busy(e, () => post(`${U}/datasets/${d.id}/versions`, { use: o.n }), `Now using version ${o.n} again.`) }, 'Go back to this')) : null)))),
        owner ? h('div', { class: 'sr-act' }, d.live ? h('button', { class: 'in-link', type: 'button', onclick: () => bring(d) }, 'Look for new responses') : null, h('button', { class: 'in-link', type: 'button', onclick: () => update(d) }, 'Add a newer file'), h('a', { href: `${U}/datasets/${d.id}/download` }, 'Download'),
          h('button', { class: 'in-link', type: 'button', onclick: () => ask('Remove this dataset?', [h('p', { text: older.length ? `All ${d.versions.length} versions are deleted. This can’t be undone.` : 'It can’t be undone.' })], 'Remove', async () => { await post(`${U}/datasets/${d.id}/remove`); await reload(); }) }, 'Remove')) : null);
    }

    // ---------------------------------------------------------------- new responses: look first, then bring them in
    async function bring(d) {
      ask('New responses', [h('p', { class: 'in-muted', role: 'status', text: 'Comparing with the form…' })], 'Close', async () => {});
      const dlg = document.getElementById('inDialog'), r = await Omixa.api(`${U}/datasets/${d.id}/waiting`).catch(() => ({ ok: false, json: {} }));
      if (!dlg.open) return;
      dlg.close();
      if (!r.ok) { ask('New responses', [h('p', { class: 'in-err', text: r.json.error || 'Omixa couldn’t reach the form. Try again.' })], 'Close', async () => {}); return; }
      const w = r.json, c = w.changes;
      if (!c) { ask('No new responses', [h('p', { text: 'You already have everything that’s in the form.' })], 'Close', async () => {}); return; }
      const same = h('input', { type: 'checkbox', checked: true });
      ask('Bring in the new responses?', [h('p', { text: `The form now has ${many(c.total, 'response')}. Since last time:` }), h('ul', { class: 'rp-list' }, c.lines.map((t) => h('li', { text: t }))),
        w.google && c.gone ? h('p', { class: 'in-muted', text: 'Google Forms has no response numbers. An edited response shows as one gone and one new.' }) : null,
        h('p', { class: 'rd-gap', text: `This becomes version ${w.version + 1}. Version ${w.version} is kept, and you can go back to it.` }),
        w.results.length ? h('p', { text: `${w.results.length === 1 ? 'One saved result uses' : `${w.results.length} saved results use`} version ${w.version}. ${w.results.length === 1 ? 'It stays as it is' : 'They stay as they are'}, and you can run ${w.results.length === 1 ? 'it' : 'them'} again on the new data.` }) : null,
        w.clean_again ? h('label', { class: 'in-check' }, same, 'Then clean it with the choices I used last time') : null], 'Bring them in', async () => {
        await post(`${U}/datasets/${d.id}/versions`, { refresh: true });
        let said = 'New responses added.';
        if (w.clean_again && same.checked) { try { await post(`${U}/datasets/${d.id}/clean-again`); said = 'New responses added and cleaned.'; } catch (ex) { said = `New responses added, but not cleaned. ${ex.message}`; } }
        toast(said); await reload();
      });
    }

    // ---------------------------------------------------------------- which column is which variable
    async function vars(e, d, box) {
      box.replaceChildren(h('p', { class: 'in-muted', text: 'Loading…' }));
      const r = await Omixa.api(`${U}/datasets/${d.id}/match`).catch(() => ({ ok: false, json: {} }));
      if (!r.ok) { box.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'This didn’t load. Try again.' })); return; }
      drawVars(r.json, d, box);
    }
    function drawVars(M, d, box) {
      if (!M.has_variables) { box.replaceChildren(h('div', { class: 'rd-check' }, h('p', {}, 'List your variables in ', h('button', { class: 'in-link rd-in', type: 'button', onclick: () => go('details') }, 'Study design'), ' and Omixa can match them to the columns here.'))); return; }
      const SAY = { confirmed: 'You confirmed this', suggested: 'Omixa’s guess. Check it', none: 'No column looks like this', absent: 'You said it isn’t in this data', gone: 'Its column is missing' };
      const GOAL = { ready: 'Has the data it needs', check: 'Check these first', missing: 'Missing data', unlinked: 'Not linked yet' };
      const sel = M.variables.map((x) => h('select', { class: 'qe-input', 'aria-label': `Column for ${x.name}`, disabled: !owner, 'data-var': x.name }, x.state === 'none' || x.state === 'gone' ? h('option', { value: '?', selected: true }, 'Choose a column') : null, h('option', { value: '', selected: x.state === 'absent' }, 'It isn’t in this data'), M.columns.map((c) => h('option', { value: c.name, selected: c.name === x.column }, c.name))));
      const save = async (e, data, said) => { e.target.disabled = true; try { const m = await post(`${U}/datasets/${d.id}/match`, data); toast(said); drawVars(m, d, box); ctx.changed(); } catch (ex) { toast(ex.message); e.target.disabled = false; } };
      box.replaceChildren(h('div', { class: 'rd-check' }, h('b', { text: 'Your variables in this data' }), h('p', { class: 'in-muted', text: 'Similar names aren’t always the same thing, so check each one.' }),
        h('ul', { class: 'rd-match' }, M.variables.map((x, i) => h('li', {}, h('div', {}, h('b', { text: x.name }), h('small', { text: `${x.role_label}. ${SAY[x.state]}.` })), sel[i], x.problem ? h('p', { class: 'rd-bad', text: x.problem }) : null))),
        owner ? h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: (e) => save(e, { variables: sel.filter((s) => s.value !== '?').map((s) => ({ var: s.dataset.var, column: s.value })) }, 'Saved.') }, M.to_confirm ? 'Confirm these' : 'Save') : null,
        M.has_objectives ? [h('b', { class: 'rd-gap', text: 'Can this data answer your objectives?' }), h('ul', { class: 'rd-match' }, M.objectives.map((o) => {
          const ticks = M.variables.map((x) => h('label', { class: 'in-check' }, h('input', { type: 'checkbox', value: x.name, checked: o.vars.includes(x.name) }), x.name));
          return h('li', {}, h('div', {}, h('b', { text: o.objective }), h('small', { text: `${GOAL[o.state]}${o.vars.length ? `. Uses ${o.vars.join(', ')}` : ''}${o.vars.length && !o.confirmed ? ' (Omixa’s guess from the wording)' : ''}.` })),
            o.notes.length ? h('ul', { class: 'rp-list' }, o.notes.map((t) => h('li', { text: t }))) : null,
            owner ? h('details', { class: 'sr-abs' }, h('summary', {}, 'Choose its variables'), ...ticks, h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => save(e, { aims: [{ objective: o.objective, vars: ticks.map((t) => t.querySelector('input')).filter((i) => i.checked).map((i) => i.value) }] }, 'Saved.') }, 'Save')) : null);
        }))] : null));
    }
    async function view(e, d, box) {
      box.replaceChildren(h('p', { class: 'in-muted', text: 'Opening…' }));
      const r = await Omixa.api(`${U}/datasets/${d.id}/rows`).catch(() => ({ ok: false, json: {} }));
      if (!r.ok) { box.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'This didn’t open. Try again.' })); return; }
      const x = r.json;
      box.replaceChildren(h('div', { class: 'rd-check' }, h('p', { class: 'in-muted', text: `The first ${many(x.rows.length, 'row')} of ${x.total.toLocaleString()}.` }), h('div', { class: 'in-table-wrap', tabindex: 0, role: 'region', 'aria-label': `First rows of ${d.name}` }, h('table', { class: 'in-table rl-peek' }, h('thead', {}, h('tr', {}, x.columns.map((c) => h('th', { text: c })))), h('tbody', {}, x.rows.map((row) => h('tr', {}, row.cells.map((c) => h('td', { class: /^[-+]?[\d.,:/%\s-]+$/.test(String(c == null ? '' : c)) ? 'in-num' : null, text: c })))))))));
    }
    function changed(v) {
      const c = v.cleaning, lines = c ? c.fixed : v.what;
      if (!lines.length && !(c && c.left.length)) return null;
      return h('div', { class: 'rd-changed' }, h('span', { text: c ? `Cleaning changed this${c.before != null && c.after != null ? ` (quality score ${c.before} to ${c.after})` : ''}:` : v.kind === 'questionnaire' || v.kind === 'connection' ? 'What came in:' : 'Compared with the version before:' }),
        h('ul', { class: 'rp-list' }, (lines.length ? lines : ['Nothing needed fixing']).map((t) => h('li', { text: t }))), c && c.left.length ? h('span', { text: `Left for you: ${c.left.join(' ')}` }) : null);
    }
    async function check(e, d, box) {
      box.replaceChildren(h('p', { class: 'in-muted', text: 'Checking…' }));
      const r = await Omixa.api(`${U}/datasets/${d.id}/check`).catch(() => ({ ok: false, json: {} }));
      if (!r.ok) { box.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'The check didn’t finish. Try again.' })); return; }
      const c = r.json.check, bad = c.study.filter((x) => !x.ok), good = c.study.filter((x) => x.ok), list = (t, xs) => (xs.length ? [h('b', { text: t }), h('ul', { class: 'rp-list' }, xs.map((x) => h('li', { text: x.text || x })))] : []);
      box.replaceChildren(h('div', { class: 'rd-check' }, c.score != null ? h('p', { text: `Quality score: ${c.score} out of 100.` }) : null, ...list('Doesn’t match your study design', bad), ...list('Matches your study design', good),
        c.has_details ? null : h('p', {}, 'Write your ', h('button', { class: 'in-link rd-in', type: 'button', onclick: () => go('details') }, 'study design'), ' and Omixa can compare the data with your plan.'),
        ...list('Worth a look', c.look), c.look.length || bad.length ? null : h('p', { text: 'Nothing unusual found.' }), c.private ? h('p', { class: 'rs-warn', text: c.private }) : null, h('p', { class: 'in-muted', text: 'Checking never changes your data.' })));
    }
    async function clean(e, d) {
      e.target.disabled = true;
      try { const r = await post(`${U}/datasets/${d.id}/clean`); try { sessionStorage.setItem('omx-clean-for', pid); } catch (ex) { /* private window */ } location.href = r.url; }
      catch (ex) { toast(ex.message); e.target.disabled = false; }
    }
    function update(d) {
      const file = h('input', { type: 'file', accept: '.csv,.xlsx,.xls', class: 'rs-file' });
      ask('Add a newer version', [h('p', { class: 'in-muted', text: 'The version you have now is kept, and you can go back to it.' }),
        field('Choose a file', file)], 'Upload', async () => {
        if (!file.files[0]) throw new Error('Choose a file first.');
        await send(`${U}/datasets/${d.id}/versions`, file.files[0]); toast('New version added.'); await reload();
      });
    }
    function origin(d) {
      const o = h('select', { class: 'qe-input' }, [['collected', 'I collected it for this study'], ['existing', 'It already existed']].map(([k, l]) => h('option', { value: k, selected: k === d.origin }, l)));
      const note = h('input', { class: 'qe-input', maxlength: 300, value: d.origin_note || '', placeholder: 'For example: NBS, Labour Force Survey 2023' });
      ask('Where did this data come from?', [field('Source', o), field('Who published it, or how you collected it', note)], 'Save', async () => { await post(`${U}/datasets/${d.id}/origin`, { origin: o.value, note: note.value }); toast('Saved.'); await reload(); });
    }

    // ---------------------------------------------------------------- practice data
    async function practice() {
      const r = await Omixa.api(`${U}/simulate`);
      if (!r.ok) { toast(r.json.error || 'That didn’t open. Try again.'); return; }
      const D = r.json, box = h('div', { class: 'rd-vars' });
      const small = (label, v, cls) => { const i = h('input', { class: 'qe-input', value: v == null ? '' : v, inputmode: 'decimal' }); i.dataset.k = cls; return field(label, i); };
      const row = (v) => {
        const name = h('input', { class: 'qe-input', value: v.name || '', maxlength: 120, 'data-k': 'name', oninput: () => names() });
        const kind = h('select', { class: 'qe-input', 'data-k': 'kind', onchange: () => draw() }, [['numbers', 'Numbers'], ['groups', 'Groups'], ['scale', 'Rating scale']].map(([k, l]) => h('option', { value: k, selected: k === v.kind }, l)));
        const more = h('div', {});
        const draw = () => more.replaceChildren(...(kind.value === 'numbers' ? [h('div', { class: 'rd-four' }, small('Lowest', v.min ?? 0, 'min'), small('Highest', v.max ?? 100, 'max'), small('Average', v.mean ?? 50, 'mean'), small('Spread', v.sd ?? 15, 'sd'), small('Decimals', v.decimals ?? 0, 'decimals'))]
          : kind.value === 'groups' ? [field('Groups, separated by commas', h('input', { class: 'qe-input', value: v.options || 'Group A, Group B', 'data-k': 'options', placeholder: 'Female = 60, Male = 40' }))]
            : [field('Scale', h('select', { class: 'qe-input', 'data-k': 'scale' }, D.scales.map(([k, l]) => h('option', { value: k, selected: k === v.scale }, l))))]));
        const el = h('div', { class: 'rd-var' }, h('div', { class: 'rs-two' }, field('Variable', name), field('Type', kind)), more, h('button', { class: 'in-link', type: 'button', onclick: () => { el.remove(); names(); } }, 'Remove'));
        draw(); return el;
      };
      const a = h('select', { class: 'qe-input' }), b = h('select', { class: 'qe-input' });
      const how = h('select', { class: 'qe-input' }, h('option', { value: '' }, 'Leave everything unrelated'), D.strengths.flatMap((s) => [h('option', { value: `${s} up` }, `A ${s} link, both go up`), h('option', { value: `${s} down` }, `A ${s} link, one goes down`)]));
      const read = () => [...box.children].map((el) => Object.fromEntries([...el.querySelectorAll('[data-k]')].map((i) => [i.dataset.k, i.value.trim()])));
      const names = () => { const n = read().map((v) => v.name).filter(Boolean); [a, b].forEach((s, k) => { const was = s.value; s.replaceChildren(...n.map((x) => h('option', { value: x }, x))); s.value = n.includes(was) ? was : n[k] || n[0] || ''; }); };
      (D.variables.length ? D.variables : [{ name: '', kind: 'numbers' }]).forEach((v) => box.append(row(v)));
      names();
      const n = h('input', { class: 'qe-input', value: D.n, inputmode: 'numeric' }), seed = h('input', { class: 'qe-input', inputmode: 'numeric', placeholder: 'Leave blank' });
      ask('Make practice data', [h('p', { class: 'in-muted', text: 'Omixa makes up random rows so you can try your analysis early. Every row is marked SIMULATED. It never counts as your real data.' }),
        field('How many rows', n), box, h('button', { class: 'in-link rd-add', type: 'button', onclick: () => { box.append(row({ name: '', kind: 'numbers' })); names(); } }, 'Add a variable'),
        field('Should two of them be related?', how), h('div', { class: 'rs-two' }, field('First', a), field('Second', b)), field('Seed (type an old one to get the same rows again)', seed)], 'Make it', async () => {
        const [strength, direction] = how.value.split(' ');
        await post(`${U}/simulate`, { n: n.value, seed: seed.value.trim(), variables: read(), links: strength ? [{ a: a.value, b: b.value, strength, direction }] : [] }); toast('Practice data added.'); await reload();
      });
    }
  }
  return { show };
})();
