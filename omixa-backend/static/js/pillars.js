// Dashboard: one line per part of Omixa, each linking to where the work continues.
(function () {
  const box = document.getElementById('omxPillars');
  if (!box) return;
  const n = (x) => Number(x || 0).toLocaleString();
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  fetch('/api/overview/', { credentials: 'include' }).then((r) => r.ok ? r.json() : null).then((d) => {
    if (!d) return;
    const cards = [];
    const f = d.forms || {}, r = d.research || {}, a = d.academy || {};
    cards.push(['/questionnaires', 'Forms', `${n(f.live)} live · ${n(f.responses_this_month)} responses this month`]);
    cards.push(['/clean', 'Data', `${n((d.data || {}).cleans_this_month)} cleans this month`]);
    cards.push(['/research', 'Research', r.help_waiting_for_you ? `${n(r.help_waiting_for_you)} expert-help request${r.help_waiting_for_you === 1 ? '' : 's'} waiting for you`
      : `${n(r.projects)} project${r.projects === 1 ? '' : 's'}${r.shared_with_me ? ` · ${n(r.shared_with_me)} shared with you` : ''}`]);
    cards.push([a.continue ? `/academy/learn/${encodeURIComponent(a.continue.id)}` : '/academy', 'Academy',
      a.continue ? `Continue “${a.continue.title}” (${a.continue.progress}%)` : a.completed ? `${n(a.completed)} course${a.completed === 1 ? '' : 's'} completed` : 'Short courses on research and SPSS']);
    if (d.institution) cards.push(['/institution', 'My university', `${d.institution.name} · ${d.institution.role}`]);
    box.innerHTML = '<h2 class="omx-pillars-h">Your Omixa</h2><div class="omx-pillars-grid">' + cards.map(([href, t, line]) =>
      `<a class="omx-pillar" href="${esc(href)}"><b>${esc(t)}</b><span>${esc(line)}</span></a>`).join('') + '</div>';
    box.hidden = false;
  }).catch(() => {});
})();
