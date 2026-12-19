// Small shared helpers for the Research pages (element builder, dialog, API calls, dates).
window.RUI = (function () {
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return el;
  }
  function ask(title, body, ok, onOk) {
    const dlg = document.getElementById('inDialog');
    document.getElementById('inDialogTitle').textContent = title;
    document.getElementById('inDialogBody').replaceChildren(...body.filter(Boolean));
    const err = document.getElementById('inDialogErr'); err.hidden = true;
    const okBtn = document.getElementById('inDialogOk'); okBtn.textContent = ok; okBtn.disabled = false;
    document.getElementById('inDialogForm').onsubmit = async (e) => {
      e.preventDefault(); okBtn.disabled = true;
      try { await onOk(); dlg.close(); } catch (ex) { err.textContent = ex.message; err.hidden = false; okBtn.disabled = false; }
    };
    document.getElementById('inDialogCancel').onclick = () => dlg.close();
    dlg.showModal();
  }
  async function post(path, body) {
    const r = await Omixa.api(path, { method: 'POST', body: body || {} });
    if (!r.ok) { const e = new Error(r.json.error || 'That didn’t work. Try again.'); e.json = r.json; throw e; }
    return r.json;
  }
  const day = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '–';
  const naira = (n) => '₦' + Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 });
  function toast(t) { const el = h('div', { class: 'in-toast', role: 'status', text: t }); document.body.append(el); setTimeout(() => el.remove(), 2400); }
  const field = (label, input) => h('label', { class: 'in-field' }, label, input);
  return { h, ask, post, day, naira, toast, field };
})();
