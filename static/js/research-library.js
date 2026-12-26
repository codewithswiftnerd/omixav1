// Research project: find existing public data, look inside it, and add it unchanged. Used by research-data.js.
window.RLibrary = (function () {
  const { h, ask, post, toast, field } = RUI;
  const size = (n) => (n == null ? '' : n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
  const out = (href, label) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, label);

  function card(pid, reload, inside) {
    const U = `/api/research/${pid}`, results = h('div', {});
    const q = h('input', { class: 'qe-input', type: 'search', maxlength: 300, placeholder: 'For example: malaria parasite children Nigeria' });
    const go = h('button', { class: 'kz-btn kz-btn-sm' }, 'Search');
    const form = h('form', { onsubmit: async (e) => {
      e.preventDefault(); go.disabled = true; results.replaceChildren(h('p', { class: 'in-muted', role: 'status', text: 'Searching. This can take a few seconds.' }));
      const r = await Omixa.api(`${U}/search?${new URLSearchParams({ q: q.value, what: 'data' })}`).catch(() => ({ ok: false, json: {} }));
      go.disabled = false;
      if (!r.ok) { results.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'The search didn’t go through. Try again.' })); return; }
      draw(r.json.results, 6);
    } }, field('Topic', q), go);
    function draw(rows, n) {
      if (!rows.length) { results.replaceChildren(h('p', { class: 'in-muted', text: 'Nothing found. Try fewer or wider words, such as “malaria Nigeria”.' })); return; }
      results.replaceChildren(rows.some((s) => s.match && s.match.close) ? '' : h('p', { class: 'in-muted', text: 'No dataset mentions all your words. These mention some of them.' }), h('ul', { class: 'sr-list rl-list' }, rows.slice(0, n).map((s) => {
        const box = h('div', {});
        return h('li', {}, h('b', { text: s.title }), h('p', { class: 'sr-by', text: [s.authors.slice(0, 2).map((a) => a.family).join(', '), s.year, s.publisher].filter(Boolean).join(', ') }),
          s.match && s.match.lacks.length ? h('p', { class: 'sr-by', text: `Doesn’t mention ${s.match.lacks.map((w) => `“${w}”`).join(' or ')}.` }) : null,
          s.abstract ? h('details', { class: 'sr-abs' }, h('summary', {}, 'About this data'), h('p', { text: s.abstract })) : null,
          h('div', { class: 'sr-act' }, s.can_open ? h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => look(e, s.doi, box) }, 'See what’s inside') : h('span', { class: 'in-muted', text: 'Download it from its own page, then upload it here' }), s.url ? out(s.url, 'Open its page') : null), box);
      })), rows.length > n ? h('button', { class: 'in-link', type: 'button', onclick: () => draw(rows, n + 6) }, 'Show more') : '');
    }
    async function look(e, doi, box) {
      const b = e.target; b.disabled = true; box.replaceChildren(h('p', { class: 'in-muted', text: 'Opening…' }));
      const r = await Omixa.api(`${U}/library?${new URLSearchParams({ doi })}`).catch(() => ({ ok: false, json: {} }));
      b.disabled = false;
      if (!r.ok) { box.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'That didn’t open. Try again.' })); return; }
      const d = r.json.dataset;
      box.replaceChildren(h('div', { class: 'rd-check' }, h('p', { text: d.licence ? `Licence: ${d.licence}.` : 'No licence is stated. Ask the owner before you publish anything from it.' }),
        d.files.length ? h('ul', { class: 'rd-old' }, d.files.slice(0, 15).map((f) => { const pv = h('div', {}); return h('li', {}, h('span', {}, h('b', { text: f.name }), ` ${size(f.size)}`),
          f.why_not ? h('p', { class: 'sr-by', text: `${f.why_not}.` }) : h('div', { class: 'sr-act' }, h('button', { class: 'in-link', type: 'button', onclick: (ev) => peek(ev, doi, f, pv) }, 'Look at the first rows'), h('button', { class: 'in-link', type: 'button', onclick: (ev) => add(ev, doi, f) }, 'Add to my project')), pv); })) : h('p', { text: 'It has no files.' })));
    }
    async function peek(e, doi, f, box) {
      e.target.disabled = true; box.replaceChildren(h('p', { class: 'in-muted', text: 'Opening the file…' }));
      const r = await Omixa.api(`${U}/library?${new URLSearchParams({ doi, file: f.id })}`).catch(() => ({ ok: false, json: {} }));
      e.target.disabled = false;
      if (!r.ok) { box.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'That didn’t open. Try again.' })); return; }
      const p = r.json.preview, wide = p.columns.length > 12;
      box.replaceChildren(h('p', { class: 'sr-by', text: `${p.rows.toLocaleString()} rows, ${p.columns.length} columns${wide ? ' (first 12 shown)' : ''}.` }),
        h('div', { class: 'in-table-wrap' }, h('table', { class: 'in-table rl-peek' }, h('thead', {}, h('tr', {}, p.columns.slice(0, 12).map((c) => h('th', { text: c })))), h('tbody', {}, p.sample.map((row) => h('tr', {}, row.map((c) => h('td', { class: /^[-+]?[\d.,:/%\s-]+$/.test(String(c == null ? '' : c)) ? 'in-num' : null, text: c }))))))),
        wide ? h('details', { class: 'sr-abs' }, h('summary', {}, 'All column names'), h('p', { text: p.columns.join(', ') })) : '');
    }
    async function add(e, doi, f) {
      const b = e.target; b.disabled = true; b.textContent = 'Adding…';
      try { await post(`${U}/library`, { doi, file: f.id }); toast('Added, and saved in your sources.'); await reload(); }
      catch (ex) { toast(ex.message); b.disabled = false; b.textContent = 'Add to my project'; }
    }
    async function bank() {
      const r = await Omixa.api(`${U}/world-bank`);
      if (!r.ok) { toast(r.json.error || 'That didn’t open. Try again.'); return; }
      const tick = (v, l, on) => h('label', { class: 'in-check' }, h('input', { type: 'checkbox', value: v, checked: on }), l);
      const what = h('div', { class: 'rl-ticks' }, r.json.indicators.flatMap(([g, xs]) => [h('b', { text: g }), ...xs.map(([k, l]) => tick(k, l))]));
      const where = h('div', { class: 'rl-ticks' }, r.json.countries.map(([k, l]) => tick(k, l, k === 'NGA')));
      const from = h('input', { class: 'qe-input', inputmode: 'numeric', maxlength: 4, value: '2000' }), to = h('input', { class: 'qe-input', inputmode: 'numeric', maxlength: 4, value: r.json.to });
      const picked = (el) => [...el.querySelectorAll('input:checked')].map((i) => i.value);
      ask('World Bank figures', [h('p', { class: 'in-muted', text: 'Yearly figures for whole countries, exactly as the World Bank publishes them. Choose up to 8.' }), h('b', { text: 'Figures' }), what, h('b', { text: 'Countries' }), where, h('div', { class: 'rs-two' }, field('From year', from), field('To year', to))], 'Add to my project', async () => {
        const xs = picked(what); if (xs.length > 8) throw new Error('Choose up to 8 figures.');
        await post(`${U}/world-bank`, { indicators: xs, countries: picked(where), from: from.value, to: to.value }); toast('Added, and saved in your sources.'); await reload();
      });
    }
    return h(inside ? 'div' : 'section', { class: inside ? null : 'in-card' }, inside ? null : h('h2', { text: 'Find data for my project' }),
      h('p', { class: 'in-muted', text: 'Can’t collect your own? Use data other researchers have shared. Omixa adds it with the values unchanged and writes the reference. Ask your supervisor first if existing data is allowed.' }), form,
      h('p', { class: 'sr-other' }, 'Need yearly figures for a country? ', h('button', { class: 'in-link', type: 'button', onclick: bank }, 'Choose World Bank figures'), '.'), results);
  }
  return { card };
})();
