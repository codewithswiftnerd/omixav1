// One Academy course: outline, enrol or buy, and the lesson player (video, reading, download, quiz, assignment).
(function () {
  const { h, post, naira, toast, day } = RUI;
  const root = document.getElementById('alRoot');
  const cid = root.dataset.cid;
  let C = null, current = null, quizResult = {};
  const ICON = { video: '▶', reading: '¶', material: '↓', quiz: '?', assignment: '✎' };
  const TYPE = { video: 'Video', reading: 'Reading', material: 'Download', quiz: 'Quiz', assignment: 'Assignment' };

  async function load() {
    const r = await Omixa.api(`/api/academy/courses/${cid}`);
    if (!r.ok) { root.replaceChildren(h('div', { class: 'in-card' }, h('p', { text: r.json.error || 'Course not found.' }), h('a', { class: 'kz-btn kz-btn-soft kz-btn-sm', href: '/academy' }, 'All courses'))); return; }
    C = r.json.course;
    const all = C.sections.flatMap((s) => s.lessons);
    if (!current || !all.find((l) => l.id === current)) {
      const done = new Set((C.enrollment || {}).done || []);
      current = (C.enrolled ? all.find((l) => !done.has(l.id)) || all[0] : all.find((l) => l.preview) || all[0] || {}).id;
    }
    render();
  }
  const done = () => new Set((C.enrollment || {}).done || []);
  const lessonById = (id) => C.sections.flatMap((s) => s.lessons).find((l) => l.id === id);

  function render() {
    const pay = new URLSearchParams(location.search).get('payment');
    const e = C.enrollment;
    const head = h('div', { class: 'al-head' },
      h('a', { class: 'qn-back', href: '/academy' }, 'All courses'),
      h('h1', { text: C.title }), h('p', { class: 'qn-sub', text: C.summary || '' }),
      h('p', { class: 'rs-meta', text: [`${C.lessons} lessons`, C.instructors.length ? 'with ' + C.instructors.join(', ') : null, `${C.learners} learners`].filter(Boolean).join(' · ') }),
      e ? h('div', { class: 'ac-progress is-big' }, h('span', { style: `width:${e.progress}%` }), h('em', { text: e.certificate ? 'Completed' : `${e.progress}% done` })) : enrolBox(),
      e && e.certificate ? h('div', { class: 'al-cert' }, h('b', { text: 'You finished this course.' }),
        h('a', { class: 'kz-btn kz-btn-sm', href: `/api/academy/certificates/${e.certificate}.pdf` }, 'Download your certificate'),
        h('a', { class: 'in-link', href: `/academy/certificate/${e.certificate}` }, `Anyone can check it: ${e.certificate}`)) : null);
    const outline = h('nav', { class: 'al-outline', 'aria-label': 'Lessons' }, C.sections.map((s) => h('div', {},
      h('b', { class: 'al-sec', text: s.title }),
      h('ul', {}, s.lessons.map((l) => {
        const open = C.enrolled || l.preview;
        return h('li', {}, h('button', { type: 'button', class: 'al-item' + (l.id === current ? ' is-on' : '') + (done().has(l.id) ? ' is-done' : ''), disabled: !open,
          onclick: () => { current = l.id; render(); window.scrollTo({ top: 0, behavior: 'smooth' }); } },
          h('span', { class: 'al-ico', 'aria-hidden': 'true', text: done().has(l.id) ? '✓' : ICON[l.type] }),
          h('span', {}, l.title, h('small', { text: [TYPE[l.type], l.minutes ? `${l.minutes} min` : null, !C.enrolled && l.preview ? 'Free preview' : null, !open ? 'Enrol to open' : null].filter(Boolean).join(' · ') }))));
      })))));
    root.replaceChildren(...[pay === 'success' ? h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'You’re enrolled' }), h('p', { text: 'Payment received. Start with the first lesson.' }))) : null,
      pay === 'failed' ? h('p', { class: 'in-err', text: 'The payment didn’t go through. Nothing was charged.' }) : null,
      head, h('div', { class: 'al-grid' }, h('div', { id: 'alLesson' }), outline)].filter(Boolean));
    lesson(document.getElementById('alLesson'));
  }

  function enrolBox() {
    if (!C.signed_in) return h('div', { class: 'al-enrol' }, h('b', { text: C.price ? naira(C.price) : 'Free' }), h('a', { class: 'kz-btn', href: `/login?next=${encodeURIComponent(location.pathname)}` }, 'Sign in to enrol'));
    if (!C.price || (C.included_in_pro && C.pro_member)) return h('div', { class: 'al-enrol' }, h('b', { text: C.price ? 'Included in your Pro plan' : 'Free course' }),
      h('button', { class: 'kz-btn', type: 'button', onclick: async (ev) => { ev.target.disabled = true; try { await post(`/api/academy/courses/${cid}/enroll`); current = null; await load(); } catch (ex) { toast(ex.message); ev.target.disabled = false; } } }, 'Enrol'));
    return h('div', { class: 'al-enrol' }, h('b', { text: naira(C.price) }), C.included_in_pro ? h('span', { class: 'in-muted', text: 'Free with Omixa Pro' }) : null,
      h('button', { class: 'kz-btn', type: 'button', onclick: async (ev) => { ev.target.disabled = true; try { const j = await post(`/api/academy/courses/${cid}/buy`); location.href = j.authorization_url; } catch (ex) { toast(ex.message); ev.target.disabled = false; } } }, `Buy for ${naira(C.price)}`));
  }

  function lesson(box) {
    const l = lessonById(current);
    if (!l) { box.append(h('div', { class: 'in-card' }, h('p', { text: 'This course has no lessons yet.' }))); return; }
    const card = h('section', { class: 'in-card al-lesson' }, h('span', { class: 'ac-cat', text: TYPE[l.type] }), h('h2', { text: l.title }));
    if (!('body' in l) && !l.embed && !l.quiz && !l.assignment && !l.file) {
      card.append(h('p', { class: 'in-muted', text: 'Enrol to open this lesson.' })); box.append(card); return;
    }
    if (l.embed) card.append(h('div', { class: 'al-video' }, h('iframe', { src: l.embed, title: l.title, allow: 'encrypted-media; picture-in-picture; fullscreen', allowfullscreen: true, loading: 'lazy', referrerpolicy: 'strict-origin-when-cross-origin' })));
    if (l.body) card.append(h('div', { class: 'al-body' }, l.body.split(/\n{2,}/).map((p) => h('p', { text: p }))));
    if (l.type === 'material') card.append(h('a', { class: 'kz-btn kz-btn-soft', href: `/api/academy/courses/${cid}/lessons/${l.id}/file` }, `Download ${l.file && l.file.name ? l.file.name : 'the file'}`));
    if (l.type === 'quiz') card.append(quiz(l));
    if (l.type === 'assignment') card.append(assignment(l));
    if (l.practice) card.append(h('p', { class: 'al-try' }, h('a', { class: 'kz-btn kz-btn-soft', href: l.practice.href, target: '_blank', rel: 'noopener' }, l.practice.label), h('small', { text: 'Opens in a new tab, so your lesson stays here.' })));
    if (C.enrolled && ['video', 'reading', 'material'].includes(l.type)) {
      card.append(h('div', { class: 'al-next' }, done().has(l.id) ? h('span', { class: 'in-pill is-active', text: 'Done' }) :
        h('button', { class: 'kz-btn', type: 'button', onclick: async () => { const j = await post(`/api/academy/courses/${cid}/lessons/${l.id}/done`); C.enrollment = j.enrollment; next(); } }, 'Mark as done and continue')));
    }
    box.append(card);
  }
  function next() {
    const all = C.sections.flatMap((s) => s.lessons);
    const i = all.findIndex((x) => x.id === current);
    if (all[i + 1]) current = all[i + 1].id;
    load();
  }

  function quiz(l) {
    const res = quizResult[l.id];
    const state = (C.enrollment && C.enrollment.quizzes || {})[l.id];
    const form = h('form', { class: 'al-quiz', onsubmit: async (ev) => {
      ev.preventDefault();
      const answers = {};
      l.quiz.questions.forEach((q) => { const c = form.querySelector(`input[name="${q.id}"]:checked`); if (c) answers[q.id] = parseInt(c.value, 10); });
      if (Object.keys(answers).length < l.quiz.questions.length) { toast('Answer every question first.'); return; }
      try { const j = await post(`/api/academy/courses/${cid}/lessons/${l.id}/quiz`, { answers }); quizResult[l.id] = j; C.enrollment = j.enrollment; render(); }
      catch (ex) { toast(ex.message); }
    } },
      h('p', { class: 'in-muted', text: `Pass mark ${l.quiz.pass_pct}%.` + (state ? ` Best so far ${state.best}%${state.passed ? ', passed' : ''}.` : '') }),
      l.quiz.questions.map((q, qi) => {
        const r = res && res.results.find((x) => x.id === q.id);
        return h('fieldset', { class: 'al-q' + (r ? (r.correct ? ' is-right' : ' is-wrong') : '') }, h('legend', { text: `${qi + 1}. ${q.text}` }),
          q.options.map((o, i) => h('label', { class: 'al-opt' }, h('input', { type: 'radio', name: q.id, value: i }), o)),
          r ? h('p', { class: 'al-why', text: r.correct ? (r.why ? `Right. ${r.why}` : 'Right.') : 'Not this one. Look back at the lesson and try again.' }) : null);
      }),
      res ? h('p', { class: res.passed ? 'al-pass' : 'in-err', text: res.passed ? `You scored ${res.score}%. Passed.` : `You scored ${res.score}%. You need ${res.pass_pct}%.${res.attempts_left != null ? ` ${res.attempts_left} attempts left.` : ''}` }) : null,
      C.enrolled ? h('button', { class: 'kz-btn', type: 'submit' }, res ? 'Try again' : 'Check my answers') : h('p', { class: 'in-muted', text: 'Enrol to take the quiz.' }));
    return form;
  }

  function assignment(l) {
    const mine = (C.submissions || []).filter((s) => s.lesson === l.id).sort((a, b) => b.created_at - a.created_at);
    const last = mine[0];
    const wrap = h('div', {}, h('div', { class: 'al-prompt' }, l.assignment.prompt.split(/\n{2,}/).map((p) => h('p', { text: p }))));
    if (last) wrap.append(h('div', { class: 'al-sub is-' + last.status }, h('b', { text: { submitted: 'Sent. Waiting for the instructor.', approved: 'Approved', needs_work: 'Needs more work' }[last.status] }),
      last.feedback ? h('p', { text: last.feedback }) : null, h('small', { text: day(last.created_at) })));
    if (C.enrolled && (!last || last.status === 'needs_work')) {
      const text = h('textarea', { class: 'qe-input', rows: 7, maxlength: 20000, placeholder: 'Your answer' });
      const file = h('input', { type: 'file', class: 'rs-file' });
      wrap.append(h('form', { class: 'al-assign', onsubmit: async (ev) => {
        ev.preventDefault();
        const fd = new FormData(); fd.append('text', text.value); if (file.files[0]) fd.append('file', file.files[0]);
        const r = await fetch(`/api/academy/courses/${cid}/lessons/${l.id}/assignment`, { method: 'POST', body: fd, credentials: 'include' });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { toast(j.error || 'Could not send.'); return; }
        toast('Sent to your instructor.'); load();
      } }, text, h('label', { class: 'in-field' }, 'Attach a file (optional)', file), h('button', { class: 'kz-btn', type: 'submit' }, 'Send to the instructor')));
    }
    return wrap;
  }

  load().catch(() => root.replaceChildren(h('p', { class: 'in-err', text: 'Could not load. Reload the page to try again.' })));
})();
