// Public questionnaire: render the questions, keep a draft on this device, check answers, send.
(function () {
  'use strict';
  const main = document.getElementById('fm');
  const ID = main.dataset.id;
  const PREVIEW = main.dataset.state === 'preview';
  const body = document.getElementById('fmBody');
  const DRAFT_KEY = 'omx-form-' + ID;
  let F = null, ans = {}, touchedRank = {}, pages = [], page = 0, visible = new Set();
  const started = Date.now();

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const store = {
    get() { try { return JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null'); } catch (e) { return null; } },
    set(v) { try { localStorage.setItem(DRAFT_KEY, JSON.stringify(v)); } catch (e) { /* private mode */ } },
    clear() { try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ } },
  };
  const STAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.2l2.7 5.6 6.1.8-4.5 4.2 1.1 6-5.4-2.9-5.4 2.9 1.1-6-4.5-4.2 6.1-.8z"/></svg>';

  async function load() {
    let r;
    try { r = await fetch(`/api/f/${encodeURIComponent(ID)}${PREVIEW ? '?preview=1' : ''}`, { credentials: 'same-origin' }); }
    catch (e) { return note('No connection', 'Check your internet connection and reload the page.'); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) return note(r.status === 404 ? 'Questionnaire not found' : 'Not available', j.error || 'Please try again later.');
    F = j.form;
    document.documentElement.dataset.accent = F.settings.accent || 'violet';
    const draft = store.get();
    if (draft && draft.answers && !PREVIEW) { ans = draft.answers; touchedRank = draft.ranked || {}; }
    render();
  }
  function note(title, text) { body.innerHTML = `<section class="fm-card fm-note"><h1>${esc(title)}</h1><p>${esc(text)}</p></section>`; }

  function field(q, n) {
    const id = 'q-' + q.id, req = q.required ? '<span class="fm-req" aria-hidden="true"> *</span>' : '';
    const help = q.help ? `<p class="fm-help" id="${id}-help">${esc(q.help)}</p>` : '';
    const desc = `aria-describedby="${q.help ? id + '-help ' : ''}${id}-err"`;
    const v = ans[q.id];
    const head = (tag) => `<${tag} class="fm-q-title" ${tag === 'label' ? `for="${id}"` : ''}><span class="fm-n">${n}.</span> ${esc(q.title)}${req}</${tag}>`;
    let input = '';
    switch (q.type) {
      case 'page_break':
        return '';
      case 'statement':
        return `<section class="fm-card fm-statement" data-s="${esc(q.id)}">${q.title ? `<h2>${esc(q.title)}</h2>` : ''}${q.help ? `<p>${esc(q.help)}</p>` : ''}</section>`;
      case 'short_text': case 'email': case 'phone': {
        const type = { short_text: 'text', email: 'email', phone: 'tel' }[q.type];
        const extra = { short_text: 'maxlength="500"', email: 'maxlength="254" autocomplete="email" inputmode="email"', phone: 'maxlength="30" autocomplete="tel" inputmode="tel"' }[q.type];
        input = `<input class="fm-input" id="${id}" type="${type}" ${extra} ${desc} placeholder="${esc(q.placeholder || '')}" value="${esc(v || '')}" data-text>`;
        return wrap(q, head('label') + help + input);
      }
      case 'long_text':
        input = `<textarea class="fm-input" id="${id}" rows="4" maxlength="5000" ${desc} placeholder="${esc(q.placeholder || '')}" data-text>${esc(v || '')}</textarea>`;
        return wrap(q, head('label') + help + input);
      case 'number':
        input = `<input class="fm-input fm-short" id="${id}" type="text" inputmode="${q.integer ? 'numeric' : 'decimal'}" ${desc} value="${esc(v ?? '')}" data-text autocomplete="off">`;
        return wrap(q, head('label') + help + input);
      case 'date': case 'time':
        input = `<input class="fm-input fm-short" id="${id}" type="${q.type}" ${desc} value="${esc(v || '')}" data-text>`;
        return wrap(q, head('label') + help + input);
      case 'dropdown':
        input = `<select class="fm-input" id="${id}" ${desc} data-text><option value="">Choose…</option>${q.options.map((o) => `<option value="${esc(o.id)}" ${v === o.id ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}</select>`;
        return wrap(q, head('label') + help + input);
      case 'single_choice': case 'multi_choice': {
        const multi = q.type === 'multi_choice';
        const sel = multi ? ((v && v.selected) || []) : v;
        const otherVal = v && typeof v === 'object' ? v.other || '' : '';
        const otherOn = multi ? !!otherVal || (v && v.otherOn) : (v && typeof v === 'object');
        input = `<div class="fm-choices">${q.options.map((o) => `<label class="fm-choice"><input type="${multi ? 'checkbox' : 'radio'}" name="${id}" value="${esc(o.id)}" ${(multi ? sel.includes(o.id) : sel === o.id) ? 'checked' : ''}><span>${esc(o.label)}</span></label>`).join('')}
          ${q.other ? `<label class="fm-choice fm-other"><input type="${multi ? 'checkbox' : 'radio'}" name="${id}" value="__other" ${otherOn ? 'checked' : ''}><span>Other</span></label>
          <input class="fm-input fm-other-text" data-other="${esc(q.id)}" aria-label="Your other answer" placeholder="Type your answer" maxlength="200" value="${esc(otherVal)}" ${otherOn ? '' : 'hidden'}>` : ''}</div>`;
        if (multi && (q.min_select || q.max_select)) input = `<p class="fm-help">${q.min_select && q.max_select ? `Choose ${q.min_select} to ${q.max_select}.` : q.min_select ? `Choose at least ${q.min_select}.` : `Choose up to ${q.max_select}.`}</p>` + input;
        return wrap(q, `<fieldset ${desc}><legend class="fm-q-title"><span class="fm-n">${n}.</span> ${esc(q.title)}${req}</legend>${help}${input}</fieldset>`);
      }
      case 'yes_no':
        input = `<div class="fm-choices fm-two">${[['yes', 'Yes'], ['no', 'No']].map(([k, l]) => `<label class="fm-choice"><input type="radio" name="${id}" value="${k}" ${v === k ? 'checked' : ''}><span>${l}</span></label>`).join('')}</div>`;
        return wrap(q, `<fieldset ${desc}><legend class="fm-q-title"><span class="fm-n">${n}.</span> ${esc(q.title)}${req}</legend>${help}${input}</fieldset>`);
      case 'linear_scale': {
        const pts = []; for (let i = q.min; i <= q.max; i++) pts.push(i);
        input = `<div class="fm-scale" style="--n:${pts.length}">${pts.map((i) => `<label><input type="radio" name="${id}" value="${i}" ${v === i ? 'checked' : ''}><span>${i}</span></label>`).join('')}</div>
          ${q.min_label || q.max_label ? `<div class="fm-scale-ends"><span>${esc(q.min_label ? `${q.min}: ${q.min_label}` : '')}</span><span>${esc(q.max_label ? `${q.max}: ${q.max_label}` : '')}</span></div>` : ''}`;
        return wrap(q, `<fieldset ${desc}><legend class="fm-q-title"><span class="fm-n">${n}.</span> ${esc(q.title)}${req}</legend>${help}${input}</fieldset>`);
      }
      case 'rating': {
        const pts = []; for (let i = 1; i <= q.max; i++) pts.push(i);
        input = `<div class="fm-stars" data-val="${v || 0}">${pts.map((i) => `<label class="${v && i <= v ? 'on' : ''}"><input type="radio" name="${id}" value="${i}" ${v === i ? 'checked' : ''} aria-label="${i} of ${q.max}">${STAR}</label>`).join('')}</div>`;
        return wrap(q, `<fieldset ${desc}><legend class="fm-q-title"><span class="fm-n">${n}.</span> ${esc(q.title)}${req}</legend>${help}${input}</fieldset>`);
      }
      case 'likert': {
        const cur = v || {};
        input = q.rows.map((r) => `<fieldset class="fm-likert-row"><legend>${esc(r.label)}</legend><div class="fm-chips">${q.options.map((o) => `<label class="fm-chip"><input type="radio" name="${id}-${esc(r.id)}" value="${esc(o.id)}" data-row="${esc(r.id)}" ${cur[r.id] === o.id ? 'checked' : ''}><span>${esc(o.label)}</span></label>`).join('')}</div></fieldset>`).join('');
        return wrap(q, `<div ${desc} role="group" aria-labelledby="${id}-t"><p class="fm-q-title" id="${id}-t"><span class="fm-n">${n}.</span> ${esc(q.title)}${req}</p>${help}${input}</div>`);
      }
      case 'ranking': {
        const order = Array.isArray(v) ? v : q.options.map((o) => o.id);
        const byId = Object.fromEntries(q.options.map((o) => [o.id, o.label]));
        input = `<p class="fm-help">Use the buttons to put these in order, most important first.</p><ol class="fm-rank">${order.map((oid, i) => `<li data-oid="${esc(oid)}"><span class="fm-rank-n">${i + 1}</span><span class="fm-rank-l">${esc(byId[oid])}</span>
          <button type="button" data-move="-1" ${i === 0 ? 'disabled' : ''} aria-label="Move ${esc(byId[oid])} up">Up</button><button type="button" data-move="1" ${i === order.length - 1 ? 'disabled' : ''} aria-label="Move ${esc(byId[oid])} down">Down</button></li>`).join('')}</ol>`;
        return wrap(q, `<div ${desc} role="group" aria-labelledby="${id}-t"><p class="fm-q-title" id="${id}-t"><span class="fm-n">${n}.</span> ${esc(q.title)}${req}</p>${help}${input}</div>`);
      }
    }
    return '';
  }
  function wrap(q, inner) {
    return `<section class="fm-card fm-q" data-q="${esc(q.id)}">${inner}<p class="fm-err" id="q-${esc(q.id)}-err" role="alert"></p></section>`;
  }

  function splitPages() {
    pages = [{ head: null, items: [] }];
    F.questions.forEach((q) => { if (q.type === 'page_break') pages.push({ head: q, items: [] }); else pages[pages.length - 1].items.push(q); });
  }

  function render() {
    splitPages();
    let n = 0;
    const anyReq = F.questions.some((q) => q.required);
    const pagesHtml = pages.map((pg, i) => `<div class="fm-page" data-page="${i}" ${i === 0 ? '' : 'hidden'}>
        ${i === 0 ? `<section class="fm-card fm-intro"><h1>${esc(F.title)}</h1>${F.description ? `<p>${esc(F.description)}</p>` : ''}
          ${anyReq ? '<p class="fm-help">Questions marked <span class="fm-req">*</span> need an answer.</p>' : ''}</section>`
        : (pg.head.title || pg.head.help ? `<section class="fm-card fm-pagehead" tabindex="-1">${pg.head.title ? `<h2>${esc(pg.head.title)}</h2>` : ''}${pg.head.help ? `<p>${esc(pg.head.help)}</p>` : ''}</section>` : '<span class="fm-pagehead" tabindex="-1"></span>')}
        ${pg.items.map((q) => field(q, q.type === 'statement' ? 0 : ++n)).join('')}
      </div>`).join('');
    body.innerHTML = `<form id="fmForm" novalidate>${pagesHtml}
        <div class="fm-hp" aria-hidden="true"><label>Leave this empty<input name="website" tabindex="-1" autocomplete="off"></label></div>
        <div class="fm-send">
          <button type="button" class="fm-btn fm-btn-soft" id="fmBack" hidden>Back</button>
          <span class="fm-pageno" id="fmPageNo" aria-live="polite"></span>
          <button type="button" class="fm-btn" id="fmNext" hidden>Next</button>
          <button type="submit" class="fm-btn" id="fmSend">Send</button>
        </div>
        <p class="fm-err fm-send-err" id="fmSendErr" role="alert"></p>
        <p class="fm-restart"><button type="button" class="fm-clear" id="fmClear">Clear answers and start again</button></p>
      </form>`;
    if (F.settings.show_progress) document.getElementById('fmProgress').hidden = false;
    page = 0;
    applyLogic();
    showPage(0, false);
    const form = document.getElementById('fmForm');
    form.addEventListener('input', onInput);
    form.addEventListener('change', onInput);
    form.addEventListener('click', onClick);
    form.addEventListener('submit', send);
    document.getElementById('fmNext').addEventListener('click', () => go(1));
    document.getElementById('fmBack').addEventListener('click', () => go(-1));
    document.getElementById('fmClear').addEventListener('click', () => {
      if (!window.confirm('Clear all your answers and start again?')) return;
      ans = {}; touchedRank = {}; store.clear(); render(); window.scrollTo(0, 0);
    });
  }

  // ---------------------------------------------------------------- show-if logic (same rules as the server)
  function value(q) {
    let v = ans[q.id];
    if (q.type === 'ranking') return touchedRank[q.id] ? v : undefined;
    if (v == null || v === '') return undefined;
    if (q.type === 'multi_choice') { const sel = v.selected || [], o = v.otherOn ? (v.other || '').trim() : ''; return sel.length || o ? { selected: sel, other: o } : undefined; }
    if (q.type === 'single_choice' && typeof v === 'object') return (v.other || '').trim() ? v : undefined;
    if (q.type === 'likert') return Object.keys(v).length ? v : undefined;
    if (q.type === 'number') { const x = Number(String(v).replace(/,/g, '')); return String(v).trim() === '' || Number.isNaN(x) ? undefined : x; }
    if (typeof v === 'string') return v.trim() === '' ? undefined : v;
    return v;
  }
  function ruleTrue(r, known) {
    const v = known[r.q];
    if (r.op === 'answered') return v !== undefined;
    if (r.op === 'not_answered') return v === undefined;
    if (v === undefined) return false;
    if (r.op === 'is' || r.op === 'is_not') { const same = (typeof v === 'object' && r.value === '__other') || v === r.value; return r.op === 'is' ? same : !same; }
    if (r.op === 'includes' || r.op === 'excludes') {
      const picked = new Set((v && v.selected) || []); if (v && v.other) picked.add('__other');
      return r.op === 'includes' ? picked.has(r.value) : !picked.has(r.value);
    }
    if (typeof v !== 'number') return false;
    return { eq: v === r.value, ne: v !== r.value, gt: v > r.value, gte: v >= r.value, lt: v < r.value, lte: v <= r.value }[r.op];
  }
  function shownBy(q, known) {
    if (!q.show_if) return true;
    const res = q.show_if.rules.map((r) => ruleTrue(r, known));
    return q.show_if.match === 'any' ? res.some(Boolean) : res.every(Boolean);
  }
  function applyLogic() {
    const known = {}; let pageOn = true;
    visible = new Set();
    F.questions.forEach((q) => {
      if (q.type === 'page_break') { pageOn = shownBy(q, known); if (pageOn) visible.add(q.id); return; }
      if (pageOn && shownBy(q, known)) { visible.add(q.id); const v = value(q); if (v !== undefined) known[q.id] = v; }
    });
    document.querySelectorAll('#fmForm [data-q]').forEach((el) => { el.hidden = !visible.has(el.dataset.q); });
    document.querySelectorAll('#fmForm .fm-statement[data-s]').forEach((el) => { el.hidden = !visible.has(el.dataset.s); });
  }
  const pageVisible = (i) => i === 0 || (visible.has(pages[i].head.id) && pages[i].items.some((q) => visible.has(q.id)));
  const visiblePages = () => pages.map((_, i) => i).filter(pageVisible);
  function showPage(i, scroll) {
    page = i;
    document.querySelectorAll('.fm-page').forEach((el) => { el.hidden = +el.dataset.page !== i; });
    navState();
    if (scroll !== false) {
      window.scrollTo({ top: 0, behavior: 'smooth' });
      const head = document.querySelector(`.fm-page[data-page="${i}"] .fm-pagehead, .fm-page[data-page="${i}"] .fm-intro`);
      if (head) { head.setAttribute('tabindex', '-1'); head.focus({ preventScroll: true }); }
    }
  }
  function navState() {
    const vp = visiblePages(), pos = vp.indexOf(page), last = pos === vp.length - 1;
    document.getElementById('fmBack').hidden = pos <= 0;
    document.getElementById('fmNext').hidden = last;
    document.getElementById('fmSend').hidden = !last;
    document.getElementById('fmPageNo').textContent = vp.length > 1 ? `Page ${pos + 1} of ${vp.length}` : '';
    progress();
  }
  function go(step) {
    const vp = visiblePages(), pos = vp.indexOf(page);
    if (step > 0) {
      const errs = localCheck(pages[page].items);
      if (Object.keys(errs).length) { showErrors(errs); return; }
    }
    document.getElementById('fmSendErr').textContent = '';
    const next = vp[Math.max(0, Math.min(vp.length - 1, pos + step))];
    if (next !== undefined) showPage(next);
  }

  const qById = (id) => F.questions.find((q) => q.id === id);
  function onInput(e) {
    const el = e.target, card = el.closest('[data-q]'); if (!card || el.name === 'website') return;
    const q = qById(card.dataset.q);
    if (el.dataset.text !== undefined) ans[q.id] = el.value;
    else if (el.dataset.other) {
      if (q.type === 'single_choice') ans[q.id] = { other: el.value };
      else ans[q.id] = Object.assign({ selected: [] }, ans[q.id], { other: el.value, otherOn: true });
    } else if (el.dataset.row) ans[q.id] = Object.assign({}, ans[q.id], { [el.dataset.row]: el.value });
    else if (el.type === 'radio' && q.type === 'single_choice') {
      const t = card.querySelector('.fm-other-text');
      if (el.value === '__other') { ans[q.id] = { other: t ? t.value : '' }; if (t) { t.hidden = false; if (e.type === 'change') t.focus(); } }
      else { ans[q.id] = el.value; if (t) t.hidden = true; }
    } else if (el.type === 'checkbox' && q.type === 'multi_choice') {
      const boxes = [...card.querySelectorAll('input[type=checkbox]')];
      const t = card.querySelector('.fm-other-text');
      const otherOn = boxes.some((b) => b.value === '__other' && b.checked);
      if (t) { t.hidden = !otherOn; if (otherOn && el.value === '__other' && e.type === 'change') t.focus(); }
      ans[q.id] = { selected: boxes.filter((b) => b.checked && b.value !== '__other').map((b) => b.value), other: otherOn && t ? t.value : '', otherOn };
    } else if (el.type === 'radio') {
      ans[q.id] = ['linear_scale', 'rating'].includes(q.type) ? parseInt(el.value, 10) : el.value;
      if (q.type === 'rating') card.querySelectorAll('.fm-stars label').forEach((l, i) => l.classList.toggle('on', i < ans[q.id]));
    }
    clearErr(q.id);
    applyLogic(); navState();
    save();
  }
  function onClick(e) {
    const b = e.target.closest('[data-move]'); if (!b) return;
    const card = b.closest('[data-q]'), q = qById(card.dataset.q);
    const order = [...card.querySelectorAll('.fm-rank li')].map((li) => li.dataset.oid);
    const i = order.indexOf(b.closest('li').dataset.oid), j = i + parseInt(b.dataset.move, 10);
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    ans[q.id] = order; touchedRank[q.id] = true;
    const n = F.questions.filter((x) => !['statement', 'page_break'].includes(x.type)).indexOf(q) + 1;
    const fresh = document.createElement('div'); fresh.innerHTML = field(q, n);
    card.replaceWith(fresh.firstElementChild);
    const again = document.querySelector(`[data-q="${q.id}"] .fm-rank li[data-oid="${order[j]}"] [data-move="${b.dataset.move}"]`);
    (again && !again.disabled ? again : document.querySelector(`[data-q="${q.id}"] .fm-rank li[data-oid="${order[j]}"] button:not([disabled])`)).focus();
    applyLogic(); navState();
    save();
  }
  function save() { if (!PREVIEW) store.set({ answers: ans, ranked: touchedRank }); }

  function answered(q) {
    const v = ans[q.id];
    if (q.type === 'ranking') return !!touchedRank[q.id];
    if (v == null || v === '') return false;
    if (q.type === 'multi_choice') return (v.selected || []).length > 0 || !!(v.other || '').trim();
    if (q.type === 'likert') return q.rows.every((r) => v[r.id]);
    if (typeof v === 'object' && 'other' in v && q.type === 'single_choice') return !!v.other.trim();
    return String(v).trim() !== '';
  }
  function progress() {
    const vp = visiblePages();
    let share;
    if (vp.length > 1) share = (vp.indexOf(page) + 1) / vp.length;
    else { const qs = F.questions.filter((q) => !['statement', 'page_break'].includes(q.type) && visible.has(q.id)); share = qs.length ? qs.filter(answered).length / qs.length : 0; }
    document.getElementById('fmBar').style.width = (share * 100) + '%';
  }

  function payload() {
    const out = {};
    F.questions.forEach((q) => {
      if (!visible.has(q.id) || ['statement', 'page_break'].includes(q.type)) return;
      let v = ans[q.id];
      if (q.type === 'ranking') { if (touchedRank[q.id] || q.required) v = Array.isArray(v) ? v : q.options.map((o) => o.id); else return; }
      if (v == null || v === '') return;
      if (q.type === 'multi_choice') { v = { selected: v.selected || [], other: (v.otherOn && v.other) ? v.other : '' }; if (!v.selected.length && !v.other) return; }
      if (typeof v === 'string') v = v.trim();
      out[q.id] = v;
    });
    return out;
  }
  function clearErr(id) { const el = document.getElementById(`q-${id}-err`); if (el) { el.textContent = ''; el.closest('.fm-q').classList.remove('has-err'); } }
  function showErrors(errors) {
    const firstId = F.questions.map((q) => q.id).find((id) => errors[id]);
    const onPage = pages.findIndex((pg) => pg.items.some((q) => q.id === firstId));
    if (onPage >= 0 && onPage !== page) showPage(onPage, false);
    let first = null;
    Object.entries(errors).forEach(([id, text]) => {
      const el = document.getElementById(`q-${id}-err`); if (!el) return;
      el.textContent = text; el.closest('.fm-q').classList.add('has-err'); first = first || el.closest('.fm-q');
    });
    if (first) { first.scrollIntoView({ behavior: 'smooth', block: 'center' }); const f = first.querySelector('input,select,textarea,button'); if (f) f.focus({ preventScroll: true }); }
  }
  function localCheck(list) {
    const errors = {};
    (list || F.questions).forEach((q) => { if (visible.has(q.id) && q.required && !answered(q) && q.type !== 'ranking') errors[q.id] = 'This question needs an answer.'; });
    return errors;
  }

  async function send(e) {
    e.preventDefault();
    const btn = document.getElementById('fmSend'), err = document.getElementById('fmSendErr');
    err.textContent = '';
    const local = localCheck(pages[page].items);
    const all = localCheck();
    Object.assign(local, Object.keys(local).length ? {} : all);
    if (Object.keys(local).length) { showErrors(local); err.textContent = 'Some questions still need an answer.'; return; }
    if (PREVIEW) { err.textContent = 'Everything looks fine. This is a preview, so nothing was sent.'; return; }
    btn.disabled = true; btn.textContent = 'Sending…';
    let r, j = {};
    try {
      r = await fetch(`/api/f/${encodeURIComponent(ID)}/responses`, {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ answers: payload(), started_at: started, website: document.querySelector('[name=website]').value }),
      });
      j = await r.json().catch(() => ({}));
    } catch (ex) {
      btn.disabled = false; btn.textContent = 'Send';
      err.textContent = 'No connection. Your answers are kept on this device; try again when you are back online.';
      return;
    }
    btn.disabled = false; btn.textContent = 'Send';
    if (r.ok) {
      store.clear();
      document.getElementById('fmProgress').hidden = true;
      body.innerHTML = `<section class="fm-card fm-done"><h1>Sent</h1><p>${esc(j.thank_you)}</p>
        ${F.settings.one_per_device ? '' : '<button type="button" class="fm-clear" id="fmAgain">Send another response</button>'}</section>`;
      window.scrollTo({ top: 0, behavior: 'smooth' });
      const again = document.getElementById('fmAgain');
      if (again) again.addEventListener('click', () => { ans = {}; touchedRank = {}; render(); });
      return;
    }
    if (j.errors) { showErrors(j.errors); err.textContent = j.error || 'Some answers need another look.'; return; }
    if (j.closed) { store.clear(); note(F.title, j.error); return; }
    err.textContent = j.error || 'Something went wrong. Please try again.';
  }

  load();
})();
