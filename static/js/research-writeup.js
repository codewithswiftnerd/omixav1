// Research project: the writing area. One section at a time, saved as you type, with a copy kept on the device until it's safely stored.
window.RWriteup = (function () {
  const { h, ask, post, toast, field, day } = RUI;
  const many = (n, w) => `${Number(n).toLocaleString()} ${w}${n === 1 ? '' : 's'}`;
  const store = { get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } }, set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) { /* private window */ } } };
  const WHERE = { details: 'Study design', data: 'Data', analyse: 'Analysis', sources: 'Literature' };
  const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });

  // ---------------------------------------------------------------- saving. Lives outside the page, so changing tab never drops text
  const savers = {};
  function saver(pid, key, rev) {
    const id = `omx-w-${pid}-${key}`;
    if (savers[id] && (savers[id].busy || savers[id].next != null)) return savers[id];
    const S = savers[id] = { id, rev, next: null, busy: null, tries: 0, show: () => {}, clash: null };
    let timer = 0, first = 0;
    S.type = (text) => {
      S.next = text; store.set(id, JSON.stringify({ text, rev: S.rev, at: Date.now() })); S.show('typing');
      clearTimeout(timer); first = first || Date.now();
      timer = setTimeout(() => S.flush(), Date.now() - first > 10000 ? 0 : 1500);
    };
    S.flush = (byHand) => {
      clearTimeout(timer); first = 0;
      if (S.busy) return S.busy.then(() => (S.next == null ? null : S.flush(byHand)));
      if (S.next == null || S.clash) return Promise.resolve();
      const text = S.next; S.next = null; S.show('saving');
      S.busy = (async () => {
        let r = null;
        try { r = await Omixa.api(`/api/research/${pid}/writeup/${key}`, { method: 'POST', body: { text, base: S.rev, auto: !byHand } }); } catch (e) { /* no connection */ }
        S.busy = null;
        if (r && r.ok) { S.rev = r.json.rev; S.tries = 0; S.at = r.json.at; S.saved = text; if (S.next == null) { store.set(id, null); S.show('saved'); } else S.flush(); return; }
        if (S.next == null) S.next = text;
        if (r && r.status === 409) { S.clash = true; S.show('clash'); return; }
        if (r && r.status >= 400 && r.status < 500) { S.show('refused', r.status === 401 ? 'You’ve been signed out. Your text is kept on this device. Sign in again, then come back here.' : r.json.error); return; }
        S.tries += 1; S.show('offline'); timer = setTimeout(() => S.flush(), Math.min(60000, 4000 * 2 ** (S.tries - 1)));
      })();
      return S.busy;
    };
    return S;
  }
  const unsaved = () => Object.values(savers).some((s) => s.busy || s.next != null);
  const flushAll = () => Promise.all(Object.values(savers).map((s) => s.flush()));
  addEventListener('online', flushAll);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flushAll(); });
  addEventListener('beforeunload', (e) => { if (unsaved()) { flushAll(); e.preventDefault(); e.returnValue = ''; } });

  async function show(body, { pid, go, changed }) {
    const U = `/api/research/${pid}/writeup`, HERE = `omx-w-at-${pid}`, box = h('div', {}, h('p', { class: 'in-muted', text: 'Loading…' }));
    body.append(box);
    let V = null, kind = store.get(`${HERE}-doc`) === 'full' ? 'full' : 'proposal', style = store.get('omx-ref-style') || 'apa', at = store.get(HERE) || '', leave = {}, everything = false;
    await flushAll().catch(() => {});
    async function load() {
      const r = await Omixa.api(`${U}-desk?${new URLSearchParams({ kind, style })}`).catch(() => ({ ok: false, json: {} }));
      if (!r.ok) throw new Error(r.json.error || 'This didn’t load. Reload the page to try again.');
      V = r.json; V.cites = Object.fromEntries(V.sources.map((s) => [s.key, s.cite]));
    }
    try { await load(); } catch (e) { box.replaceChildren(h('p', { class: 'in-err', text: e.message })); return; }
    const owner = V.role === 'owner', nav = h('details', { class: 'rw-nav in-card' }), main = h('div', { class: 'rw-main' }), total = h('span', { class: 'in-muted' });
    const doc = h('select', { class: 'qe-input', 'aria-label': 'Document', onchange: async () => { kind = doc.value; store.set(`${HERE}-doc`, kind); await leaveSection(); try { await load(); } catch (e) { toast(e.message); return; } draw(); } }, [['proposal', 'Proposal'], ['full', 'Full report']].map(([k, l]) => h('option', { value: k, selected: k === kind }, l)));
    const wide = matchMedia('(min-width: 900px)'); nav.open = wide.matches;
    box.replaceChildren(h('div', { class: 'rw-top' }, h('div', {}, doc, total), h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: async () => { await leaveSection(); finish(); } }, 'Look through and download')), h('div', { class: 'rw-desk' }, nav, main));

    const STATE = (p) => ({ empty: 'Not started', draft: many(p.words, 'word'), finished: 'Finished', review: 'Look again', gaps: 'Needs something', filled: 'Filled in' }[p.state]);
    const find = () => V.parts.find((p) => p.id === at) || V.parts.find((p) => p.mode === 'own' && p.state === 'empty') || V.parts[0];
    function drawNav() {
      const own = V.parts.filter((p) => p.mode === 'own'), done = own.filter((p) => p.text).length, groups = [];
      V.parts.forEach((p) => { if (!groups.length || groups[groups.length - 1][0] !== p.chapter) groups.push([p.chapter, []]); groups[groups.length - 1][1].push(p); });
      total.textContent = `${many(V.words, 'word')}. ${done} of ${own.length} sections written`;
      nav.replaceChildren(h('summary', {}, h('b', { text: 'Sections' }), h('span', { text: find() ? find().title : '' })), ...groups.map(([c, ps]) => h('div', { class: 'rw-chap' }, ps.length > 1 || ps[0].title !== c ? h('b', { text: c }) : null,
        h('ul', {}, ps.map((p) => h('li', {}, h('button', { type: 'button', 'aria-current': p.id === at ? 'true' : null, onclick: () => open(p.id) }, h('span', { text: p.title }), h('small', { class: `is-${p.state}`, text: STATE(p) }))))))));
    }
    function draw() { const p = find(); if (!p) return; at = p.id; store.set(HERE, at); drawNav(); section(p); }
    async function leaveSection() { await Promise.race([flushAll(), new Promise((r) => { setTimeout(r, 2500); })]); }
    async function open(id) {
      leaveSection(); at = id; if (!wide.matches) nav.open = false; draw();
      const top = box.getBoundingClientRect().top; if (top < 0 || !wide.matches) box.scrollIntoView({ block: 'start' });
    }
    const link = (from, label) => (from ? h('button', { class: 'in-link', type: 'button', onclick: () => go(from) }, label || `Open ${WHERE[from]}`) : null);
    const shown = (list) => list.flatMap((b) => (b.type === 'list' || b.type === 'numbers' ? [h(b.type === 'list' ? 'ul' : 'ol', { class: 'rp-list' }, b.items.map((t) => h('li', {}, inline(t))))] : RProse.blocks(b.text, V.cites)));
    const inline = (t) => { const [p] = RProse.blocks(t, V.cites); return p ? [...p.childNodes] : []; };

    // a citation typed by hand that fits more than one saved source: the researcher says which
    function which(x) {
      const sel = h('select', { class: 'qe-input', disabled: !owner, onchange: async () => { sel.disabled = true; try { await post(`${U}-cited`, { key: x.key, source: sel.value }); await load(); draw(); } catch (ex) { toast(ex.message); sel.disabled = false; } } },
        x.chosen ? null : h('option', { value: '' }, 'Choose a source'), x.options.map((o) => h('option', { value: o.key, selected: o.key === x.chosen }, `${o.title} (${o.about})`)));
      return field(`Which one is “${x.text}”?`, sel);
    }

    function section(p) {
      const i = V.parts.indexOf(p), step = h('div', { class: 'rw-step' }, i ? h('button', { class: 'in-link', type: 'button', onclick: () => open(V.parts[i - 1].id) }, `Back: ${V.parts[i - 1].title}`) : h('span'), V.parts[i + 1] ? h('button', { class: 'in-link', type: 'button', onclick: () => open(V.parts[i + 1].id) }, `Next: ${V.parts[i + 1].title}`) : null);
      const card = h('section', { class: 'in-card rw-sheet' }, h('h2', { text: p.title }));
      main.replaceChildren(card, step);
      const why = (p.why || []).map((t) => h('div', { class: 'rw-why' }, h('span', { text: t }), owner ? h('button', { class: 'in-link', type: 'button', onclick: async (e) => { e.target.disabled = true; try { await post(`${U}/${p.key}/mark`, { still_fits: true }); p.why = []; p.state = 'draft'; draw(); } catch (ex) { toast(ex.message); e.target.disabled = false; } } }, 'It still fits') : null));
      const gaps = (p.gaps || []).map((t) => h('p', { class: 'rw-gap', text: t }));
      if (p.mode === 'fixed') { card.append(...gaps, ...(p.by_hand || []).map(which), ...(p.shown.length ? [h('div', { class: 'rw-read' }, ...shown(p.shown))] : []), h('p', { class: 'in-muted' }, p.chapter === 'References' ? 'Omixa builds this from what you cite. ' : p.chapter === 'Literature Review' ? 'This comes from your notes on each source. ' : p.from === 'analyse' ? 'The numbers come straight from your analysis, so they can’t be typed over here. Say what they mean in your discussion. ' : 'This comes from your records. ', owner ? link(p.from) : null)); return; }
      if (!owner) { card.append(p.text ? h('div', { class: 'rw-read' }, ...RProse.blocks(p.text, V.cites)) : p.mode === 'filled' ? h('div', { class: 'rw-read' }, ...shown(p.shown)) : h('p', { class: 'in-muted', text: 'Not written yet.' })); return; }
      if (p.mode === 'filled' && !p.text && !p.editing) {
        card.append(...gaps, h('div', { class: 'rw-read' }, ...(p.shown.length ? shown(p.shown) : [])), h('p', { class: 'in-muted' }, `Omixa wrote this from your ${p.from === 'details' ? 'study design' : 'records'}, and it updates when ${p.from === 'details' ? 'that changes' : 'those change'}. `, link(p.from)),
          h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => { p.editing = true; section(p); } }, p.shown.length ? 'Change the wording' : 'Write this yourself'));
        return;
      }
      card.append(...why);
      if (p.mode === 'own') card.append(h('p', { class: 'in-muted', text: p.hint }), ...(p.shown.length ? [h('p', { class: 'in-muted', text: 'Already there from your study design:' }), h('div', { class: 'rw-read' }, ...shown(p.shown))] : []));
      else card.append(...gaps, h('p', { class: 'in-muted' }, p.text ? 'This is your own wording now. ' : 'Change anything you like. It becomes your own wording and stops updating by itself. ', p.text ? h('button', { class: 'in-link', type: 'button', onclick: () => ask('Go back to Omixa’s wording?', [h('p', { text: 'Your version is kept under Earlier text.' })], 'Go back', async () => { await leaveSection(); await post(`${U}/${p.key}`, { text: '', base: S.rev }); delete savers[S.id]; await load(); draw(); }) }, 'Go back to Omixa’s wording') : null));

      // ------------------------------------------------ the editor
      const S = saver(pid, p.key, p.rev), said = h('span', { role: 'status' }), n = h('span', { class: 'in-muted' }), extra = h('div', {}), clash = h('div', {});
      const kept = (() => { try { return JSON.parse(store.get(S.id) || 'null'); } catch (e) { return null; } })();
      let value = S.next != null ? S.next : p.text || (p.editing ? p.start : ''), restored = false;
      if (S.next == null && kept && kept.text !== p.text) { if (kept.rev === p.rev) { value = kept.text; restored = true; } else clash.append(older(kept)); }
      const E = RProse.editor({ value, cites: V.cites, label: p.title, hint: 'Start writing here', onSave: () => S.flush(true), onCite: citing, onInput: () => { const t = E.get(); tell(t); S.type(t); } });
      const tell = (t) => { p.words = RProse.count(t); n.textContent = many(p.words, 'word') + (t.length > 19000 ? `. ${t.length > 20000 ? 'Too long to save: split it with another section' : 'Close to the limit for one section'}` : ''); };
      const manual = h('button', { class: 'in-link', type: 'button', onclick: () => S.flush(true) }, 'Save now');
      S.show = (state, msg) => {
        said.className = state === 'offline' || state === 'refused' ? 'rw-bad' : 'in-muted'; manual.hidden = state === 'saved' || state === 'saving' || state === 'clash';
        said.textContent = { typing: 'Not saved yet', saving: 'Saving', saved: S.at ? `Saved ${clock(S.at)}` : 'Saved', offline: 'No connection. Your text is safe on this device, and Omixa will keep trying.', refused: msg, clash: 'Changed somewhere else' }[state];
        if (state === 'saved') { const was = !!p.text; p.text = S.saved; p.rev = S.rev; p.why = []; p.state = !p.text ? (p.mode === 'own' ? 'empty' : 'filled') : p.state === 'finished' ? 'finished' : 'draft'; if (was !== !!p.text) foot(); V.words += p.words - (p.counted || 0); p.counted = p.words; drawNav(); }
        if (state === 'clash') clash.replaceChildren(h('div', { class: 'rw-why' }, h('span', { text: 'This section was changed in another tab or device. Nothing is lost: whichever you don’t pick is kept under Earlier text.' }),
          h('button', { class: 'in-link', type: 'button', onclick: () => settle(true) }, 'Keep what’s here'), h('button', { class: 'in-link', type: 'button', onclick: () => settle(false) }, 'Use the other one')));
      };
      p.counted = p.words;
      async function settle(mine) {
        const text = S.next != null ? S.next : E.get();
        try {
          await load(); const now = V.parts.find((x) => x.key === p.key);
          if (mine) { S.rev = now.rev; S.clash = null; S.next = text; await S.flush(true); }
          else { const theirs = now.text; let r = await post(`${U}/${p.key}`, { text, base: now.rev }); r = await post(`${U}/${p.key}`, { text: theirs, base: r.rev }); store.set(S.id, null); delete savers[S.id]; }
          await load(); draw();
        } catch (ex) { toast(ex.message); }
      }
      function older(k) {
        const el = h('div', { class: 'rw-why' }, h('span', { text: `This device has text from ${day(k.at / 1000)} that was never saved, and the section has changed since.` }),
          h('button', { class: 'in-link', type: 'button', onclick: () => ask('Text kept on this device', [h('div', { class: 'rw-read' }, ...RProse.blocks(k.text, V.cites))], 'Use this text', async () => { E.set(k.text); S.type(E.get()); el.remove(); }) }, 'See it'),
          h('button', { class: 'in-link', type: 'button', onclick: () => { store.set(S.id, null); el.remove(); } }, 'Delete it'));
        return el;
      }
      const tools = h('div', { class: 'sr-act' });
      function foot() {
        const tick = h('input', { type: 'checkbox', checked: p.state === 'finished', onchange: async () => { await S.flush(); try { await post(`${U}/${p.key}/mark`, { finished: tick.checked }); p.state = tick.checked ? 'finished' : 'draft'; drawNav(); } catch (ex) { toast(ex.message); tick.checked = !tick.checked; } } });
        tools.replaceChildren(...[p.mode === 'own' ? h('button', { class: 'in-link', type: 'button', onclick: use }, 'Use what’s on record') : null, h('button', { class: 'in-link', type: 'button', onclick: past }, 'Earlier text'), p.text ? h('label', { class: 'in-check' }, tick, 'This section is finished') : null].filter(Boolean));
      }
      card.append(clash, E.box, h('div', { class: 'rw-save' }, n, h('span', { class: 'rw-said' }, said, manual)), tools, extra);
      foot(); tell(value); manual.hidden = true;
      if (S.clash) S.show('clash'); else if (S.next != null) S.show(S.tries ? 'offline' : 'typing'); else if (p.text) said.textContent = 'Saved'; said.className = said.className || 'in-muted';
      if (restored) { toast('Put back what you’d typed on this device.'); S.type(E.get()); }

      function citing() {
        if (!V.sources.length) { ask('No sources yet', [h('p', { text: 'Save the papers you’ve read in Literature first. Then you can cite them here.' })], 'Open Literature', async () => go('sources')); return; }
        const list = h('div', { class: 'rw-pick' }), q = h('input', { class: 'qe-input', type: 'search', placeholder: 'Author or title', 'aria-label': 'Find a source', oninput: () => fill() }), dlg = document.getElementById('inDialog');
        const fill = () => { const w = q.value.toLowerCase(); const got = V.sources.filter((s) => `${s.title} ${s.cite}`.toLowerCase().includes(w)); list.replaceChildren(...(got.length ? got.slice(0, 40).map((s) => h('button', { type: 'button', onclick: () => { dlg.close(); E.cite(s.key); } }, h('b', { text: s.title }), h('small', { text: `${s.cite}${s.retracted ? '. Retracted, don’t rely on it' : s.read === 'no' ? '. You haven’t marked this as read' : ''}` }))) : [h('p', { class: 'in-muted', text: 'Nothing matches.' })])); };
        fill(); ask('Cite a source', [q, list], 'Done', async () => {}); q.focus();
      }
      async function use() {
        if (extra.dataset.on) { extra.replaceChildren(); extra.dataset.on = ''; return; }
        extra.dataset.on = '1'; extra.replaceChildren(h('p', { class: 'in-muted', text: 'Loading…' }));
        const r = await Omixa.api(`${U}/${p.key}/materials`).catch(() => ({ ok: false, json: {} }));
        if (!r.ok) { extra.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'This didn’t load. Try again.' })); return; }
        const M = r.json.materials;
        extra.replaceChildren(h('div', { class: 'rw-use' }, h('b', { text: 'What you already have' }), M.length ? h('p', { class: 'in-muted', text: 'Put in what helps, then change it into your own words.' }) : h('p', { class: 'in-muted' }, 'Nothing on record fits this section yet. ', link(['discussion', 'conclusion', 'recommendations', 'abstract', 'results_extra'].includes(p.key) ? 'analyse' : 'sources')),
          h('ul', { class: 'rd-match' }, M.map((m) => h('li', {}, h('div', {}, h('b', { text: m.label }), h('small', { text: `From ${WHERE[m.from]}` })), h('p', {}, inline(m.text)), m.put ? h('button', { class: 'in-link', type: 'button', onclick: () => { E.add(m.text); toast('Added at the end.'); } }, 'Put it in') : null)))));
      }
      async function past() {
        await S.flush(); const x = await Omixa.api(`${U}/${p.key}/earlier`).catch(() => ({ ok: false })), vs = x.ok ? x.json.versions : [], dlg = document.getElementById('inDialog');
        ask('Earlier text', x.ok ? (vs.length ? vs.map((v) => h('details', { class: 'sr-abs' }, h('summary', {}, `Until ${day(v.at)}, ${clock(v.at)}: ${many(v.words, 'word')}`), h('div', { class: 'rw-read' }, ...RProse.blocks(v.text, V.cites)), h('button', { class: 'in-link', type: 'button', onclick: async () => { dlg.close(); E.set(v.text); S.type(E.get()); await S.flush(true); tell(E.get()); toast('Put back. The text you had is kept here too.'); } }, 'Put this back'))) : [h('p', { text: 'There’s no earlier text for this section yet.' })]) : [h('p', { class: 'in-err', text: 'This didn’t load. Try again.' })], 'Close', async () => {});
      }
    }

    // ---------------------------------------------------------------- looking it over, then Word
    async function finish() {
      main.replaceChildren(h('p', { class: 'in-muted', text: 'Loading…' }));
      try { await load(); } catch (e) { main.replaceChildren(h('p', { class: 'in-err', text: e.message })); return; }
      changed(); drawNav();
      const pick = h('select', { class: 'qe-input', onchange: () => { style = pick.value; store.set('omx-ref-style', style); paper.replaceChildren(); } }, V.styles.map(([k, l]) => h('option', { value: k, selected: k === style }, l))), paper = h('div', {});
      main.replaceChildren(h('section', { class: 'in-card' }, h('div', { class: 'sr-refhead' }, h('h2', { text: 'Look through and download' }), h('button', { class: 'in-link', type: 'button', onclick: draw }, 'Back to writing')),
        h('p', { class: 'in-muted', text: 'Omixa never makes anything up. Anything still missing is marked in yellow in the Word file.' }), V.practice_only ? h('p', { class: 'rs-warn', text: 'You only have simulated practice data, so no results will appear.' }) : null, field('Reference style', pick),
        h('ul', { class: 'rw-kinds' }, V.kinds.map((k) => h('li', {}, h('span', {}, h('b', { text: k.title }), h('small', { text: `${k.gaps ? `${many(k.gaps, 'part')} still missing` : 'Nothing missing'}${k.pro ? '. Pro' : ''}` })),
          h('span', { class: 'rw-btns' }, h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: (e) => look(e, k) }, 'Look through'), h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: (e) => get(e, k) }, 'Download')))))), paper);
      const pro = (t) => ask('This comes with Omixa Pro', [h('p', { text: t })], 'See Pro', async () => { location.href = '/pricing'; });
      async function look(e, k) {
        e.target.disabled = true;
        const r = await Omixa.api(`${U}-preview?${new URLSearchParams({ kind: k.key, style, all: everything ? 1 : 0 })}`).catch(() => ({ ok: false, json: {} }));
        e.target.disabled = false;
        if (r.status === 402) { pro(r.json.error); return; }
        if (!r.ok) { toast(r.json.error || 'That didn’t open. Try again.'); return; }
        const out = leave[k.key] = leave[k.key] || new Set();
        const from = (b) => (b.from === 'writeup' ? h('small', { text: 'Your words' }) : WHERE[b.from] ? h('small', {}, 'From ', owner ? h('button', { class: 'in-link', type: 'button', onclick: () => go(b.from) }, WHERE[b.from]) : WHERE[b.from], b.data ? `, ${b.data}` : '') : null);
        const cell = (c, name) => (c == null ? '' : name === 'p' && typeof c === 'number' && c < 0.001 ? '< .001' : c);
        const table = (b) => h('div', { class: 'in-table-wrap', tabindex: 0, role: 'region', 'aria-label': b.title }, h('table', { class: 'in-table' }, h('thead', {}, h('tr', {}, b.columns.map((c) => h('th', { text: c })))),
          h('tbody', {}, b.rows.map((row) => h('tr', {}, row.cells.map((c, i) => h('td', { class: typeof c === 'number' ? 'in-num' : null, text: cell(c, b.columns[i]) })))))));
        const block = (b) => (b.type === 'check' ? [h('p', { class: 'rw-gap', text: b.text })] : b.type === 'gap' ? [h('p', { class: 'rw-gap', text: `Still to write: ${b.text}` })] : b.type === 'result' ? [h('div', {}, h('b', { text: b.title }), table(b), b.text ? h('p', { text: b.text }) : null)] : b.type === 'text' && b.from === 'sources' ? [h('p', { text: b.text })] : shown([b]));
        let chapter = '';
        const all = h('input', { type: 'checkbox', checked: everything, onchange: () => { everything = all.checked; look(e, k); } });
        paper.replaceChildren(h('section', { class: 'in-card rw-paper' }, h('div', { class: 'sr-refhead' }, h('h2', { text: r.json.title }), h('button', { class: 'in-link', type: 'button', onclick: () => paper.replaceChildren() }, 'Close')),
          h('p', { class: 'in-muted', text: 'This is what the Word file will say. Untick a part to leave it out. Nothing here changes your records.' }),
          r.json.left_out || everything ? h('label', { class: 'in-check' }, all, everything ? 'List every saved source in the references' : `${many(r.json.left_out, 'saved source')} ${r.json.left_out === 1 ? 'isn’t' : 'aren’t'} cited, so ${r.json.left_out === 1 ? 'it’s' : 'they’re'} left out of the references. List ${r.json.left_out === 1 ? 'it' : 'them'} anyway`) : null,
          ...r.json.parts.flatMap((p) => { const heads = []; if (p.chapter !== chapter) { chapter = p.chapter; heads.push(h('h3', { text: chapter })); }
            const sec = h('div', { class: 'rw-sec' + (out.has(p.id) ? ' is-out' : '') }, h('label', { class: 'in-check' }, h('input', { type: 'checkbox', checked: !out.has(p.id), onchange: (ev) => { ev.target.checked ? out.delete(p.id) : out.add(p.id); sec.classList.toggle('is-out', !ev.target.checked); } }), h('b', { text: p.title || p.chapter })),
              h('div', { class: 'rw-body' }, ...p.blocks.flatMap(block), [...new Map(p.blocks.map((b) => [b.from + (b.data || ''), b])).values()].filter((b) => b.type !== 'gap' && b.type !== 'check').map(from)));
            return [...heads, sec]; }),
          h('button', { class: 'kz-btn', type: 'button', onclick: (ev) => get(ev, k) }, 'Download in Word')));
        paper.scrollIntoView({ block: 'start' });
      }
      async function get(e, k) {
        const b = e.target; b.disabled = true;
        try {
          const qs = new URLSearchParams({ kind: k.key, style, all: everything ? 1 : 0 }); [...(leave[k.key] || [])].forEach((x) => qs.append('leave', x));
          const f = await fetch(`${U}.docx?${qs}`, { credentials: 'include' });
          if (!f.ok) { const j = await f.json().catch(() => ({})); if (f.status === 402) pro(j.error); else toast(j.error || 'The download didn’t work. Try again.'); return; }
          const a = h('a', { href: URL.createObjectURL(await f.blob()), download: `${k.title}.docx` }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
        } catch (ex) { toast('The download didn’t work. Try again.'); } finally { b.disabled = false; }
      }
    }
    draw();
  }
  return { show, flushAll, unsaved };
})();
