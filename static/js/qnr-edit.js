// Questionnaire editor: questions, settings, share and responses. Saves on its own as you type.
(function () {
  'use strict';
  const { esc, api } = Omixa;
  const root = document.getElementById('qe');
  const QID = root.dataset.qid;
  const $ = (id) => document.getElementById(id);
  const CHOICE = ['single_choice', 'multi_choice', 'dropdown', 'ranking'];
  const NO_ANSWER = ['statement', 'page_break'];
  const OPS_FOR = {
    single_choice: ['is', 'is_not', 'answered', 'not_answered'], dropdown: ['is', 'is_not', 'answered', 'not_answered'],
    multi_choice: ['includes', 'excludes', 'answered', 'not_answered'], yes_no: ['is', 'is_not', 'answered', 'not_answered'],
    linear_scale: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'answered', 'not_answered'], rating: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'answered', 'not_answered'],
    number: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'answered', 'not_answered'],
  };
  const OP_LABEL = { is: 'is', is_not: 'is not', includes: 'includes', excludes: "doesn't include", eq: 'is equal to', ne: 'is not equal to',
    gt: 'is more than', gte: 'is at least', lt: 'is less than', lte: 'is at most', answered: 'has an answer', not_answered: 'has no answer' };
  const opsFor = (q) => OPS_FOR[q.type] || ['answered', 'not_answered'];
  const needsChoice = (op) => ['is', 'is_not', 'includes', 'excludes'].includes(op);
  const needsNumber = (op) => ['eq', 'ne', 'gt', 'gte', 'lt', 'lte'].includes(op);
  const STATUS = { draft: 'Draft', live: 'Live', closed: 'Closed' };
  const ACCENTS = [['violet', 'Violet'], ['indigo', 'Indigo'], ['glow', 'Purple'], ['ink', 'Ink']];
  const TYPE_HELP = {
    short_text: 'A name, a town, a short reply', long_text: 'Longer thoughts and comments', single_choice: 'Pick one from a list',
    multi_choice: 'Pick any that apply', dropdown: 'Pick one from a long list', yes_no: 'A quick yes or no',
    linear_scale: '1 to 5, 0 to 10 and so on', rating: 'Stars, like a review', likert: 'Agree or disagree with several statements',
    number: 'Age, income, household size', email: 'Checked to look like an email', phone: 'Checked to look like a number',
    date: 'A day on the calendar', time: 'A time of day', ranking: 'Put options in order', statement: 'A heading or instructions, no answer', page_break: 'Split a long form into pages',
  };
  let Q = null, TYPES = {}, PLAN = null, url = '', openId = null, dirty = false, saving = false, timer = null, retryTimer = null;
  let respView = 'summary', respOffset = 0, respFilter = '';

  const rid = (p) => p + '_' + Math.random().toString(16).slice(2, 10);
  function msg(text, kind) { const m = $('qeMsg'); if (!text) { m.className = 'alert hidden'; return; } m.className = 'alert alert-' + (kind || 'info'); m.innerHTML = text; }

  // ------------------------------------------------------------------ load + save
  async function load() {
    const r = await api('/api/questionnaires/' + encodeURIComponent(QID));
    if (r.status === 401) { Omixa.goLogin(); return; }
    if (!r.ok) { root.innerHTML = `<a class="qn-back" href="/questionnaires">All questionnaires</a><p class="alert alert-error">${esc(r.json.error || 'Could not open this questionnaire.')}</p>`; return; }
    Q = r.json.questionnaire; TYPES = r.json.types; url = r.json.url; PLAN = r.json.plan;
    $('qeTitle').value = Q.title === 'Untitled questionnaire' ? '' : Q.title;
    $('qeDesc').value = Q.description || '';
    $('qePreview').href = `/f/${Q.public_id}?preview=1`;
    renderTypes(); renderList(); renderSettings(); renderHeader();
    const tab = (location.hash || '').slice(1);
    showTab(['questions', 'settings', 'share', 'responses'].includes(tab) ? tab : 'questions');
  }

  function payload() {
    return { title: $('qeTitle').value.trim() || 'Untitled questionnaire', description: $('qeDesc').value, questions: Q.questions, settings: Q.settings };
  }
  function changed() {
    dirty = true; setSaved('Saving…');
    clearTimeout(timer); timer = setTimeout(save, 700);
  }
  function setSaved(t) { $('qeSaved').textContent = t; }
  async function save() {
    if (saving) { clearTimeout(timer); timer = setTimeout(save, 400); return true; }
    if (!dirty) return true;
    saving = true; dirty = false; clearTimeout(retryTimer);
    const r = await api('/api/questionnaires/' + encodeURIComponent(QID), { method: 'PUT', body: payload() });
    saving = false;
    if (!r.ok) {
      dirty = true;
      if (r.status === 401) { setSaved('Signed out. Sign in again to keep editing.'); return false; }
      setSaved(r.status === 400 ? (r.json.error || 'Not saved') : 'Not saved yet. Trying again…');
      if (r.status !== 400) retryTimer = setTimeout(save, 4000);
      return false;
    }
    mergeServer(r.json.questionnaire);
    if (!dirty) setSaved('Saved');
    return true;
  }
  // Keep what the person is typing; take only what the server assigns (answer codes, variable names, version).
  function mergeServer(s) {
    const byId = Object.fromEntries(s.questions.map((q) => [q.id, q]));
    Q.questions.forEach((q) => {
      const sq = byId[q.id]; if (!sq) return;
      if (!q.var) q.var = sq.var;
      ['options', 'rows'].forEach((k) => {
        if (!q[k] || !sq[k]) return;
        const codes = Object.fromEntries(sq[k].map((o) => [o.id, o.code]));
        q[k].forEach((o) => { if (o.code == null && codes[o.id] != null) o.code = codes[o.id]; });
      });
    });
    Object.assign(Q, { version: s.version, status: s.status, responses: s.responses, updated_at: s.updated_at });
    renderHeader();
  }
  window.addEventListener('beforeunload', (e) => { if (dirty || saving) { e.preventDefault(); e.returnValue = ''; } });

  // ------------------------------------------------------------------ header + tabs
  function renderHeader() {
    const pill = $('qeStatus');
    pill.className = 'qn-pill is-' + Q.status; pill.textContent = STATUS[Q.status];
    $('qePublish').textContent = Q.status === 'draft' ? 'Publish' : 'Share';
    $('qeCount').textContent = Q.responses ? `(${Q.responses.toLocaleString()})` : '';
  }
  function showTab(name) {
    ['questions', 'settings', 'share', 'responses'].forEach((t) => {
      $('t-' + t).setAttribute('aria-selected', String(t === name));
      $('p-' + t).hidden = t !== name;
    });
    history.replaceState(null, '', '#' + name);
    if (name === 'share') renderShare();
    if (name === 'responses') { respOffset = 0; renderResponses(); }
  }
  document.querySelector('.qe-tabs').addEventListener('click', (e) => { const b = e.target.closest('[role=tab]'); if (b) showTab(b.id.slice(2)); });
  document.querySelector('.qe-tabs').addEventListener('keydown', (e) => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    const tabs = [...document.querySelectorAll('.qe-tabs [role=tab]')];
    const i = tabs.indexOf(document.activeElement); if (i < 0) return;
    const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
    next.focus(); showTab(next.id.slice(2));
  });
  $('qeTitle').addEventListener('input', changed);
  $('qeDesc').addEventListener('input', changed);
  $('qePreview').addEventListener('mousedown', () => { if (dirty) save(); });
  $('qePublish').addEventListener('click', async () => {
    if (Q.status !== 'draft') return showTab('share');
    await publish();
  });

  async function publish() {
    clearTimeout(timer); await save();
    const r = await api(`/api/questionnaires/${QID}/status`, { method: 'POST', body: { status: 'live' } });
    if (!r.ok) {
      const list = (r.json.problems || []).map((p) => `<li>${esc(p)}</li>`).join('');
      if (r.json.upgrade_required) { msg(`${esc(r.json.error)} <a href="/questionnaires">See your questionnaires</a> · <a href="/pricing">Pro</a>`, 'error'); return; }
      msg(`<div><strong>Almost there.</strong> ${list ? `<ul class="qe-problems">${list}</ul>` : esc(r.json.error || '')}</div>`, 'error');
      showTab('questions');
      return;
    }
    msg('');
    Q.status = r.json.questionnaire.status; renderHeader(); showTab('share');
  }

  // ------------------------------------------------------------------ questions
  function defaults(type) {
    const q = { id: rid('q'), type, title: '', help: '', required: false, var: '' };
    if (CHOICE.includes(type)) q.options = [{ id: rid('o'), label: 'Option 1' }, { id: rid('o'), label: 'Option 2' }];
    if (type === 'likert') {
      q.rows = [{ id: rid('r'), label: 'Statement 1' }, { id: rid('r'), label: 'Statement 2' }];
      q.options = ['Strongly disagree', 'Disagree', 'Neutral', 'Agree', 'Strongly agree'].map((l) => ({ id: rid('o'), label: l }));
    }
    if (type === 'linear_scale') Object.assign(q, { min: 1, max: 5, min_label: '', max_label: '' });
    if (type === 'rating') q.max = 5;
    if (type === 'number') Object.assign(q, { min: null, max: null, integer: false });
    if (type === 'multi_choice') Object.assign(q, { min_select: 0, max_select: 0 });
    if (type === 'single_choice' || type === 'multi_choice') q.other = false;
    return q;
  }
  function changeType(q, type) {
    const fresh = defaults(type);
    const keep = { id: q.id, title: q.title, help: q.help, required: type !== 'statement' && q.required, var: q.var };
    if (q.options && fresh.options && type !== 'likert' && q.type !== 'likert') fresh.options = q.options;
    Object.keys(q).forEach((k) => delete q[k]);
    Object.assign(q, fresh, keep, { type });
  }

  function choicesOf(q) {
    if (q.type === 'yes_no') return [['yes', 'Yes'], ['no', 'No']];
    const out = (q.options || []).map((o) => [o.id, o.label || 'Untitled option']);
    if (q.other) out.push(['__other', 'Other']);
    return out;
  }
  const earlierOf = (q) => { const i = Q.questions.indexOf(q); return Q.questions.slice(0, i).filter((x) => !NO_ANSWER.includes(x.type)); };
  function newRule(target) {
    const op = opsFor(target)[0];
    return { q: target.id, op, value: needsChoice(op) ? (choicesOf(target)[0] || [''])[0] : needsNumber(op) ? '' : undefined };
  }
  // Conditions may only point at earlier questions. After moving or deleting, drop the ones that no longer can.
  function pruneLogic() {
    let removed = 0;
    Q.questions.forEach((q) => {
      if (!q.show_if) return;
      const earlier = Object.fromEntries(earlierOf(q).map((x) => [x.id, x]));
      const keep = q.show_if.rules.filter((r) => {
        const t = earlier[r.q];
        if (!t || !opsFor(t).includes(r.op)) return false;
        if (needsChoice(r.op) && !choicesOf(t).some(([id]) => id === r.value)) return false;
        return true;
      });
      removed += q.show_if.rules.length - keep.length;
      q.show_if = keep.length ? { match: q.show_if.match, rules: keep } : null;
    });
    return removed;
  }
  function describe(cond) {
    if (!cond) return '';
    const parts = cond.rules.map((r) => {
      const t = Q.questions.find((x) => x.id === r.q); if (!t) return '';
      const name = t.title ? `“${t.title.length > 40 ? t.title.slice(0, 38) + '…' : t.title}”` : 'an earlier question';
      let val = '';
      if (needsChoice(r.op)) val = ` ${(choicesOf(t).find(([id]) => id === r.value) || ['', '?'])[1]}`;
      if (needsNumber(r.op)) val = ` ${r.value}`;
      return `${name} ${OP_LABEL[r.op]}${val}`;
    });
    return parts.join(cond.match === 'any' ? ' or ' : ' and ');
  }
  function logicBox(q) {
    const noun = q.type === 'page_break' ? 'page' : q.type === 'statement' ? 'text' : 'question';
    const earlier = earlierOf(q);
    if (!q.show_if) {
      return `<div class="qe-logic">${earlier.length
        ? `<button type="button" class="qe-link" data-logic="add">Show this ${noun} only if…</button>`
        : `<span class="hint">Conditions can use questions that come before this one.</span>`}</div>`;
    }
    const rows = q.show_if.rules.map((r, i) => {
      const t = Q.questions.find((x) => x.id === r.q) || earlier[0];
      let valueCtl = '';
      if (needsChoice(r.op)) valueCtl = `<select class="qe-input" data-rule="${i}" data-rf="value" aria-label="Answer">${choicesOf(t).map(([id, l]) => `<option value="${esc(id)}" ${id === r.value ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
      if (needsNumber(r.op)) valueCtl = `<input class="qe-input" type="number" data-rule="${i}" data-rf="value" value="${esc(r.value ?? '')}" aria-label="Number" placeholder="Number">`;
      return `<div class="qe-rule">
        <select class="qe-input" data-rule="${i}" data-rf="q" aria-label="Earlier question">${earlier.map((x) => `<option value="${esc(x.id)}" ${x.id === r.q ? 'selected' : ''}>${esc(x.var)}: ${esc((x.title || 'Untitled question').slice(0, 60))}</option>`).join('')}</select>
        <select class="qe-input" data-rule="${i}" data-rf="op" aria-label="Condition">${opsFor(t).map((op) => `<option value="${op}" ${op === r.op ? 'selected' : ''}>${OP_LABEL[op]}</option>`).join('')}</select>
        ${valueCtl}
        <button type="button" class="qe-x" data-logic="rm" data-i="${i}" aria-label="Remove condition ${i + 1}">Remove</button></div>`;
    }).join('');
    return `<div class="qe-logic is-on">
      <div class="qe-logic-head"><b>Show this ${noun} only when</b>
      ${q.show_if.rules.length > 1 ? `<select class="qe-input qe-match" data-rf="match" aria-label="How conditions combine"><option value="all" ${q.show_if.match !== 'any' ? 'selected' : ''}>all of these are true</option><option value="any" ${q.show_if.match === 'any' ? 'selected' : ''}>any of these is true</option></select>` : ''}</div>
      ${rows}
      <div class="qe-logic-foot"><button type="button" class="qe-link" data-logic="add">Add another condition</button>
      <button type="button" class="qe-link is-danger" data-logic="clear">Always show it</button></div></div>`;
  }

  function renderTypes() {
    $('qeTypes').innerHTML = Object.entries(TYPES).map(([k, label]) =>
      `<button type="button" class="qe-type" data-add="${esc(k)}"><b>${esc(label)}</b><span>${esc(TYPE_HELP[k] || '')}</span></button>`).join('');
  }
  $('qeAddBtn').addEventListener('click', () => {
    const open = $('qeTypes').hidden;
    $('qeTypes').hidden = !open; $('qeAddBtn').setAttribute('aria-expanded', String(open));
    if (open) $('qeTypes').querySelector('button').focus();
  });
  $('qeTypes').addEventListener('click', (e) => {
    const b = e.target.closest('[data-add]'); if (!b) return;
    const q = defaults(b.dataset.add);
    const at = openId ? Q.questions.findIndex((x) => x.id === openId) + 1 : Q.questions.length;
    Q.questions.splice(at || Q.questions.length, 0, q);
    openId = q.id; $('qeTypes').hidden = true; $('qeAddBtn').setAttribute('aria-expanded', 'false');
    renderList(); changed();
    const card = document.querySelector(`[data-q="${q.id}"]`);
    card.scrollIntoView({ block: 'center', behavior: 'smooth' });
    card.querySelector('[data-f=title]').focus();
  });

  function optionRows(q, key, noun) {
    const items = q[key] || [];
    return `<div class="qe-opts" data-list="${key}">
      ${items.map((o, i) => `<div class="qe-opt">
        <span class="qe-opt-mark ${q.type === 'multi_choice' ? 'is-box' : ''} ${key === 'rows' || q.type === 'dropdown' || q.type === 'ranking' || q.type === 'likert' ? 'is-num' : ''}" aria-hidden="true">${key === 'rows' || ['dropdown', 'ranking', 'likert'].includes(q.type) ? i + 1 : ''}</span>
        <input class="qe-input" data-opt="${key}" data-i="${i}" value="${esc(o.label)}" maxlength="200" aria-label="${noun} ${i + 1}">
        <button type="button" class="qe-x" data-rm="${key}" data-i="${i}" aria-label="Remove ${noun.toLowerCase()} ${i + 1}" ${items.length <= 1 ? 'disabled' : ''}>Remove</button></div>`).join('')}
      <button type="button" class="qe-link" data-addopt="${key}">Add ${noun.toLowerCase()}</button>
    </div>`;
  }

  function editor(q) {
    const t = q.type, isStatement = t === 'statement';
    if (t === 'page_break') {
      return `<div class="qe-edit">
        <label class="qe-field"><span class="qe-label">Page title (optional)</span><input class="qe-input qe-qtitle" data-f="title" value="${esc(q.title)}" maxlength="300" placeholder="For example: Your household"></label>
        <label class="qe-field"><span class="qe-label">Text at the top of the page (optional)</span><textarea class="qe-input" rows="2" data-f="help" maxlength="1000">${esc(q.help || '')}</textarea></label>
        ${logicBox(q)}
        <div class="qe-foot"><span class="hint">Everything below this, up to the next page, appears on its own page.</span>
        <div class="qe-tools"><button type="button" class="qe-link" data-act="up">Move up</button><button type="button" class="qe-link" data-act="down">Move down</button>
        <button type="button" class="qe-link is-danger" data-act="del">Remove page break</button><button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-act="done">Done</button></div></div></div>`;
    }
    let body = '';
    if (CHOICE.includes(t)) body += optionRows(q, 'options', 'Option');
    if (t === 'single_choice' || t === 'multi_choice') body += `<label class="qe-check is-inline"><input type="checkbox" data-f="other" ${q.other ? 'checked' : ''}><span>Add an “Other” answer people can type</span></label>`;
    if (t === 'multi_choice') body += `<div class="qe-row2"><label class="qe-field"><span class="qe-label">Least they must pick</span><input class="qe-input" type="number" min="0" data-f="min_select" value="${q.min_select || ''}" placeholder="Any"></label>
      <label class="qe-field"><span class="qe-label">Most they can pick</span><input class="qe-input" type="number" min="0" data-f="max_select" value="${q.max_select || ''}" placeholder="No limit"></label></div>`;
    if (t === 'likert') body += `<div class="qe-row2 is-top"><div><span class="qe-label">Statements (rows)</span>${optionRows(q, 'rows', 'Statement')}</div><div><span class="qe-label">Answers (columns)</span>${optionRows(q, 'options', 'Answer')}</div></div>`;
    if (t === 'linear_scale') body += `<div class="qe-row2">
      <label class="qe-field"><span class="qe-label">From</span><select class="qe-input" data-f="min">${[0, 1].map((n) => `<option ${q.min === n ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      <label class="qe-field"><span class="qe-label">To</span><select class="qe-input" data-f="max">${[2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => `<option ${q.max === n ? 'selected' : ''}>${n}</option>`).join('')}</select></label></div>
      <div class="qe-row2"><label class="qe-field"><span class="qe-label">Label for ${q.min} (optional)</span><input class="qe-input" data-f="min_label" value="${esc(q.min_label || '')}" maxlength="60" placeholder="Very hard"></label>
      <label class="qe-field"><span class="qe-label">Label for ${q.max} (optional)</span><input class="qe-input" data-f="max_label" value="${esc(q.max_label || '')}" maxlength="60" placeholder="Very easy"></label></div>`;
    if (t === 'rating') body += `<label class="qe-field is-narrow"><span class="qe-label">Number of stars</span><select class="qe-input" data-f="max">${[3, 4, 5, 6, 7, 8, 9, 10].map((n) => `<option ${q.max === n ? 'selected' : ''}>${n}</option>`).join('')}</select></label>`;
    if (t === 'number') body += `<div class="qe-row2"><label class="qe-field"><span class="qe-label">Smallest allowed</span><input class="qe-input" type="number" data-f="min" value="${q.min ?? ''}" placeholder="Any"></label>
      <label class="qe-field"><span class="qe-label">Largest allowed</span><input class="qe-input" type="number" data-f="max" value="${q.max ?? ''}" placeholder="Any"></label></div>
      <label class="qe-check is-inline"><input type="checkbox" data-f="integer" ${q.integer ? 'checked' : ''}><span>Whole numbers only</span></label>`;
    if (t === 'short_text' || t === 'long_text') body += `<label class="qe-field"><span class="qe-label">Hint inside the box (optional)</span><input class="qe-input" data-f="placeholder" value="${esc(q.placeholder || '')}" maxlength="120"></label>`;

    return `<div class="qe-edit">
      <div class="qe-row2 is-title">
        <label class="qe-field"><span class="qe-label">${isStatement ? 'Heading' : 'Question'}</span>
          <input class="qe-input qe-qtitle" data-f="title" value="${esc(q.title)}" maxlength="300" placeholder="${isStatement ? 'For example: About your household' : 'Type the question'}"></label>
        <label class="qe-field"><span class="qe-label">Type</span>
          <select class="qe-input" data-f="type">${Object.entries(TYPES).filter(([k]) => k !== 'page_break').map(([k, l]) => `<option value="${esc(k)}" ${k === t ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
      </div>
      <label class="qe-field"><span class="qe-label">${isStatement ? 'Text' : 'Extra explanation (optional)'}</span>
        <textarea class="qe-input" rows="${isStatement ? 3 : 1}" data-f="help" maxlength="1000">${esc(q.help || '')}</textarea></label>
      ${body}
      ${logicBox(q)}
      <div class="qe-foot">
        ${isStatement ? '' : `<label class="qe-switch"><input type="checkbox" data-f="required" ${q.required ? 'checked' : ''}><span>Required</span></label>
        <label class="qe-var"><span>Column name in exports</span><input class="qe-input" data-f="var" value="${esc(q.var || '')}" maxlength="32" placeholder="Q1" spellcheck="false" autocapitalize="off"></label>`}
        <div class="qe-tools">
          <button type="button" class="qe-link" data-act="up">Move up</button>
          <button type="button" class="qe-link" data-act="down">Move down</button>
          <button type="button" class="qe-link" data-act="dup">Copy</button>
          <button type="button" class="qe-link is-danger" data-act="del">Delete</button>
          <button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-act="done">Done</button>
        </div>
      </div>
    </div>`;
  }

  function preview(q) {
    const t = q.type;
    if (CHOICE.includes(t)) return `<span class="qe-sum">${esc(q.options.map((o) => o.label).slice(0, 4).join(' · '))}${q.options.length > 4 ? ` and ${q.options.length - 4} more` : ''}</span>`;
    if (t === 'likert') return `<span class="qe-sum">${q.rows.length} statements, ${q.options.length} answers</span>`;
    if (t === 'linear_scale') return `<span class="qe-sum">${q.min} to ${q.max}</span>`;
    if (t === 'rating') return `<span class="qe-sum">${q.max} stars</span>`;
    if (t === 'statement' && q.help) return `<span class="qe-sum">${esc(q.help.slice(0, 120))}</span>`;
    return '';
  }

  function renderList() {
    const pruned = pruneLogic();
    if (pruned) msg(`${pruned === 1 ? 'A condition was' : `${pruned} conditions were`} removed because the question it used now comes later or was deleted.`, 'info');
    const list = $('qeList');
    if (!Q.questions.length) {
      list.innerHTML = `<li class="qe-none"><p><b>Start with your first question.</b> Tap “Add a question” and pick a type. You can change the type later.</p></li>`;
      return;
    }
    let n = 0, pageNo = 1;
    list.innerHTML = Q.questions.map((q) => {
      const open = q.id === openId;
      const cond = q.show_if ? `<span class="qe-cond">Only if ${esc(describe(q.show_if))}</span>` : '';
      if (q.type === 'page_break') {
        pageNo += 1;
        return `<li class="qe-card is-page ${open ? 'is-open' : ''}" data-q="${esc(q.id)}">
          <button type="button" class="qe-card-head" data-act="toggle" aria-expanded="${open}">
            <span class="qe-card-text"><b>Page ${pageNo}${q.title ? `: ${esc(q.title)}` : ''}</b>${open ? '' : cond}</span></button>
          ${open ? editor(q) : ''}</li>`;
      }
      const num = q.type === 'statement' ? '' : ++n;
      return `<li class="qe-card ${open ? 'is-open' : ''} ${q.type === 'statement' ? 'is-statement' : ''}" data-q="${esc(q.id)}">
        <button type="button" class="qe-card-head" data-act="toggle" aria-expanded="${open}">
          <span class="qe-num">${num}</span>
          <span class="qe-card-text"><b>${esc(q.title || (q.type === 'statement' ? 'Text block' : 'Untitled question'))}${q.required ? '<i class="qe-req" title="Required"> *</i>' : ''}</b>
          <small>${esc(TYPES[q.type])}</small>${open ? '' : preview(q) + cond}</span>
        </button>
        ${open ? editor(q) : ''}
      </li>`;
    }).join('');
  }

  const qOf = (el) => { const li = el.closest('[data-q]'); return li && Q.questions.find((x) => x.id === li.dataset.q); };

  $('qeList').addEventListener('input', (e) => {
    const el = e.target, q = qOf(el); if (!q) return;
    if (el.dataset.rf === 'value' && el.type === 'number') { q.show_if.rules[+el.dataset.rule].value = el.value === '' ? '' : Number(el.value); return changed(); }
    if (el.dataset.rf) return;
    if (el.dataset.opt) { q[el.dataset.opt][+el.dataset.i].label = el.value; return changed(); }
    const f = el.dataset.f; if (!f || el.tagName === 'SELECT' || el.type === 'checkbox') return;
    if (['min_select', 'max_select'].includes(f)) q[f] = el.value === '' ? 0 : Math.max(0, parseInt(el.value, 10) || 0);
    else if (q.type === 'number' && (f === 'min' || f === 'max')) q[f] = el.value === '' ? null : Number(el.value);
    else q[f] = el.value;
    if (f === 'title') { const b = el.closest('[data-q]').querySelector('.qe-card-text b'); if (b) b.firstChild.textContent = el.value || 'Untitled question'; }
    changed();
  });
  $('qeList').addEventListener('change', (e) => {
    const el = e.target, q = qOf(el); if (!q) return;
    if (el.dataset.rf) {
      if (el.dataset.rf === 'match') { q.show_if.match = el.value; changed(); return; }
      const i = +el.dataset.rule, r = q.show_if.rules[i];
      if (el.dataset.rf === 'q') q.show_if.rules[i] = newRule(Q.questions.find((x) => x.id === el.value));
      if (el.dataset.rf === 'op') {
        const t = Q.questions.find((x) => x.id === r.q);
        const kind = (op) => (needsChoice(op) ? 'c' : needsNumber(op) ? 'n' : '');
        if (kind(el.value) !== kind(r.op)) r.value = needsChoice(el.value) ? (choicesOf(t)[0] || [''])[0] : needsNumber(el.value) ? '' : undefined;
        r.op = el.value;
      }
      if (el.dataset.rf === 'value' && el.tagName === 'SELECT') r.value = el.value;
      if (el.dataset.rf === 'value' && el.type === 'number') return;
      renderList(); changed(); focusIn(q.id, `[data-rule="${i}"][data-rf="${el.dataset.rf}"]`);
      return;
    }
    const f = el.dataset.f;
    if (el.type === 'checkbox' && f) { q[f] = el.checked; changed(); if (f === 'required') renderKeepFocus(el); return; }
    if (el.tagName === 'SELECT') {
      if (f === 'type') { changeType(q, el.value); renderList(); changed(); focusIn(q.id, '[data-f=type]'); return; }
      q[f] = parseInt(el.value, 10); renderList(); changed(); focusIn(q.id, `[data-f=${f}]`);
    }
  });
  $('qeList').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || !e.target.dataset.opt) return;
    e.preventDefault();
    const q = qOf(e.target), key = e.target.dataset.opt, i = +e.target.dataset.i;
    q[key].splice(i + 1, 0, { id: rid(key === 'rows' ? 'r' : 'o'), label: '' });
    renderList(); changed();
    focusIn(q.id, `[data-opt=${key}][data-i="${i + 1}"]`);
  });
  $('qeList').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    const q = qOf(b); if (!q) return;
    const idx = Q.questions.indexOf(q);
    if (b.dataset.addopt) {
      const key = b.dataset.addopt, list = q[key];
      list.push({ id: rid(key === 'rows' ? 'r' : 'o'), label: `${key === 'rows' ? 'Statement' : 'Option'} ${list.length + 1}` });
      renderList(); changed(); const inp = document.querySelector(`[data-q="${q.id}"] [data-opt=${key}][data-i="${list.length - 1}"]`); inp.focus(); inp.select();
      return;
    }
    if (b.dataset.logic) {
      const earlier = earlierOf(q);
      if (b.dataset.logic === 'add') {
        const rule = newRule(earlier[earlier.length - 1]);
        q.show_if = q.show_if ? { ...q.show_if, rules: [...q.show_if.rules, rule] } : { match: 'all', rules: [rule] };
      }
      if (b.dataset.logic === 'rm') { q.show_if.rules.splice(+b.dataset.i, 1); if (!q.show_if.rules.length) q.show_if = null; }
      if (b.dataset.logic === 'clear') q.show_if = null;
      renderList(); changed();
      focusIn(q.id, q.show_if ? '.qe-rule:last-of-type [data-rf="q"]' : '[data-logic="add"]');
      return;
    }
    if (b.dataset.rm) { q[b.dataset.rm].splice(+b.dataset.i, 1); renderList(); changed(); focusIn(q.id, `[data-addopt=${b.dataset.rm}]`); return; }
    const act = b.dataset.act;
    if (act === 'toggle') { openId = openId === q.id ? null : q.id; renderList(); if (openId) focusIn(q.id, '[data-f=title]'); return; }
    if (act === 'done') { openId = null; renderList(); focusIn(q.id, '.qe-card-head'); return; }
    if (act === 'up' && idx > 0) { [Q.questions[idx - 1], Q.questions[idx]] = [Q.questions[idx], Q.questions[idx - 1]]; renderList(); changed(); focusIn(q.id, '[data-act=up]'); }
    if (act === 'down' && idx < Q.questions.length - 1) { [Q.questions[idx + 1], Q.questions[idx]] = [Q.questions[idx], Q.questions[idx + 1]]; renderList(); changed(); focusIn(q.id, '[data-act=down]'); }
    if (act === 'dup') {
      const copy = JSON.parse(JSON.stringify(q));
      copy.id = rid('q'); copy.var = '';
      ['options', 'rows'].forEach((k) => { if (copy[k]) copy[k].forEach((o) => { o.id = rid(k === 'rows' ? 'r' : 'o'); delete o.code; }); });
      Q.questions.splice(idx + 1, 0, copy); openId = copy.id; renderList(); changed(); focusIn(copy.id, '[data-f=title]');
    }
    if (act === 'del') {
      if (Q.responses && !NO_ANSWER.includes(q.type) && !window.confirm('People have already answered this questionnaire. Delete this question? Its answers will no longer show in exports.')) return;
      Q.questions.splice(idx, 1); openId = null; renderList(); changed();
      showUndo(q, idx);
    }
  });
  function showUndo(q, idx) {
    msg(`Question deleted. <button type="button" class="qe-link" id="qeUndo">Undo</button>`, 'info');
    $('qeUndo').addEventListener('click', () => { Q.questions.splice(idx, 0, q); openId = q.id; renderList(); changed(); msg(''); });
  }
  function focusIn(qid, sel) { const el = document.querySelector(`[data-q="${qid}"] ${sel}`); if (el) el.focus(); }
  function renderKeepFocus(el) { const q = qOf(el); renderList(); focusIn(q.id, `[data-f=${el.dataset.f}]`); }

  // ------------------------------------------------------------------ settings
  function renderSettings() {
    const s = Q.settings;
    $('sThanks').value = s.thank_you || '';
    $('sMax').value = s.max_responses || '';
    if (s.close_at) { const d = new Date(s.close_at * 1000); $('sClose').value = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); }
    document.querySelector('[data-s=one_per_device]').checked = !!s.one_per_device;
    document.querySelector('[data-s=show_progress]').checked = s.show_progress !== false;
    const brand = document.querySelector('[data-s=hide_branding]'), canBrand = PLAN && PLAN.features['forms.hide_branding'];
    brand.checked = !!s.hide_branding && canBrand; brand.disabled = !canBrand;
    $('sBrandRow').classList.toggle('is-locked', !canBrand);
    if (!canBrand) $('sBrandNote').innerHTML = 'Part of Omixa Pro. <a href="/pricing">See what Pro adds</a>';
    $('sAccent').innerHTML = ACCENTS.map(([k, l]) => `<label class="qe-swatch is-${k}"><input type="radio" name="accent" value="${k}" ${s.accent === k ? 'checked' : ''}><span>${l}</span></label>`).join('');
  }
  $('p-settings').addEventListener('input', (e) => {
    const el = e.target, s = Q.settings;
    if (el.name === 'accent') s.accent = el.value;
    const k = el.dataset.s; if (!k && el.name !== 'accent') return;
    if (k === 'thank_you') s.thank_you = el.value;
    if (k === 'max_responses') s.max_responses = parseInt(el.value, 10) > 0 ? parseInt(el.value, 10) : null;
    if (k === 'close_at') s.close_at = el.value ? Math.floor(new Date(el.value).getTime() / 1000) : null;
    if (k === 'one_per_device' || k === 'show_progress' || k === 'hide_branding') s[k] = el.checked;
    changed();
  });

  // ------------------------------------------------------------------ share
  function renderShare() {
    const box = $('qeShare');
    if (Q.status === 'draft') {
      box.innerHTML = `<div class="qe-panel qe-share-draft"><h2>Publish to get a link</h2>
        <p>While it's a draft, only you can see it with Preview. Publishing gives you a link and a QR code to share. You can still edit after publishing.</p>
        <button type="button" class="kz-btn" id="shPublish">Publish now</button></div>`;
      $('shPublish').addEventListener('click', publish);
      return;
    }
    const live = Q.status === 'live';
    const embed = `<iframe src="${url}" width="100%" height="900" style="border:0" title="${esc(Q.title)}"></iframe>`;
    const wa = 'https://wa.me/?text=' + encodeURIComponent(`${Q.title}\n${url}`);
    box.innerHTML = `<div class="qe-share">
      <div class="qe-panel">
        <h2>${live ? 'Your questionnaire is live' : 'This questionnaire is closed'}</h2>
        <p>${live ? 'Anyone with the link can answer. They don\'t need an Omixa account.' : 'People who open the link see that it is closed. Open it again whenever you like.'}</p>
        <div class="qe-linkbox"><input class="qe-input" id="shUrl" value="${esc(url)}" readonly aria-label="Questionnaire link"><button type="button" class="kz-btn kz-btn-sm" id="shCopy">Copy link</button></div>
        <div class="qe-share-row">
          <a class="kz-btn kz-btn-soft kz-btn-sm" href="${esc(url)}" target="_blank" rel="noopener">Open the form</a>
          <a class="kz-btn kz-btn-soft kz-btn-sm" href="${esc(wa)}" target="_blank" rel="noopener">Share on WhatsApp</a>
          ${live ? '<button type="button" class="kz-btn kz-btn-soft kz-btn-sm" id="shClose">Stop accepting responses</button>'
                 : '<button type="button" class="kz-btn kz-btn-sm" id="shOpen">Open it again</button>'}
        </div>
      </div>
      <div class="qe-panel qe-qr">
        <img src="/api/questionnaires/${esc(QID)}/qr.svg" alt="QR code for the questionnaire link" width="180" height="180">
        <div><h3>QR code</h3><p>Print it on posters or flyers, or show it on your phone during fieldwork.</p>
        <a class="kz-btn kz-btn-soft kz-btn-sm" href="/api/questionnaires/${esc(QID)}/qr.svg?download=1">Download QR code</a></div>
      </div>
      <div class="qe-panel">
        <h3>Put it on a website</h3><p>Paste this code where the form should appear.</p>
        <textarea class="qe-input qe-code" id="shEmbed" rows="3" readonly>${esc(embed)}</textarea>
        <button type="button" class="qe-link" id="shCopyEmbed">Copy code</button>
      </div></div>`;
    const copy = async (text, btn, done) => { try { await navigator.clipboard.writeText(text); const o = btn.textContent; btn.textContent = done; setTimeout(() => { btn.textContent = o; }, 1800); } catch (e) { window.prompt('Copy this', text); } };
    $('shCopy').addEventListener('click', (e) => copy(url, e.currentTarget, 'Copied'));
    $('shCopyEmbed').addEventListener('click', (e) => copy(embed, e.currentTarget, 'Copied'));
    const setStatus = async (to) => {
      const r = await api(`/api/questionnaires/${QID}/status`, { method: 'POST', body: { status: to } });
      if (!r.ok) { msg(esc(r.json.error || 'Could not change it.'), 'error'); return; }
      Q.status = r.json.questionnaire.status; renderHeader(); renderShare();
    };
    if ($('shClose')) $('shClose').addEventListener('click', () => { if (window.confirm('Stop accepting responses? People who open the link will see that it is closed.')) setStatus('closed'); });
    if ($('shOpen')) $('shOpen').addEventListener('click', () => setStatus('live'));
  }

  // ------------------------------------------------------------------ responses
  async function renderResponses() {
    const box = $('qeResp');
    box.innerHTML = '<p class="hint">Loading responses…</p>';
    const total = Q.responses || 0;
    const head = `<div class="qe-resp-head">
      <div><h2>${total.toLocaleString()} ${total === 1 ? 'response' : 'responses'}</h2>
        ${Q.last_response_at ? `<p class="hint">Latest ${esc(new Date(Q.last_response_at * 1000).toLocaleString())}</p>` : ''}</div>
      <div class="qe-resp-tools">
        <div class="qe-seg" role="group" aria-label="View">
          <button type="button" data-view="summary" aria-pressed="${respView === 'summary'}">Summary</button>
          <button type="button" data-view="each" aria-pressed="${respView === 'each'}">Each response</button>
        </div>
        <button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-act="refresh">Refresh</button>
      </div></div>
      <div class="qe-panel qe-dl"><div><b>Download</b><span class="hint">Every response, one row each. Excel includes a sheet of your questions and answer codes. The SPSS file opens with question labels, answer labels and measurement levels already set.</span></div>
        <label class="qe-dl-opt">Column headings <select class="qe-input" id="dlHeads"><option value="">Question text</option><option value="vars">Column names (Q1, Q2…)</option></select></label>
        <div class="qe-share-row"><button type="button" class="kz-btn kz-btn-sm" data-dl="xlsx" ${total ? '' : 'disabled'}>Excel</button>
        <button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-dl="sav" ${total ? '' : 'disabled'}>SPSS</button>
        <button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-dl="csv" ${total ? '' : 'disabled'}>CSV</button></div></div>
      <div class="qe-panel qe-todata"><div><b>Clean these responses in Omixa Data</b><span class="hint">Fix typos, mixed spellings and duplicates, then download a tidy copy or an SPSS file.${PLAN && !PLAN.is_pro ? ` Uses 1 of your ${PLAN.limits['data.cleans_per_day']} free cleans today.` : ''}</span></div>
        <span class="qe-todata-btns"><button type="button" class="kz-btn kz-btn-sm" data-act="todata" ${total ? '' : 'disabled'}>Clean with Omixa</button>
        <button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-act="toresearch" ${total ? '' : 'disabled'}>Add to a research project</button></span></div>`;
    if (!total) {
      box.innerHTML = head + `<div class="qe-panel qe-none"><p><b>No responses yet.</b> ${Q.status === 'draft' ? 'Publish the questionnaire and share the link to start collecting answers.' : 'Share the link and answers will show up here as they come in.'}</p></div>`;
      return;
    }
    if (respView === 'summary') {
      const [fq, fv] = respFilter ? respFilter.split('|') : ['', ''];
      const qs = new URLSearchParams({ tz: new Date().getTimezoneOffset() });
      if (fq) { qs.set('filter_q', fq); qs.set('filter_v', fv); }
      const r = await api(`/api/questionnaires/${QID}/summary?${qs}`);
      if (!r.ok) { box.innerHTML = head + `<p class="alert alert-error">${esc(r.json.error || 'Could not load the summary.')}</p>`; return; }
      Q.responses = r.json.total; renderHeader();
      box.innerHTML = head + filterBar(r.json) + overviewHtml(r.json.overview, r.json) +
        (r.json.based_on < r.json.total ? `<p class="hint">Based on the latest ${r.json.based_on.toLocaleString()} responses.</p>` : '') +
        (r.json.matched ? `<div class="qe-summary">${r.json.summary.map(summaryCard).join('')}</div>` : '<div class="qe-panel qe-none"><p>No responses match this filter yet.</p></div>');
    } else {
      const r = await api(`/api/questionnaires/${QID}/responses?limit=25&offset=${respOffset}`);
      if (!r.ok) { box.innerHTML = head + `<p class="alert alert-error">${esc(r.json.error || 'Could not load responses.')}</p>`; return; }
      Q.responses = r.json.total; renderHeader();
      const qs = Q.questions.filter((q) => !NO_ANSWER.includes(q.type));
      const rows = r.json.responses.map((x, i) => `<tr><td class="qe-num-cell">${(r.json.total - respOffset - i).toLocaleString()}</td>
        <td class="qe-nowrap">${esc(new Date(x.submitted_at * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }))}</td>
        ${qs.map((q) => `<td>${esc((x.labels || {})[q.id] || '')}</td>`).join('')}
        <td><button type="button" class="qe-link is-danger" data-delresp="${esc(x.id)}">Delete</button></td></tr>`).join('');
      const end = Math.min(respOffset + 25, r.json.total);
      box.innerHTML = head + `<div class="qe-panel qe-table-wrap"><table class="qe-table"><thead><tr><th>#</th><th>Sent</th>${qs.map((q) => `<th>${esc(q.title || q.var)}</th>`).join('')}<th></th></tr></thead><tbody>${rows}</tbody></table></div>
        <div class="qe-pager"><span class="hint">${respOffset + 1} to ${end} of ${r.json.total.toLocaleString()}</span>
        <div><button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-page="-1" ${respOffset ? '' : 'disabled'}>Newer</button>
        <button type="button" class="kz-btn kz-btn-soft kz-btn-sm" data-page="1" ${end >= r.json.total ? 'disabled' : ''}>Older</button></div></div>`;
    }
    box.insertAdjacentHTML('beforeend', `<div class="qe-danger"><button type="button" class="qe-link is-danger" data-act="wipe">Delete all responses</button></div>`);
  }
  function filterBar(data) {
    const groups = Q.questions.filter((q) => ['single_choice', 'dropdown', 'multi_choice', 'yes_no'].includes(q.type));
    if (!groups.length) return '';
    return `<div class="qe-filter"><label for="rsFilter">Show answers from</label>
      <select class="qe-input" id="rsFilter"><option value="">everyone</option>
      ${groups.map((q) => `<optgroup label="${esc((q.title || q.var).slice(0, 70))}">${choicesOf(q).map(([id, l]) =>
        `<option value="${esc(q.id + '|' + id)}" ${respFilter === q.id + '|' + id ? 'selected' : ''}>people who ${q.type === 'multi_choice' ? 'picked' : 'answered'} ${esc(l)}</option>`).join('')}</optgroup>`).join('')}
      </select>${data.filter ? `<span class="hint">${data.matched.toLocaleString()} of ${data.based_on.toLocaleString()} responses</span>` : ''}</div>`;
  }
  function duration(sec) {
    if (sec == null) return '–';
    const m = Math.floor(sec / 60), s2 = sec % 60;
    return m ? `${m} min ${s2 ? s2 + ' s' : ''}` : `${s2} s`;
  }
  function overviewHtml(o, data) {
    const devs = Object.entries(o.devices || {}).sort((a, b) => b[1] - a[1]);
    const devText = devs.length ? devs.map(([k, n]) => `${k === 'computer' ? 'Computer' : k === 'phone' ? 'Phone' : k === 'tablet' ? 'Tablet' : 'Other'} ${pct(n, o.total)}%`).join(' · ') : '–';
    const max = Math.max(1, ...o.per_day.map((d) => d.count));
    const W = 600, H = 120, bw = W / o.per_day.length;
    const bars = o.per_day.map((d, i) => {
      const h = d.count ? Math.max(3, (d.count / max) * (H - 22)) : 0;
      const label = new Date(d.date + 'T12:00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
      return `<rect x="${(i * bw + bw * 0.18).toFixed(1)}" y="${(H - 18 - h).toFixed(1)}" width="${(bw * 0.64).toFixed(1)}" height="${h.toFixed(1)}" rx="2"><title>${esc(label)}: ${d.count}</title></rect>` +
        (((i % 7 === 0 && i < o.per_day.length - 4) || i === o.per_day.length - 1)
          ? `<text x="${i === 0 ? 0 : i === o.per_day.length - 1 ? W : (i * bw + bw / 2).toFixed(1)}" y="${H - 4}" text-anchor="${i === 0 ? 'start' : i === o.per_day.length - 1 ? 'end' : 'middle'}">${esc(i === o.per_day.length - 1 ? 'Today' : label)}</text>` : '');
    }).join('');
    return `<div class="qe-kpis">
        <div class="qe-kpi"><span>${data.filter ? 'Matching responses' : 'Responses'}</span><b>${o.total.toLocaleString()}</b></div>
        <div class="qe-kpi"><span>In the last 7 days</span><b>${o.last_7_days.toLocaleString()}</b></div>
        <div class="qe-kpi"><span>Typical time to answer</span><b>${duration(o.median_seconds)}</b></div>
        <div class="qe-kpi"><span>Devices</span><b class="is-small">${esc(devText)}</b></div>
      </div>
      <div class="qe-panel qe-trend"><h3>Responses per day</h3><p class="hint">The last 30 days</p>
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Responses per day for the last 30 days" class="qe-chart">${bars}</svg></div>`;
  }
  function pct(n, of) { return of ? Math.round((n / of) * 100) : 0; }
  function bars(counts, of) {
    return `<ul class="qe-bars">${counts.map((c) => `<li><span class="qe-bar-label">${esc(c.label)}</span>
      <span class="qe-bar"><i style="width:${pct(c.count, of)}%"></i></span><span class="qe-bar-n">${c.count.toLocaleString()} · ${pct(c.count, of)}%</span></li>`).join('')}</ul>`;
  }
  function summaryCard(s) {
    let body = '';
    if (s.counts && s.type !== 'number') body = bars(s.counts, s.answered);
    if (s.average != null) body = `<p class="qe-avg">Average <b>${s.average}</b>${s.type === 'number' && s.min != null ? ` · lowest ${s.min} · highest ${s.max}` : ''}</p>` + body;
    if (s.rows) body = `<div class="qe-table-wrap"><table class="qe-table is-compact"><thead><tr><th></th>${s.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead>
      <tbody>${s.rows.map((r) => `<tr><td>${esc(r.label)}</td>${r.counts.map((n) => `<td class="qe-num-cell">${n}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    if (s.ranks) body = `<ol class="qe-ranks">${s.ranks.map((r) => `<li>${esc(r.label)} <span class="hint">average place ${r.average_position ?? '–'}</span></li>`).join('')}</ol>`;
    if (s.recent) body = s.recent.length ? `<ul class="qe-recent">${s.recent.map((t) => `<li>${esc(t)}</li>`).join('')}</ul><p class="hint">The latest answers. Download to see all of them.</p>` : '';
    return `<article class="qe-panel qe-sumcard"><h3>${esc(s.title || 'Untitled question')}</h3><p class="hint">${s.answered.toLocaleString()} answered</p>${body}</article>`;
  }
  $('qeResp').addEventListener('change', (e) => { if (e.target.id === 'rsFilter') { respFilter = e.target.value; renderResponses(); } });
  $('qeResp').addEventListener('click', async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.view) { respView = b.dataset.view; respOffset = 0; return renderResponses(); }
    if (b.dataset.page) { respOffset = Math.max(0, respOffset + 25 * +b.dataset.page); return renderResponses(); }
    if (b.dataset.act === 'refresh') return renderResponses();
    if (b.dataset.act === 'toresearch') {
      // Omixa Forms -> Omixa Research: a copy of the responses as they are now, in a project you choose
      const r = await api('/api/research/');
      const mine = (r.json && r.json.mine) || [];
      const sel = document.createElement('select');
      sel.className = 'qe-input qe-rs-select';
      sel.innerHTML = mine.map((p) => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join('') + '<option value="__new">New project…</option>';
      const go = document.createElement('button');
      go.type = 'button'; go.className = 'kz-btn kz-btn-sm'; go.textContent = 'Add';
      go.addEventListener('click', async () => {
        go.disabled = true;
        let pid = sel.value;
        if (pid === '__new') {
          const c = await api('/api/research/', { method: 'POST', body: { title: Q.title || 'Research project' } });
          if (!c.ok) { msg(esc(c.json.error || 'Could not create the project.'), 'error'); go.disabled = false; return; }
          pid = c.json.project.id;
        }
        const a = await api(`/api/research/${pid}/datasets`, { method: 'POST', body: { questionnaire: QID } });
        if (!a.ok) { msg(esc(a.json.error || 'Could not add the responses.'), 'error'); go.disabled = false; return; }
        location.href = `/research/${pid}?tab=data`;
      });
      b.replaceWith(sel, go);
      return;
    }
    if (b.dataset.act === 'todata') {
      b.disabled = true; b.textContent = 'Preparing…';
      const r = await api(`/api/questionnaires/${QID}/to-data`, { method: 'POST', body: {} });
      if (!r.ok) { b.disabled = false; b.textContent = 'Clean with Omixa'; msg(esc(r.json.error || 'Could not send the responses.'), 'error'); return; }
      location.href = r.json.url; return;
    }
    if (b.dataset.dl) { location.href = `/api/questionnaires/${QID}/export.${b.dataset.dl}${$('dlHeads').value && b.dataset.dl !== 'sav' ? '?headers=vars' : ''}`; return; }
    if (b.dataset.delresp) {
      if (!window.confirm('Delete this response? This can\'t be undone.')) return;
      const r = await api(`/api/questionnaires/${QID}/responses/${b.dataset.delresp}`, { method: 'DELETE' });
      if (!r.ok) { msg(esc(r.json.error || 'Could not delete it.'), 'error'); return; }
      Q.responses = Math.max(0, (Q.responses || 1) - 1); renderHeader(); return renderResponses();
    }
    if (b.dataset.act === 'wipe') {
      const typed = window.prompt(`This deletes all ${Q.responses} responses for good. Download them first if you need them.\n\nType DELETE to confirm.`);
      if (typed == null) return;
      const r = await api(`/api/questionnaires/${QID}/responses/delete-all`, { method: 'POST', body: { confirm: typed } });
      if (!r.ok) { msg(esc(r.json.error || 'Nothing was deleted.'), 'error'); return; }
      Q.responses = 0; Q.last_response_at = null; renderHeader(); msg('All responses deleted.', 'success'); renderResponses();
    }
  });

  load();
})();
