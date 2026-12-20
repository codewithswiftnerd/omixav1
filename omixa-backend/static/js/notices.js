// In-app notices for signed-in people (plan changes now; institution, research and course updates later).
(function () {
  const box = document.getElementById('omxNotices');
  if (!box) return;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const day = (ts) => new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
  function line(n) {
    if (n.kind === 'plan_change') {
      if (n.grace_until === null) return 'You already use this, so nothing changes for you.';
      if (n.grace_until && n.effective_at && n.grace_until > n.effective_at) return `You already use this, so you keep it as it is until ${day(n.grace_until)}.`;
      return n.effective_at ? `This starts on ${day(n.effective_at)}. Until then nothing changes.` : '';
    }
    if (n.kind === 'plan_change_general' && n.effective_at) return `This starts on ${day(n.effective_at)}. Until then nothing changes.`;
    return '';
  }
  fetch('/api/notifications/', { credentials: 'include' }).then((r) => r.ok ? r.json() : { notices: [] }).then((d) => {
    (d.notices || []).slice(0, 3).forEach((n) => {
      const el = document.createElement('div');
      el.className = 'omx-notice';
      el.innerHTML = `<div><b>${esc(n.title)}</b><p>${esc(n.message)}</p>${line(n) ? `<p class="omx-notice-when">${esc(line(n))}</p>` : ''}
        ${String(n.kind || '').startsWith('plan_change') ? '<p class="omx-notice-when">Your questionnaires, responses and files are not affected. <a href="/pricing">See the plans</a></p>' : ''}
        ${n.link && /^\/[a-z]/.test(n.link) ? `<p class="omx-notice-when"><a href="${esc(n.link)}">Open</a></p>` : ''}</div>
        <button type="button" class="omx-notice-x" aria-label="Got it">Got it</button>`;
      el.querySelector('button').addEventListener('click', () => {
        fetch(`/api/notifications/${encodeURIComponent(n.id)}/read`, { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        el.remove();
      });
      box.append(el);
    });
  }).catch(() => {});
})();
