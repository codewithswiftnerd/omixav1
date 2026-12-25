// Research project: find published work, keep sources, and get the reference list. Used by research-project.js.
window.RSources = (function () {
  const { h, ask, post, toast, field, day } = RUI;
  const STYLE = 'omx-ref-style';
  const get = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const put = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private window */ } };
  const people = (a) => (a.length > 3 ? `${a[0].family} and ${a.length - 1} others` : a.map((x) => x.family).join(', '));
  const facts = (s) => [people(s.authors), s.year, s.container || s.publisher].filter(Boolean).join(', ');
  const out = (href, label) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, label);
  let last = null;                                   // the last search, kept while the page is open

  function abstract(s) {
    if (!s.abstract) return null;
    return h('details', { class: 'sr-abs' }, h('summary', {}, s.type === 'dataset' ? 'About this data' : 'Read the abstract'), h('p', { text: s.abstract }));
  }
  const withdrawn = (s) => (s.retracted ? h('p', { class: 'rs-warn', text: 'This paper has been retracted. Don’t rely on its findings.' }) : null);

  async function show(body, ctx) {
    const { pid } = ctx;
    const box = h('div', {}, h('p', { class: 'in-muted', text: 'Loading…' }));
    body.append(box);
    let V = null, style = get(STYLE) || 'apa';
    async function load() {
      const r = await Omixa.api(`/api/research/${pid}/sources?style=${encodeURIComponent(style)}`);
      if (!r.ok) throw new Error(r.json.error || 'Could not load your sources. Reload the page to try again.');
      V = r.json;
    }
    const refresh = async () => { await load(); drawSaved(); drawResults(); ctx.changed(); };
    try { await load(); } catch (e) { box.replaceChildren(h('p', { class: 'in-err', text: e.message })); return; }
    const owner = V.role === 'owner';
    const results = h('div', {}), saved = h('div', {});
    box.replaceChildren(...(owner ? [finder(), results] : []), saved);
    drawSaved(); drawResults();

    // ---------------------------------------------------------------- finding
    function finder() {
      const S = ctx.spec || { iv: [], dv: [], population: '' };
      const start = last && last.pid === pid ? last.q : [...S.iv.slice(0, 2), ...S.dv.slice(0, 1)].map((v) => v.name).join(' ');
      const q = h('input', { class: 'qe-input', type: 'search', value: start, maxlength: 300, placeholder: 'For example: sleep and academic performance' });
      const what = h('select', { class: 'qe-input' }, h('option', { value: 'papers' }, 'Articles and books'), h('option', { value: 'data' }, 'Public datasets'));
      const from = h('input', { class: 'qe-input', inputmode: 'numeric', maxlength: 4, placeholder: 'Any' }), to = h('input', { class: 'qe-input', inputmode: 'numeric', maxlength: 4, placeholder: 'Any' });
      if (last && last.pid === pid) { what.value = last.what; from.value = last.from; to.value = last.to; }
      const go = h('button', { class: 'kz-btn' }, 'Search');
      const form = h('form', { onsubmit: async (e) => {
        e.preventDefault(); go.disabled = true; results.replaceChildren(h('p', { class: 'in-muted', role: 'status', text: 'Searching. This can take a few seconds.' }));
        const r = await Omixa.api(`/api/research/${pid}/search?${new URLSearchParams({ q: q.value, what: what.value, from: from.value, to: to.value })}`).catch(() => ({ ok: false, json: {} }));
        go.disabled = false;
        if (!r.ok) { last = null; results.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'The search didn’t go through. Try again.' })); return; }
        last = { pid, q: q.value, what: what.value, from: from.value, to: to.value, r: r.json, shown: 10 }; drawResults();
      } }, field('Search', q), h('div', { class: 'sr-opts' }, field('Look for', what), field('From year', from), field('To year', to)), go);
      return h('section', { class: 'in-card' }, h('h2', { text: 'Find published work' }), form,
        h('p', { class: 'sr-other' }, 'Already have something? ', h('button', { class: 'in-link', type: 'button', onclick: addDoi }, 'Add it by DOI'), ' or ', h('button', { class: 'in-link', type: 'button', onclick: () => typed() }, 'type it in'), '.'));
    }
    function drawResults() {
      if (!last || last.pid !== pid || !owner) return;
      const { r } = last, have = new Set(V.sources.flatMap((s) => [s.doi && `d${s.doi}`, s.pmid && `p${s.pmid}`]).filter(Boolean));
      const inList = (s) => (s.doi && have.has(`d${s.doi}`)) || (!s.doi && s.pmid && have.has(`p${s.pmid}`));
      results.replaceChildren(h('section', { class: 'in-card' }, h('h2', { text: r.results.length ? 'Results' : 'Nothing found' }),
        h('p', { class: 'in-muted', text: (r.results.length ? `From ${r.used.join(' and ')}, closest match first.` : 'Try fewer or different words, or a wider range of years.')
          + (r.failed.length ? ` ${r.failed.join(' and ')} didn’t answer this time.` : '') }),
        h('ul', { class: 'sr-list' }, r.results.slice(0, last.shown).map((s) => h('li', {}, h('b', { text: s.title }), h('p', { class: 'sr-by', text: facts(s) }), withdrawn(s), abstract(s),
          h('div', { class: 'sr-act' }, inList(s) ? h('span', { class: 'in-muted', text: 'In your sources' })
            : h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => save(e, s) }, 'Save'),
          s.url ? out(s.url, s.type === 'dataset' ? 'Open the dataset' : 'Open') : null, s.free_url && s.free_url !== s.url ? out(s.free_url, 'Free copy') : null)))),
        r.results.length > last.shown ? h('button', { class: 'in-link', type: 'button', onclick: () => { last.shown += 10; drawResults(); } }, 'Show more') : null));
    }
    async function save(e, s) {
      if (!s.doi && !s.pmid) { typed(s); return; }
      e.target.disabled = true; e.target.textContent = 'Saving…';
      try { await post(`/api/research/${pid}/sources`, { doi: s.doi, pmid: s.pmid }); toast('Saved to your sources.'); await refresh(); }
      catch (ex) { toast(ex.message); e.target.disabled = false; e.target.textContent = 'Save'; }
    }
    function addDoi() {
      const d = h('input', { class: 'qe-input', maxlength: 220, placeholder: '10.1016/…' });
      ask('Add by DOI', [h('p', { class: 'in-muted' }, 'It’s usually on the first page of the paper. Omixa looks up the rest.'), field('DOI', d)], 'Add', async () => {
        await post(`/api/research/${pid}/sources`, { doi: d.value.trim() }); toast('Added.'); await refresh();
      });
    }
    function typed(s, id) {
      const f = {}, inp = (k, ph, v) => (f[k] = h('input', { class: 'qe-input', value: v || '', placeholder: ph || '' }));
      f.type = h('select', { class: 'qe-input' }, V.kinds.map(([k, l]) => h('option', { value: k, selected: k === (s ? s.type : 'book') }, l)));
      f.authors = h('textarea', { class: 'qe-input', rows: 2, placeholder: 'Okafor, Ngozi' }, s ? s.authors.map((a) => (a.given ? `${a.family}, ${a.given}` : a.family)).join('\n') : '');
      ask(id ? 'Edit details' : 'Add a source', [id && s.checked ? h('p', { class: 'in-muted' }, `These came from ${s.checked}. If you change them, Omixa will show them as typed in by you.`) : null, field('Type', f.type), field('Title', inp('title', '', s && s.title)), field('Authors, one per line, surname first', f.authors),
        h('div', { class: 'rs-two' }, field('Year', inp('year', '2021', s && s.year)), field('Journal, book or website', inp('container', '', s && s.container)), field('Volume', inp('volume', '', s && s.volume)), field('Issue', inp('issue', '', s && s.issue)),
          field('Pages', inp('pages', '12-20', s && s.pages)), field('Publisher or university', inp('publisher', '', s && s.publisher))), field('Link', inp('url', 'https://', s && s.url))], id ? 'Save' : 'Add', async () => {
        await post(`/api/research/${pid}/sources${id ? `/${id}` : ''}`, { typed: Object.fromEntries(Object.entries(f).map(([k, el]) => [k, el.value])) }); toast(id ? 'Saved.' : 'Added.'); await refresh();
      });
    }

    // ---------------------------------------------------------------- saved sources and references
    function drawSaved() {
      const n = V.sources.length;
      if (!n) { saved.replaceChildren(h('section', { class: 'in-card' }, h('h2', { text: 'Your sources' }), h('p', { class: 'in-muted', text: owner ? 'Nothing saved yet. Search above and save what’s useful. Omixa writes the references for you.' : 'No sources saved yet.' }))); return; }
      const pick = h('select', { class: 'qe-input', 'aria-label': 'Reference style', onchange: async () => { style = pick.value; put(STYLE, style); try { await load(); drawSaved(); } catch (ex) { toast(ex.message); } } },
        V.styles.map(([k, l]) => h('option', { value: k, selected: k === style }, l)));
      const by = Object.fromEntries(V.sources.map((s) => [s.id, s]));
      const words = (x) => x.parts.map(([t]) => t).join('');
      saved.replaceChildren(...[
        h('section', { class: 'in-card' }, h('h2', { text: `Your sources (${n})` }),
          V.uncovered.length && owner ? h('p', { class: 'in-muted', text: `No source linked yet to: ${V.uncovered.join('; ')}.` }) : null,
          h('ul', { class: 'sr-list' }, V.sources.map(item))),
        h('section', { class: 'in-card' }, h('div', { class: 'sr-refhead' }, h('h2', { text: 'References' }), pick),
          h('ol', { class: `sr-refs${style === 'vancouver' ? ' is-num' : ''}` }, V.references.map((x) => h('li', {}, h('p', {}, x.parts.map(([t, i]) => (i ? h('i', { text: t }) : t))),
            h('div', { class: 'sr-act' }, h('span', { class: 'in-muted', text: `In your text: ${x.in_text}` }),
              h('button', { class: 'in-link', type: 'button', onclick: () => navigator.clipboard.writeText(words(x)).then(() => toast('Reference copied.'), () => toast('Your browser didn’t allow copying.')) }, 'Copy')),
            x.missing.length ? h('p', { class: 'sr-miss' }, `Still missing: ${x.missing.join(', ')}. `, owner ? h('button', { class: 'in-link', type: 'button', onclick: () => typed(by[x.id], x.id) }, 'Add it') : null) : null))),
          h('div', { class: 'in-inline' }, h('a', { class: 'kz-btn kz-btn-sm', href: `/api/research/${pid}/references.docx?style=${style}` }, 'Download in Word'),
            h('a', { class: 'kz-btn kz-btn-soft kz-btn-sm', href: `/api/research/${pid}/references.ris` }, 'For Zotero or Mendeley')),
          h('p', { class: 'in-muted sr-note', text: `Check these against your department’s guide, especially capital letters in titles.${style === 'vancouver' ? ' Numbers follow the order you saved them, so renumber to match your text.' : ''}` }))]);
      function item(s) {
        const read = Object.fromEntries(V.read_options)[s.read];
        const el = h('li', {}, h('b', { text: s.title }), h('p', { class: 'sr-by', text: facts(s) }), withdrawn(s), abstract(s),
          s.findings ? h('p', { class: 'sr-found' }, h('b', { text: 'What they found: ' }), s.findings) : null,
          h('p', { class: 'in-muted sr-by', text: `${read}. ${s.checked ? `Details from ${s.checked}, ${day(s.retrieved_at)}.` : 'Typed in by hand, not checked.'}${s.checked && s.type !== 'dataset' && !s.abstract ? ' Omixa has the details only, not the abstract.' : ''}${s.licence ? ` Licence: ${s.licence}.` : ''}` }),
          h('div', { class: 'sr-act' }, owner ? h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => notes(s) }, s.findings || s.method || s.notes ? 'Edit notes' : 'Add notes') : null,
            s.url ? out(s.url, 'Open') : null, s.free_url && s.free_url !== s.url ? out(s.free_url, 'Free copy') : null,
            owner ? h('button', { class: 'in-link', type: 'button', onclick: () => typed(s, s.id) }, 'Edit details') : null,
            owner ? h('button', { class: 'in-link', type: 'button', onclick: () => ask('Remove this source?', [h('p', { text: 'Your notes on it are removed too.' })], 'Remove', async () => { await post(`/api/research/${pid}/sources/${s.id}/remove`); await refresh(); }) }, 'Remove') : null));
        return el;
      }
      function notes(s) {
        const read = h('select', { class: 'qe-input' }, V.read_options.map(([k, l]) => h('option', { value: k, selected: k === s.read }, l)));
        const goal = h('select', { class: 'qe-input' }, h('option', { value: '' }, 'None yet'), [...new Set([...V.objectives, s.objective].filter(Boolean))].map((o) => h('option', { value: o, selected: o === s.objective }, o)));
        const area = (v, ph) => h('textarea', { class: 'qe-input', rows: 3, placeholder: ph }, v || '');
        const m = area(s.method, 'Survey of 300 undergraduates'), f = area(s.findings, 'In your own words'), k = area(s.notes, 'How it helps your study, page numbers, doubts');
        ask('Notes', [h('p', { class: 'in-muted', text: s.title }), field('How much have you read?', read), V.objectives.length ? field('Which objective does it support?', goal) : null, field('Method and sample', m), field('What they found', f), field('Your notes', k)], 'Save', async () => {
          await post(`/api/research/${pid}/sources/${s.id}`, { read: read.value, objective: goal.value, method: m.value, findings: f.value, notes: k.value }); toast('Saved.'); await refresh();
        });
      }
    }
  }
  return { show };
})();
