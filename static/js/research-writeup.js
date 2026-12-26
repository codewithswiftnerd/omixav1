// Research project: write the parts only you can write, and download chapters built from the project's records.
window.RWriteup = (function () {
  const { h, ask, post, toast, field, day } = RUI;
  const words = (t) => (t.trim() ? t.trim().split(/\s+/).length : 0);
  async function show(body, { pid, go, changed }) {
    const U = `/api/research/${pid}/writeup`, box = h('div', {}, h('p', { class: 'in-muted', text: 'Loading…' }));
    body.append(box);
    const r = await Omixa.api(U).catch(() => ({ ok: false, json: {} }));
    if (!r.ok) { box.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'This didn’t load. Reload the page to try again.' })); return; }
    let V = r.json;
    const owner = V.role === 'owner', top = h('div', {});
    const style = h('select', { class: 'qe-input' }, V.styles.map(([k, l]) => h('option', { value: k }, l)));
    try { style.value = localStorage.getItem('omx-ref-style') || 'apa'; } catch (e) { /* private window */ }
    if (!style.value) style.value = 'apa';
    const drafts = new Set();
    function head() {
      const need = [V.results ? null : ['No results are ready for your write-up yet.', 'analyse', 'Open Analyse'], V.noted ? null : [V.sources ? 'None of your sources has notes yet.' : 'You have no sources yet.', 'sources', 'Open Sources']].filter(Boolean);
      top.replaceChildren(h('section', { class: 'in-card' }, h('h2', { text: 'Download in Word' }),
        h('p', { class: 'in-muted', text: 'Omixa fills in what’s on record: your study details, sources and notes, data, cleaning and results. It never makes anything up. Parts only you can write are marked in yellow. The reference list has every source you saved, so delete any you don’t cite.' }),
        V.practice_only ? h('p', { class: 'rs-warn', text: 'You only have simulated practice data, so no results will appear.' }) : null, field('Reference style', style),
        h('ul', { class: 'rw-kinds' }, V.kinds.map((k) => h('li', {}, h('span', {}, h('b', { text: k.title }), h('small', { text: `${k.gaps ? `${k.gaps} part${k.gaps === 1 ? '' : 's'} left for you to write` : 'Nothing left to fill in'}${k.pro ? '. Pro' : ''}` })),
          h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => get(e, k) }, 'Download')))),
        ...need.map(([t, tab, l]) => h('p', { class: 'sr-other' }, `${t} `, owner ? h('button', { class: 'in-link', type: 'button', onclick: () => go(tab) }, l) : null))));
    }
    async function get(e, k) {
      if (drafts.size) { toast('Save what you’ve typed below first.'); return; }
      const b = e.target; b.disabled = true;
      try {
        try { localStorage.setItem('omx-ref-style', style.value); } catch (ex) { /* private window */ }
        const f = await fetch(`${U}.docx?${new URLSearchParams({ kind: k.key, style: style.value })}`, { credentials: 'include' });
        if (!f.ok) { const j = await f.json().catch(() => ({})); if (f.status === 402) { ask('This comes with Omixa Pro', [h('p', { text: j.error })], 'See Pro', async () => { location.href = '/pricing'; }); } else toast(j.error || 'The download didn’t work. Try again.'); return; }
        const a = h('a', { href: URL.createObjectURL(await f.blob()), download: `${k.title}.docx` }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (ex) { toast('The download didn’t work. Try again.'); } finally { b.disabled = false; }
    }
    function part(s) {
      if (!owner) return h('details', { class: 'rw-part' }, h('summary', {}, h('b', { text: s.title }), h('span', { text: s.text ? `${words(s.text)} words` : 'Not written yet' })), h('p', { class: 'rs-details', text: s.text || 'Not written yet.' }));
      const t = h('textarea', { class: 'qe-input', rows: 9, maxlength: 20000, 'aria-label': s.title }, s.text), count = h('span', { text: s.text ? `${words(s.text)} words` : 'Not written yet' });
      const save = h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: async () => {
        save.disabled = true;
        try { V = await post(`${U}/${s.key}`, { text: t.value, revision: V.revision }); s.text = t.value.trim(); drafts.delete(s.key); count.textContent = s.text ? `${words(s.text)} words` : 'Not written yet'; toast('Saved.'); head(); changed(); }
        catch (ex) { toast(ex.message); } finally { save.disabled = false; }
      } }, 'Save');
      t.oninput = () => { if (t.value.trim() !== s.text) { drafts.add(s.key); count.textContent = `${words(t.value)} words, not saved`; } else { drafts.delete(s.key); count.textContent = s.text ? `${words(s.text)} words` : 'Not written yet'; } };
      return h('details', { class: 'rw-part' }, h('summary', {}, h('b', { text: s.title }), count), h('p', { class: 'in-muted', text: s.hint }), t, h('div', { class: 'sr-act' }, save, h('button', { class: 'in-link', type: 'button', onclick: async () => {
        const x = await Omixa.api(`${U}/${s.key}/earlier`); const vs = x.ok ? x.json.versions : [];
        ask('Earlier text', vs.length ? vs.map((v) => h('details', { class: 'sr-abs' }, h('summary', {}, `Replaced ${day(v.at)}, ${words(v.text)} words`), h('p', { class: 'rs-details', text: v.text }))) : [h('p', { text: 'There’s no earlier text for this section.' })], 'Close', async () => {});
      } }, 'Earlier text')));
    }
    box.replaceChildren(top, h('section', { class: 'in-card' }, h('h2', { text: owner ? 'Your own words' : 'What they’ve written' }), owner ? h('p', { class: 'in-muted', text: 'Tap a section to write it. Leave a blank line between paragraphs.' }) : null, V.sections.map(part)));
    head();
    window.onbeforeunload = () => (drafts.size && document.contains(box) ? true : undefined);
  }
  return { show };
})();
