// Omixa Academy catalogue and "my learning".
(function () {
  const { h, naira } = RUI;
  const root = document.getElementById('acRoot');
  let D = null, cat = '';
  const price = (c) => c.price ? naira(c.price) + (c.included_in_pro ? ' · free with Pro' : '') : 'Free';
  const mins = (m) => m >= 60 ? `${Math.floor(m / 60)} h ${m % 60 ? (m % 60) + ' min' : ''}` : `${m} min`;
  function card(c, mine) {
    return h('a', { class: 'ac-card', href: `/academy/learn/${c.id}` },
      h('span', { class: 'ac-cat', text: (D.categories.find((x) => x.id === c.category) || {}).name || 'Course' }),
      h('b', { text: c.title }),
      h('span', { class: 'rs-meta', text: c.summary || '' }),
      h('span', { class: 'rs-meta', text: [D.levels[c.level], `${c.lessons} lessons`, c.minutes ? mins(c.minutes) : null, c.instructors.length ? 'with ' + c.instructors.join(', ') : null].filter(Boolean).join(' · ') }),
      mine ? h('span', { class: 'ac-progress' }, h('span', { style: `width:${c.progress}%` }), h('em', { text: c.completed_at ? 'Completed' : `${c.progress}% done` }))
        : h('span', { class: 'ac-price', text: price(c) }));
  }
  async function load() {
    const r = await Omixa.api('/api/academy/' + (cat ? `?category=${encodeURIComponent(cat)}` : ''));
    D = r.json; D.levels = Object.fromEntries(D.levels);
    const pay = new URLSearchParams(location.search).get('payment');
    root.replaceChildren(...[
      h('div', { class: 'qn-head' }, h('div', {}, h('h1', {}, 'Omixa Academy'), h('p', { class: 'qn-sub', text: 'Short, practical courses on research methods, data analysis and SPSS, made for Nigerian students and researchers.' })),
        D.is_instructor ? h('a', { class: 'kz-btn kz-btn-soft', href: '/academy/teach' }, 'Teach') : null),
      pay === 'unknown' ? h('p', { class: 'in-err', text: 'We couldn’t match that payment. If you were charged, write to support@getomixa.com with your Paystack receipt.' }) : null,
      D.mine.length ? h('section', {}, h('h2', { class: 'rs-h2', text: 'Your courses' }), h('div', { class: 'rs-grid' }, D.mine.map((c) => card(c, true)))) : null,
      h('section', {}, h('h2', { class: 'rs-h2', text: 'All courses' }),
        h('div', { class: 'ac-cats' }, [{ id: '', name: 'Everything' }, ...D.categories].map((c) => h('button', { type: 'button', class: 'ac-chip' + (cat === c.id ? ' is-on' : ''), onclick: () => { cat = c.id; load(); } }, c.name))),
        D.courses.length ? h('div', { class: 'rs-grid' }, D.courses.map((c) => card(c))) : h('div', { class: 'in-card' }, h('p', { text: 'New courses are on the way. Check back soon.' }))),
      !D.signed_in ? h('p', { class: 'in-muted', text: 'Sign in to enrol and keep your progress.' }) : null].filter(Boolean));
  }
  load().catch(() => root.replaceChildren(h('p', { class: 'in-err', text: 'Could not load. Reload the page to try again.' })));
})();
