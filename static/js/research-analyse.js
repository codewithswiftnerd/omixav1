// Research project: run an analysis, see its checks and chart, and keep the results. Used by research-project.js.
window.RAnalyse = (function () {
  const { h, ask, post, toast, field, day } = RUI;
  const TOOLS = {
    frequencies: { label: 'How often each answer came up', args: [['col', 'Question']] },
    crosstab: { label: 'Are two answers related? (cross-tab, chi-square)', args: [['row', 'First question'], ['col', 'Second question']] },
    compare_groups: { label: 'Do groups differ on a score? (t-test, ANOVA)', args: [['group', 'Groups'], ['value', 'Score (numbers)']] },
    paired: { label: 'Did the same people change? (before and after)', args: [['before', 'Before (numbers)'], ['after', 'After (numbers)']] },
    correlation: { label: 'Do two scores move together? (correlation)', args: [['x', 'First score'], ['y', 'Second score']] },
    linear: { label: 'What explains a score? (linear regression)', args: [['outcome', 'Outcome (numbers)']], many: ['predictors', 'What might explain it'] },
    logistic: { label: 'What explains a yes or no? (logistic regression)', args: [['outcome', 'Outcome (two answers)']], many: ['predictors', 'What might explain it'] },
    reliability: { label: 'Do my questions hold together? (Cronbach’s alpha)', args: [], many: ['items', 'Questions that measure the same thing'] },
  };
  const value = (c, name) => (c == null ? '' : name === 'p' && typeof c === 'number' ? (c < 0.001 ? '< .001' : c.toFixed(3).replace('0.', '.')) : typeof c === 'number' ? c.toLocaleString(undefined, { maximumFractionDigits: 3 }) : c);
  const table = (cols, rows) => h('div', { class: 'in-table-wrap' }, h('table', { class: 'in-table' }, h('thead', {}, h('tr', {}, cols.map((c) => h('th', { text: c })))),
    h('tbody', {}, rows.map((row) => h('tr', {}, row.map((c, i) => h('td', { class: i ? 'in-num' : null, text: value(c, cols[i]) })))))));

  function show(body, P, ctx) {
    const { pid, owner, go, changed, objectives } = ctx, U = `/api/research/${pid}`;
    if (!P.datasets.length) { body.append(h('div', { class: 'in-card' }, h('p', { text: 'Add a dataset first.' }), owner ? h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: () => go('data') }, 'Open Data') : null)); return; }
    const ds = h('select', { class: 'qe-input' }, P.datasets.map((d) => h('option', { value: d.id, selected: d.id === P.pick }, d.name + (d.version > 1 ? `, version ${d.version}` : ''))));
    const tool = h('select', { class: 'qe-input' }, Object.entries(TOOLS).map(([k, t]) => h('option', { value: k }, t.label + (P.tools[k] ? '' : ' (Pro)'))));
    const argBox = h('div', {}), out = h('div', {}), kept = h('div', {});
    let vars = [], runs = [];
    const kind = (v) => (v.kind === 'numeric' ? 'numbers' : v.kind === 'likert' ? 'scale' : v.kind === 'categorical' ? 'groups' : v.kind);
    async function loadVars() {
      const r = await Omixa.api(`${U}/datasets/${ds.value}/variables`);
      vars = r.ok ? r.json.variables.filter((v) => (v.kind !== 'identifier' && v.kind !== 'text') || v.distinct <= 30) : [];
      drawArgs();
    }
    function drawArgs() {
      const t = TOOLS[tool.value];
      argBox.replaceChildren(h('div', { class: 'rs-two' }, t.args.map(([k, label]) => field(label, h('select', { class: 'qe-input', 'data-arg': k }, vars.map((v) => h('option', { value: v.name }, `${v.name} (${kind(v)})`)))))),
        ...(t.many ? [h('fieldset', { class: 'ra-many', 'data-many': t.many[0] }, h('legend', { text: t.many[1] }), vars.map((v) => h('label', { class: 'in-check' }, h('input', { type: 'checkbox', value: v.name }), `${v.name} (${kind(v)})`)))] : []));
      const sels = argBox.querySelectorAll('select'); if (sels[1] && sels[1].options.length > 1) sels[1].selectedIndex = 1;
    }
    ds.onchange = loadVars; tool.onchange = drawArgs;
    const run = h('button', { class: 'kz-btn', type: 'button', onclick: async () => {
      if (!P.tools[tool.value]) { out.replaceChildren(h('div', { class: 'in-card' }, h('p', {}, 'This test comes with Omixa Pro. Frequencies and cross-tabs are free.'), h('a', { class: 'kz-btn kz-btn-sm', href: '/pricing' }, 'See Pro'))); return; }
      const args = {}; argBox.querySelectorAll('select').forEach((s) => { args[s.dataset.arg] = s.value; });
      const many = argBox.querySelector('[data-many]'); if (many) args[many.dataset.many] = [...many.querySelectorAll('input:checked')].map((i) => i.value);
      run.disabled = true;
      const r = await Omixa.api(`${U}/datasets/${ds.value}/analyse`, { method: 'POST', body: { tool: tool.value, args } }).catch(() => ({ ok: false, json: {} }));
      run.disabled = false;
      if (!r.ok) { out.replaceChildren(h('div', { class: 'in-card' }, h('p', { class: 'in-err', text: r.json.error || 'Could not run that. Try again.' }))); return; }
      out.replaceChildren(result(r.json.run)); changed(); loadRuns();
    } }, 'Run');
    body.append(h('section', { class: 'in-card' }, h('h2', { text: 'Run an analysis' }),
      h('p', { class: 'in-muted', text: 'Omixa checks whether the test suits your data and explains the result in plain words. Every result is kept below. Check them with your supervisor.' }),
      h('div', { class: 'rs-two' }, field('Dataset', ds), field('What do you want to know?', tool)), argBox, run), out, kept);
    loadVars(); loadRuns();

    async function loadRuns() {
      const r = await Omixa.api(`${U}/runs`).catch(() => ({ ok: false }));
      if (!r.ok) { kept.replaceChildren(h('p', { class: 'in-err', text: 'Your saved results didn’t load. Reload the page to try again.' })); return; }
      runs = r.json.runs; drawRuns();
    }
    const STATE = { now: '', old: 'From an earlier version of the data, so it’s left out of your write-up', gone: 'Its dataset was removed, so it’s left out of your write-up' };
    function drawRuns() {
      if (!runs.length) { kept.replaceChildren(); return; }
      kept.replaceChildren(h('section', { class: 'in-card' }, h('h2', { text: `Saved results (${runs.length})` }), h('ul', { class: 'sr-list' }, runs.map((x) => {
        const sim = x.result.simulated;
        return h('li', {}, h('b', { text: x.result.title }), h('p', { class: 'sr-by', text: `${(x.result.test || {}).name || 'Frequencies'}, ${x.dataset_name}${x.version > 1 ? `, version ${x.version}` : ''}. ${day(x.ran_at)}.` }),
          sim ? h('p', { class: 'sr-by', text: 'Simulated practice data. It never goes in your write-up.' }) : STATE[x.state] ? h('p', { class: 'sr-by', text: `${STATE[x.state]}.` }) : null,
          owner && !sim && x.state === 'now' ? h('div', { class: 'ra-use' }, h('label', { class: 'in-check' }, h('input', { type: 'checkbox', checked: x.in_report, onchange: (e) => change(e, x, { in_report: e.target.checked }) }), 'Use in my write-up'),
            objectives.length ? h('select', { class: 'qe-input', 'aria-label': 'Objective it answers', onchange: (e) => change(e, x, { objective: e.target.value }) }, h('option', { value: '' }, 'Which objective does it answer?'), objectives.map((o) => h('option', { value: o, selected: o === x.objective }, o))) : null) : null,
          h('div', { class: 'sr-act' }, h('button', { class: 'in-link', type: 'button', onclick: () => { out.replaceChildren(result(x)); out.scrollIntoView({ block: 'start' }); } }, 'Open'),
            x.state === 'old' ? h('button', { class: 'in-link', type: 'button', onclick: (e) => again(e, x) }, 'Run it on the current data') : null,
            owner ? h('button', { class: 'in-link', type: 'button', onclick: () => ask('Remove this result?', [h('p', { text: 'Your data isn’t affected, and you can run it again.' })], 'Remove', async () => { await post(`${U}/runs/${x.id}/remove`); await loadRuns(); }) }, 'Remove') : null));
      }))));
    }
    async function change(e, x, patch) {
      e.target.disabled = true;
      try { Object.assign(x, (await post(`${U}/runs/${x.id}`, patch)).run); changed(); } catch (ex) { toast(ex.message); drawRuns(); }
      e.target.disabled = false;
    }
    async function again(e, x) {
      e.target.disabled = true;
      try { const r = await post(`${U}/datasets/${x.dataset}/analyse`, { tool: x.tool, args: x.args }); out.replaceChildren(result(r.run)); out.scrollIntoView({ block: 'start' }); changed(); await loadRuns(); }
      catch (ex) { toast(ex.message); e.target.disabled = false; }
    }

    function result(x) {
      const r = x.result, chart = `${U}/runs/${x.id}/chart.png`, WORD = { true: 'Holds', false: 'Doesn’t hold', null: 'Up to you' };
      return h('section', { class: 'in-card rs-result' }, h('div', { class: 'rs-result-head' }, h('h2', { text: r.title }), h('span', { class: 'in-pill', text: r.simulated ? 'Simulated' : 'Automated' })), r.simulated ? h('p', { class: 'rs-warn', text: r.warnings[0] }) : null,
        table(r.columns, r.rows), h('p', { class: 'rs-reading', text: r.reading }), r.use ? h('p', {}, h('b', { text: r.use })) : null,
        r.extra ? h('div', { class: 'ra-extra' }, h('b', { text: r.extra.title }), table(r.extra.columns, r.extra.rows)) : null,
        r.chart ? h('figure', { class: 'ra-chart' }, h('img', { src: chart, alt: `Chart: ${r.title}`, loading: 'lazy' }), h('figcaption', {}, h('a', { href: `${chart}?save=1` }, 'Download the chart'))) : null,
        (r.checks || []).length ? h('div', { class: 'ra-checks' }, h('b', { text: 'Does this test suit your data?' }), h('dl', {}, r.checks.map((c) => h('div', { class: c.ok === false ? 'is-bad' : null }, h('dt', { text: WORD[c.ok] }), h('dd', { text: c.text }))))) : null,
        ...(r.warnings || []).slice(r.simulated ? 1 : 0).map((w) => h('p', { class: 'rs-warn', text: w })), h('p', { class: 'in-muted', text: r.note }),
        h('p', { class: 'rs-learn' }, 'Not sure how to report this? ', h('button', { class: 'in-link', type: 'button', onclick: () => go('help') }, 'Ask a specialist'), '.'));
    }
  }
  return { show };
})();
