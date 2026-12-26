// The writing box: bold, italic, subheadings, lists and citations, kept as plain text (see research/prose.py for the marks).
window.RProse = (function () {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const CITE = /\[@([0-9a-f]{16})\]/;

  // ---------------------------------------------------------------- marks to page
  function runs(t) {
    const toks = []; let i = 0;
    for (const m of t.matchAll(/\\([\\*#\-[])|(\*\*)|(\*)|\[@[0-9a-f]{16}\]/g)) {
      if (m.index > i) toks.push(['t', t.slice(i, m.index)]);
      toks.push(m[1] ? ['t', m[1]] : m[2] || m[3] ? ['m', m[0]] : ['c', m[0].slice(2, -1)]); i = m.index + m[0].length;
    }
    if (i < t.length) toks.push(['t', t.slice(i)]);
    const left = { '**': 0, '*': 0 }, on = { '**': false, '*': false }, out = [];
    toks.forEach(([k, v]) => { if (k === 'm') left[v] += 1; });
    toks.forEach(([k, v]) => {
      if (k === 'm') { left[v] -= 1; if (on[v] || left[v]) { on[v] = !on[v]; return; } k = 't'; }
      out.push([k, v, on['**'], on['*']]);
    });
    return out;
  }
  function chip(key, cites) {
    const c = (cites || {})[key], n = el('span', 'rw-cite', c || '(source removed)');
    n.contentEditable = 'false'; n.dataset.key = key; return n;
  }
  function inline(t, cites) {
    return runs(t).map(([k, v, b, i]) => {
      let n = k === 'c' ? chip(v, cites) : document.createTextNode(v);
      if (i) { const e = el('em'); e.append(n); n = e; } if (b) { const e = el('strong'); e.append(n); n = e; }
      return n;
    });
  }
  function blocks(md, cites) {
    const out = []; let list = null;
    String(md || '').split(/\n[ \t]*\n/).forEach((para) => {
      let p = null;
      para.split('\n').forEach((raw) => {
        const s = raw.trim(); if (!s) return;
        const m = s.match(/^(### |- |\d+\. )(.*\S.*)$/), kind = !m ? 'p' : m[1] === '### ' ? 'h4' : m[1] === '- ' ? 'ul' : 'ol';
        if (kind === 'ul' || kind === 'ol') { if (!list || list.tagName !== kind.toUpperCase()) { list = el(kind); out.push(list); } const li = el('li'); li.append(...inline(m[2], cites)); list.append(li); p = null; return; }
        list = null;
        if (kind === 'h4') { const n = el('h4'); n.append(...inline(m[2], cites)); out.push(n); p = null; return; }
        if (p) p.append(el('br')); else { p = el('p'); out.push(p); }
        p.append(...inline(s, cites));
      });
      list = null;
    });
    return out;
  }

  // ---------------------------------------------------------------- page to marks
  function collect(node, b, i, out) {
    node.childNodes.forEach((n) => {
      if (n.nodeType === 3) { out.push([n.nodeValue.replace(/[\u00a0\n\t]/g, ' ').replace(/\u200b/g, '').replace(/([\\*])/g, '\\$1'), b, i]); return; }
      if (n.nodeType !== 1) return;
      if (n.dataset && n.dataset.key) { out.push([`[@${n.dataset.key}]`, b, i]); return; }
      if (n.tagName === 'BR') { out.push(['\n', false, false]); return; }
      const w = n.style ? n.style.fontWeight : '', heavy = n.tagName === 'B' || n.tagName === 'STRONG' || w === 'bold' || +w >= 600, plain = w === 'normal' || (w && +w < 600);
      collect(n, plain ? false : b || heavy, i || n.tagName === 'I' || n.tagName === 'EM' || (n.style && n.style.fontStyle === 'italic'), out);
    });
    return out;
  }
  function line(segs) {
    let out = '', B = false, I = false;
    const turn = (b, i) => { if (b !== B) out += '**'; if (i !== I) out += '*'; B = b; I = i; };
    segs.forEach(([t, b, i]) => { if (!t) return; if (!t.trim()) { out += t; return; } const lead = t.match(/^ */)[0]; out += lead; turn(b, i); out += t.slice(lead.length); });
    // closing marks go before any trailing space, so the marks hug the words
    const tail = out.match(/ *$/)[0]; out = out.slice(0, out.length - tail.length); turn(false, false);
    return out.replace(/ {2,}/g, ' ').replace(/(\[@[0-9a-f]{16}\]) +(?=[.,;:)])/g, '$1').trim();
  }
  function text(node) {
    const rows = [[]];
    collect(node, false, false, []).forEach((s) => { if (s[0] === '\n') rows.push([]); else rows[rows.length - 1].push(s); });
    return rows.map(line).filter(Boolean);
  }
  function md(root) {
    const out = []; let loose = [];
    const flush = () => { if (loose.length) { const w = el('p'); loose.forEach((n) => w.append(n.cloneNode(true))); const t = text(w); if (t.length) out.push(t.map(safe).join('\n')); loose = []; } };
    const safe = (t) => t.replace(/^(#{3} |- )/, '\\$1');
    const walk = (parent) => parent.childNodes.forEach((n) => {
      const tag = n.nodeType === 1 ? n.tagName : '';
      if (tag === 'UL' || tag === 'OL') { flush(); const items = [...n.querySelectorAll('li')].map((li) => text(li).join(' ')).filter(Boolean); if (items.length) out.push(items.map((t, k) => (tag === 'UL' ? `- ${t}` : `${k + 1}. ${t}`)).join('\n')); return; }
      if (/^H[1-6]$/.test(tag)) { flush(); const t = text(n).join(' '); if (t) out.push(`### ${t.replace(/^\*\*(.*)\*\*$/, '$1')}`); return; }
      if (tag === 'P' || tag === 'DIV' || tag === 'BLOCKQUOTE') { flush(); if (n.querySelector('ul,ol,p,div,h1,h2,h3,h4')) { walk(n); flush(); } else { const t = text(n); if (t.length) out.push(t.map(safe).join('\n')); } return; }
      loose.push(n);
    });
    walk(root); flush();
    return out.join('\n\n');
  }
  const count = (t) => (t.replace(/\[@[0-9a-f]{16}\]/g, '').replace(/^(#{3} |- |\d+\. )/gm, '').match(/\S+/g) || []).length;

  // ---------------------------------------------------------------- the box
  function editor({ value, cites, label, hint, onInput, onCite, onSave }) {
    const box = el('div', 'rw-box'), bar = el('div', 'rw-bar'), page = el('div', 'rw-page');
    page.contentEditable = 'true'; page.setAttribute('role', 'textbox'); page.setAttribute('aria-multiline', 'true'); page.setAttribute('aria-label', label); page.dataset.hint = hint || ''; page.spellcheck = true;
    bar.setAttribute('role', 'toolbar'); bar.setAttribute('aria-label', 'Formatting');
    let last = null;                                   // where the cursor was, for when a dialog or a panel takes the focus
    const inside = () => { const s = getSelection(); return s.rangeCount && page.contains(s.getRangeAt(0).commonAncestorContainer) ? s.getRangeAt(0) : null; };
    const keep = () => { const r = inside(); if (r) last = r.cloneRange(); };
    const back = () => { page.focus({ preventScroll: true }); const s = getSelection(); if (last && page.contains(last.commonAncestorContainer)) { s.removeAllRanges(); s.addRange(last); } else { s.selectAllChildren(page); s.collapseToEnd(); } };
    const empty = () => page.classList.toggle('is-empty', !page.textContent.trim() && !page.querySelector('li,.rw-cite'));
    const said = () => { empty(); keep(); onInput(); };
    const run = (cmd, arg) => { back(); document.execCommand(cmd, false, arg); said(); state(); };
    const block = () => { let n = getSelection().anchorNode; while (n && n !== page) { if (n.nodeType === 1 && /^(H4|LI|P|DIV)$/.test(n.tagName)) return n; n = n.parentNode; } return null; };
    const btn = (name, title, go, cls) => { const b = el('button', cls, name); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.addEventListener('mousedown', (e) => e.preventDefault()); b.addEventListener('click', go); bar.append(b); return b; };
    const bold = btn('B', 'Bold', () => run('bold'), 'is-b'), ital = btn('I', 'Italic', () => run('italic'), 'is-i');
    const head = btn('Heading', 'Subheading', () => { back(); const b = block(); run('formatBlock', b && b.tagName === 'H4' ? 'p' : 'h4'); });
    const ul = btn('Bullets', 'Bulleted list', () => run('insertUnorderedList')), ol = btn('Numbers', 'Numbered list', () => run('insertOrderedList'));
    if (onCite) btn('Cite', 'Insert a citation', () => { keep(); onCite(); }, 'is-cite');
    function state() {
      if (!inside()) return;
      const q = (c) => { try { return document.queryCommandState(c); } catch (e) { return false; } }, b = block();
      [[bold, q('bold') && !(b && b.tagName === 'H4')], [ital, q('italic')], [ul, q('insertUnorderedList')], [ol, q('insertOrderedList')], [head, b && b.tagName === 'H4']].forEach(([n, on]) => n.setAttribute('aria-pressed', on ? 'true' : 'false'));
    }
    const html = (nodes) => { const d = el('div'); d.append(...nodes); return d.innerHTML; };
    page.addEventListener('input', said);
    page.addEventListener('keyup', () => { keep(); state(); }); page.addEventListener('mouseup', () => { keep(); state(); }); page.addEventListener('blur', keep);
    page.addEventListener('focus', () => { try { document.execCommand('defaultParagraphSeparator', false, 'p'); document.execCommand('styleWithCSS', false, false); } catch (e) { /* older browser */ } });
    page.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); onSave(); }
      if (e.key === 'Enter' && !e.shiftKey) { const b = block(); if (b && b.tagName === 'H4') setTimeout(() => { const n = block(); if (n && n.tagName === 'H4' && !n.textContent.trim()) document.execCommand('formatBlock', false, 'p'); }, 0); }
    });
    // pasted text comes in as words only: other programs' fonts and hidden code don't belong in a dissertation
    const take = (e, data) => { e.preventDefault(); const t = (data && data.getData('text/plain')) || ''; if (!t.trim()) return; const paras = t.replace(/\r\n?/g, '\n').split(/\n+/).map((x) => x.trim()).filter(Boolean);
      if (paras.length === 1) document.execCommand('insertText', false, t.replace(/\s*\n\s*/g, ' ')); else document.execCommand('insertHTML', false, html(paras.map((x) => el('p', null, x)))); said(); };
    page.addEventListener('paste', (e) => take(e, e.clipboardData)); page.addEventListener('drop', (e) => take(e, e.dataTransfer));
    const set = (t) => { page.replaceChildren(...blocks(t, cites)); empty(); };
    set(value); box.append(bar, page);
    return {
      box, set, get: () => md(page), focus: () => page.focus({ preventScroll: true }),
      cite: (key) => { back(); document.execCommand('insertHTML', false, `${html([chip(key, cites)])}&nbsp;`); said(); },
      add: (t) => { page.append(...blocks(t, cites)); const s = getSelection(); s.selectAllChildren(page); s.collapseToEnd(); said(); page.lastChild.scrollIntoView({ block: 'nearest' }); },
    };
  }
  return { blocks, md, count, editor, CITE };
})();
