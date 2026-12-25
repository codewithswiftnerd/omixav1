// Research: your projects and projects shared with you as a supervisor.
(function () {
  const { h, ask, post, day, field } = RUI;
  const root = document.getElementById('rsRoot');
  let D = null;
  const card = (p, shared) => h('a', { class: 'rs-card', href: `/research/${p.id}` },
    h('b', { text: p.title }),
    h('span', { class: 'rs-meta', text: [D.levels[p.level], p.field, D.stages[p.stage]].filter(Boolean).join(' · ') }),
    h('span', { class: 'rs-meta', text: shared ? `${p.owner_name || p.owner_email} shared this with you` : `${p.datasets} dataset${p.datasets === 1 ? '' : 's'}${p.shared ? ' · shared with your supervisor' : ''} · updated ${day(p.updated_at)}` }));
  async function load() {
    const r = await Omixa.api('/api/research/');
    if (r.status === 401) { Omixa.goLogin(); return; }
    D = r.json;
    ['levels', 'stages'].forEach((k) => { if (Array.isArray(D[k])) D[k] = Object.fromEntries(D[k]); });
    if (Array.isArray(D.services)) D.services = Object.fromEntries(D.services.map((x) => [x.key, x]));
    const pay = new URLSearchParams(location.search).get('payment');
    const parts = [];
    if (pay === 'unknown' || pay === 'pending') parts.push(h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: pay === 'pending' ? 'We’re still confirming your payment' : 'We couldn’t match that payment' }), h('p', { text: 'Refresh in a minute. If it doesn’t show as paid, write to omixa.team@gmail.com with your Paystack receipt.' }))));
    parts.push(h('section', {}, h('h2', { class: 'rs-h2', text: 'Your projects' }),
      D.mine.length ? h('div', { class: 'rs-grid' }, D.mine.map((p) => card(p))) : h('div', { class: 'in-card' }, h('p', {}, 'Start a project for your final-year project, MSc or PhD work. Write down your study details, get a plan to follow, add your questionnaire responses or cleaned data, run the usual tests with plain-English readings, and share it with your supervisor.')),
      h('p', { class: 'in-muted rs-limit', text: `${D.mine.length} of ${D.limit} projects on your plan.` })));
    if (D.shared.length) parts.push(h('section', {}, h('h2', { class: 'rs-h2', text: 'Shared with you' }), h('div', { class: 'rs-grid' }, D.shared.map((p) => card(p, true)))));
    parts.push(h('section', { class: 'in-card rs-help' }, h('h2', { text: 'Help from a specialist' }),
      h('p', { class: 'in-muted', text: 'Automated tools are quick, but sometimes you need a person. Open a project and choose “Get help”. Fixed prices below; anything else gets a quote before you pay.' }),
      h('ul', { class: 'rs-services' }, (D.packages || []).map((p) => h('li', {}, h('b', { text: p.label }), h('span', { text: p.about }), h('em', { class: 'rs-price', text: `${RUI.naira(p.price)} · delivered in ${p.days} days` })))),
      h('p', { class: 'in-muted', text: 'Specialists help you understand, check and improve your own work. They don’t write your project for you.' })));
    root.replaceChildren(...parts);
  }
  document.getElementById('rsNew').addEventListener('click', () => {
    const title = h('input', { class: 'qe-input', type: 'text', maxlength: 160, placeholder: 'For example: Effect of sleep on CGPA among undergraduates' });
    const level = h('select', { class: 'qe-input' }, Object.entries(D.levels).map(([k, v]) => h('option', { value: k }, v)));
    const fieldIn = h('input', { class: 'qe-input', type: 'text', maxlength: 120, placeholder: 'For example: Biochemistry' });
    ask('New research project', [field('Title', title), field('Level', level), field('Subject', fieldIn)], 'Create', async () => {
      const r = await post('/api/research/', { title: title.value, level: level.value, field: fieldIn.value });
      location.href = `/research/${r.project.id}?tab=details`;
    });
  });
  load().catch(() => root.replaceChildren(h('p', { class: 'in-err', text: 'Could not load. Reload the page to try again.' })));
})();
