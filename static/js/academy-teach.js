// Omixa Academy for instructors: your courses, the course editor, learners and marking.
(function () {
  const { h, ask, post, naira, toast, day, field } = RUI;
  const root = document.getElementById('atRoot');
  const cid = root.dataset.cid;
  let T = null, tab = 'content', open = null;
  const STATUS = { draft: 'Draft', review: 'Waiting for Omixa review', published: 'Live', archived: 'Archived' };
  const nid = () => Math.random().toString(16).slice(2, 12).padEnd(10, '0');

  async function list() {
    const r = await Omixa.api('/api/academy/teach');
    if (r.status === 401) { Omixa.goLogin(); return; }
    if (!r.ok) { root.replaceChildren(h('div', { class: 'in-card' }, h('h1', {}, 'Teach on Omixa Academy'), h('p', { text: 'Teaching is by invitation. If you’d like to teach research methods, statistics or SPSS, write to omixa.team@gmail.com.' }))); return; }
    const d = r.json;
    root.replaceChildren(h('div', { class: 'qn-head' }, h('div', {}, h('h1', {}, 'Your courses'), h('p', { class: 'qn-sub', text: 'Build a course, send it for review, and Omixa puts it live.' })),
      h('button', { class: 'kz-btn', type: 'button', onclick: () => {
        const title = h('input', { class: 'qe-input', maxlength: 140, placeholder: 'For example: SPSS for final-year projects' });
        const cat = h('select', { class: 'qe-input' }, h('option', { value: '' }, 'Choose later'), d.categories.map((c) => h('option', { value: c.id }, c.name)));
        ask('New course', [field('Title', title), field('Category', cat)], 'Create', async () => { const j = await post('/api/academy/teach', { title: title.value, category: cat.value }); location.href = `/academy/teach/${j.course.id}`; });
      } }, 'New course')),
      d.courses.length ? h('div', { class: 'rs-grid' }, d.courses.map((c) => h('a', { class: 'ac-card', href: `/academy/teach/${c.id}` },
        h('span', { class: 'in-pill' + (c.status === 'published' ? ' is-active' : ''), text: STATUS[c.status] }), h('b', { text: c.title }),
        h('span', { class: 'rs-meta', text: `${c.lessons} lessons · ${c.learners} learners · ${c.price ? naira(c.price) : 'Free'}` }),
        c.review_note && c.status === 'draft' ? h('span', { class: 'in-err', text: `Omixa: ${c.review_note}` }) : null)))
        : h('div', { class: 'in-card' }, h('p', { text: 'No courses yet.' })));
  }

  async function edit() {
    const r = await Omixa.api(`/api/academy/teach/${cid}`);
    if (!r.ok) { root.replaceChildren(h('p', { class: 'in-err', text: r.json.error || 'Course not found.' })); return; }
    T = r.json; T.levels = Object.fromEntries(T.levels); T.types = Object.fromEntries(T.lesson_types);
    render();
  }

  function render() {
    const c = T.course;
    root.replaceChildren(...[h('a', { class: 'qn-back', href: '/academy/teach' }, 'Your courses'),
      h('div', { class: 'qn-head' }, h('div', {}, h('h1', { text: c.title }), h('p', { class: 'qn-sub' }, h('span', { class: 'in-pill' + (c.status === 'published' ? ' is-active' : ''), text: STATUS[c.status] }),
        c.status === 'published' ? h('a', { class: 'in-link', href: `/academy/learn/${c.id}` }, 'See it as a learner') : null)),
        c.status === 'draft' ? h('button', { class: 'kz-btn', type: 'button', onclick: async () => { try { await post(`/api/academy/teach/${cid}/review`); toast('Sent for review.'); edit(); } catch (ex) { toast(ex.message); } } }, 'Send for review') : null),
      c.review_note && c.status === 'draft' ? h('div', { class: 'omx-notice' }, h('div', {}, h('b', { text: 'Omixa asked for changes' }), h('p', { text: c.review_note }))) : null,
      T.problems.length && c.status === 'draft' ? h('p', { class: 'in-muted', text: 'Before review: ' + T.problems.join('; ') + '.' }) : null,
      h('nav', { class: 'qe-tabs', role: 'tablist' }, [['content', 'Content'], ['details', 'Details'], ['learners', 'Learners and marking']].map(([k, label]) =>
        h('button', { type: 'button', role: 'tab', 'aria-selected': tab === k ? 'true' : 'false', onclick: () => { tab = k; render(); } }, label))),
      h('div', { id: 'atBody' })].filter(Boolean));
    ({ content, details, learners })[tab](document.getElementById('atBody'));
  }

  function details(body) {
    const c = T.course;
    const title = h('input', { class: 'qe-input', value: c.title, maxlength: 140 });
    const summary = h('input', { class: 'qe-input', value: c.summary || '', maxlength: 300, placeholder: 'One line on what learners will be able to do' });
    const desc = h('textarea', { class: 'qe-input', rows: 7, maxlength: 8000, placeholder: 'Who it’s for, what it covers, what they need before starting' }, c.description || '');
    const cat = h('select', { class: 'qe-input' }, h('option', { value: '' }, 'Choose'), T.categories.map((x) => h('option', { value: x.id, selected: x.id === c.category }, x.name)));
    const level = h('select', { class: 'qe-input' }, Object.entries(T.levels).map(([k, v]) => h('option', { value: k, selected: k === c.level }, v)));
    const price = h('input', { class: 'qe-input', type: 'number', min: 0, step: 500, value: c.price || 0 });
    const pro = h('input', { type: 'checkbox', checked: !!c.included_in_pro });
    body.append(h('section', { class: 'in-card' }, field('Title', title), field('Summary', summary), field('Description', desc),
      h('div', { class: 'rs-two' }, field('Category', cat), field('Level', level), field('Price in naira (0 = free)', price)),
      h('label', { class: 'in-check' }, pro, 'Free for Omixa Pro members'),
      h('button', { class: 'kz-btn', type: 'button', onclick: async () => {
        try { await post(`/api/academy/teach/${cid}`, { title: title.value, summary: summary.value, description: desc.value, category: cat.value, level: level.value, price: parseInt(price.value || '0', 10), included_in_pro: pro.checked }); toast('Saved.'); edit(); }
        catch (ex) { toast(ex.message); }
      } }, 'Save details')));
  }

  // ---------------------------------------------------------------- content editor
  function content(body) {
    const S = T.course.sections;
    const save = async () => {
      try { const j = await post(`/api/academy/teach/${cid}`, { sections: S }); T.course.sections = j.course.sections; T.problems = j.problems; toast('Saved.'); render(); }
      catch (ex) { toast(ex.message); }
    };
    S.forEach((s, si) => {
      const sec = h('section', { class: 'in-card at-sec' },
        h('div', { class: 'at-sec-head' }, h('input', { class: 'qe-input at-sec-title', value: s.title, 'aria-label': 'Section title', oninput: (e) => { s.title = e.target.value; } }),
          h('button', { class: 'in-link in-danger', type: 'button', onclick: async () => { if (!s.lessons.length || await Omixa.confirm('Its lessons are removed too. Nothing changes for learners until you save the course.', { title: 'Remove this section?', confirmLabel: 'Remove' })) { S.splice(S.indexOf(s), 1); render(); } } }, 'Remove section')),
        h('ol', { class: 'at-lessons' }, s.lessons.map((l, li) => h('li', { class: open === l.id ? 'is-open' : '' },
          h('div', { class: 'at-row' }, h('span', { class: 'ac-cat', text: T.types[l.type] }), h('b', { text: l.title }), l.preview ? h('small', { text: 'Free preview' }) : null,
            h('span', { class: 'in-inline' },
              li > 0 ? h('button', { class: 'in-link', type: 'button', 'aria-label': 'Move up', onclick: () => { [s.lessons[li - 1], s.lessons[li]] = [s.lessons[li], s.lessons[li - 1]]; render(); } }, 'Up') : null,
              h('button', { class: 'in-link', type: 'button', onclick: () => { open = open === l.id ? null : l.id; render(); } }, open === l.id ? 'Close' : 'Edit'),
              h('button', { class: 'in-link in-danger', type: 'button', onclick: () => { s.lessons.splice(li, 1); render(); } }, 'Remove'))),
          open === l.id ? lessonForm(l) : null))),
        h('div', { class: 'in-inline at-add' }, Object.entries(T.types).map(([k, v]) => h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => {
          const l = { id: nid(), type: k, title: `New ${v.toLowerCase()}`, minutes: 0, preview: false, body: '' };
          if (k === 'quiz') l.quiz = { pass_pct: 70, questions: [{ id: nid(), text: '', options: ['', ''], answer: 0, why: '' }] };
          if (k === 'assignment') l.assignment = { prompt: '' };
          s.lessons.push(l); open = l.id; render();
        } }, `+ ${v}`))));
      body.append(sec);
    });
    body.append(h('div', { class: 'in-inline at-bottom' },
      h('button', { class: 'kz-btn kz-btn-soft', type: 'button', onclick: () => { S.push({ id: nid(), title: `Section ${S.length + 1}`, lessons: [] }); render(); } }, 'Add a section'),
      h('button', { class: 'kz-btn', type: 'button', onclick: save }, 'Save course')));
  }

  function lessonForm(l) {
    const f = h('div', { class: 'at-form' },
      field('Title', h('input', { class: 'qe-input', value: l.title, maxlength: 140, oninput: (e) => { l.title = e.target.value; } })),
      h('div', { class: 'rs-two' }, field('Minutes', h('input', { class: 'qe-input', type: 'number', min: 0, max: 600, value: l.minutes || 0, oninput: (e) => { l.minutes = parseInt(e.target.value || '0', 10); } })),
        h('label', { class: 'in-check' }, h('input', { type: 'checkbox', checked: !!l.preview, onchange: (e) => { l.preview = e.target.checked; } }), 'Free preview (anyone can open it)')));
    f.append(field('Let learners try it in Omixa (optional)', h('select', { class: 'qe-input', onchange: (e) => { l.practice = e.target.value; } }, [['', 'No link'], ['clean', 'Cleaning, with a sample survey file'], ['forms', 'Building a questionnaire'], ['project', 'Starting a research project'], ['research', 'Their research projects and analysis']].map(([k, t]) => h('option', { value: k, selected: k === (l.practice || '') }, t)))));
    if (l.type === 'video') f.append(field('YouTube or Vimeo link', h('input', { class: 'qe-input', value: l.video_url || '', placeholder: 'https://www.youtube.com/watch?v=…', oninput: (e) => { l.video_url = e.target.value; } })));
    if (['video', 'reading', 'material'].includes(l.type)) f.append(field(l.type === 'reading' ? 'Text' : 'Notes under the lesson (optional)', h('textarea', { class: 'qe-input', rows: l.type === 'reading' ? 10 : 4, maxlength: 20000, oninput: (e) => { l.body = e.target.value; } }, l.body || '')));
    if (l.type === 'material') {
      const file = h('input', { type: 'file', class: 'rs-file' });
      f.append(h('p', { class: 'in-muted', text: l.file ? `File: ${l.file.name}` : 'No file yet.' }), file,
        h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: async () => {
          if (!file.files[0]) return; const fd = new FormData(); fd.append('file', file.files[0]);
          const r = await fetch(`/api/academy/teach/${cid}/material`, { method: 'POST', body: fd, credentials: 'include' }); const j = await r.json().catch(() => ({}));
          if (!r.ok) { toast(j.error || 'Upload failed.'); return; } l.file = j.file; toast('Uploaded. Save the course to keep it.'); render();
        } }, 'Upload'));
    }
    if (l.type === 'assignment') f.append(field('What learners hand in', h('textarea', { class: 'qe-input', rows: 5, maxlength: 4000, oninput: (e) => { l.assignment.prompt = e.target.value; } }, l.assignment.prompt || '')));
    if (l.type === 'quiz') {
      f.append(field('Pass mark (%)', h('input', { class: 'qe-input at-small', type: 'number', min: 10, max: 100, value: l.quiz.pass_pct, oninput: (e) => { l.quiz.pass_pct = parseInt(e.target.value || '70', 10); } })));
      l.quiz.questions.forEach((q, qi) => f.append(h('fieldset', { class: 'at-q' }, h('legend', { text: `Question ${qi + 1}` }),
        h('input', { class: 'qe-input', value: q.text, placeholder: 'Question', oninput: (e) => { q.text = e.target.value; } }),
        q.options.map((o, oi) => h('div', { class: 'at-opt' }, h('input', { type: 'radio', name: `ans_${q.id}`, checked: q.answer === oi, title: 'Right answer', onchange: () => { q.answer = oi; } }),
          h('input', { class: 'qe-input', value: o, placeholder: `Answer ${oi + 1}`, oninput: (e) => { q.options[oi] = e.target.value; } }),
          q.options.length > 2 ? h('button', { class: 'in-link', type: 'button', onclick: () => { q.options.splice(oi, 1); if (q.answer >= q.options.length) q.answer = 0; render(); } }, 'Remove') : null)),
        q.options.length < 6 ? h('button', { class: 'in-link', type: 'button', onclick: () => { q.options.push(''); render(); } }, '+ Answer') : null,
        h('input', { class: 'qe-input', value: q.why || '', placeholder: 'Why the right answer is right (shown after a correct answer)', oninput: (e) => { q.why = e.target.value; } }),
        h('button', { class: 'in-link in-danger', type: 'button', onclick: () => { l.quiz.questions.splice(qi, 1); render(); } }, 'Remove question'))));
      f.append(h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: () => { l.quiz.questions.push({ id: nid(), text: '', options: ['', ''], answer: 0, why: '' }); render(); } }, 'Add a question'),
        h('p', { class: 'in-muted', text: 'Tick the circle next to the right answer. Learners never see the answers until they get them right.' }));
    }
    return f;
  }

  // ---------------------------------------------------------------- learners and marking
  async function learners(body) {
    const r = await Omixa.api(`/api/academy/teach/${cid}/learners`);
    const d = r.ok ? r.json : { learners: [], submissions: [] };
    const waiting = d.submissions.filter((s) => s.status === 'submitted');
    body.append(h('section', { class: 'in-card' }, h('h2', { text: `To mark (${waiting.length})` }),
      waiting.length ? waiting.map((s) => {
        const fb = h('textarea', { class: 'qe-input', rows: 3, placeholder: 'Feedback for the learner' });
        return h('div', { class: 'at-mark' }, h('b', { text: `${s.name} · ${s.lesson_title}` }), h('small', { text: day(s.created_at) }), h('p', { class: 'rs-details', text: s.text }),
          s.file ? h('a', { class: 'in-link', href: `/api/academy/teach/submissions/${s.id}/file` }, `Open ${s.file.name}`) : null, fb,
          h('div', { class: 'in-inline' }, h('button', { class: 'kz-btn kz-btn-sm', type: 'button', onclick: async () => { try { await post(`/api/academy/teach/submissions/${s.id}/grade`, { status: 'approved', feedback: fb.value }); toast('Approved.'); render(); } catch (ex) { toast(ex.message); } } }, 'Approve'),
            h('button', { class: 'kz-btn kz-btn-soft kz-btn-sm', type: 'button', onclick: async () => { try { await post(`/api/academy/teach/submissions/${s.id}/grade`, { status: 'needs_work', feedback: fb.value }); toast('Sent back.'); render(); } catch (ex) { toast(ex.message); } } }, 'Needs more work')));
      }) : h('p', { class: 'in-muted', text: 'Nothing to mark.' })),
      learnerCard(d.learners));

  }

  function learnerCard(rows) {
    const how = { free: 'Free', paid: 'Paid', pro: 'Pro', staff: 'Added by Omixa' };
    if (!rows.length) return h('section', { class: 'in-card' }, h('h2', { text: 'Learners (0)' }), h('p', { class: 'in-muted', text: 'No learners yet.' }));
    const body = h('tbody', {}, rows.map((x) => h('tr', {},
      h('td', {}, x.name || '', h('small', { text: x.email })),
      h('td', { text: day(x.enrolled_at) }),
      h('td', { text: how[x.source] || x.source }),
      h('td', { text: x.completed_at ? 'Completed' : `${x.progress}%` }))));
    const head = h('thead', {}, h('tr', {}, ['Learner', 'Joined', 'How', 'Progress'].map((t) => h('th', { text: t }))));
    return h('section', { class: 'in-card' }, h('h2', { text: `Learners (${rows.length})` }), h('div', { class: 'in-table-wrap' }, h('table', { class: 'in-table' }, head, body)));
  }

  (cid ? edit() : list()).catch(() => root.replaceChildren(h('p', { class: 'in-err', text: 'Could not load. Reload the page to try again.' })));
})();
