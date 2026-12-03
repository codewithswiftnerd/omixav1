// Signed-in home: recent files first, then the plan, the invite link and saved standards.
(async function () {
  const { esc, api, fmtDate, fmtDay } = Omixa;
  const $ = id => document.getElementById(id);
  const m = await Omixa.me();
  if (!m.user) { Omixa.goLogin(); return; }
  const u = m.user;
  const first = (u.name || '').split(' ')[0];
  const hour = new Date().getHours();
  $('dhHello').textContent = (hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening') + (first ? ', ' + first : '');
  $('who').textContent = u.email || '';

  const pay = new URLSearchParams(window.location.search).get('payment');
  const banners = {
    success: ['alert-success', 'Payment received. Omixa Pro is now active on your account.'],
    failed: ['alert-error', 'The payment did not go through. You have not been charged for Pro.'],
    pending: ['alert-info', 'Your payment is still being confirmed. This page will update shortly.'],
    unknown: ['alert-error', 'We could not match that payment to your account.'],
  };
  if (pay && banners[pay]) { const b = $('payBanner'); b.className = 'alert ' + banners[pay][0]; b.textContent = banners[pay][1]; }

  // ---- plan
  const label = { pro_monthly: 'Pro Monthly', pro_annual: 'Pro Annual', pro_team: 'Team', pro_team_member: 'Pro (team)', free: 'Free' }[u.plan] || 'Free';
  $('planBadge').textContent = label;
  $('planBadge').className = 'badge ' + (u.is_pro ? 'badge-plan-pro' : 'badge-plan-free');
  let text = 'Free cleaning with the full engine, a few files a day.';
  if (u.is_pro) text = (u.renews ? 'Renews on ' : 'Access until ') + fmtDay(u.subscription_expires) + (u.renews ? '.' : '. It will not renew.');
  else if (u.status === 'expired') text = 'Your Pro subscription ended on ' + fmtDay(u.subscription_expires) + '. Your standards and history come back when you resubscribe.';
  else if (u.status === 'pending') text = 'Waiting for payment confirmation.';
  if (u.payment_failed && u.is_pro) text += ' Your last renewal payment failed. Update your card to keep Pro.';
  $('planText').textContent = text;

  try {
    const r = await fetch('/api/credits/', { credentials: 'include' });
    if (r.ok) {
      const st = await r.json();
      if (!st.unlimited) {
        const total = st.limit + (st.bonus || 0), used = Math.max(0, total - st.total_left);
        $('usage').innerHTML = `<div class="meter" role="meter" aria-valuemin="0" aria-valuemax="${esc(total)}" aria-valuenow="${esc(used)}" aria-label="Free cleans used today"><i style="width:${Math.min(100, Math.round(used / Math.max(1, total) * 100))}%"></i></div>
          <p class="muted"><b>${esc(st.total_left)}</b> of ${esc(total)} free cleans left today. They reset at midnight.</p>`;
      } else {
        $('usage').innerHTML = '<p class="muted">Unlimited cleaning.</p>';
      }
    }
  } catch (e) { /* the plan card still shows */ }

  const actions = $('planActions');
  if (u.is_pro) {
    actions.innerHTML = '<button class="btn btn-secondary btn-sm" id="manageBtn" type="button">Manage subscription</button>';
    $('manageBtn').addEventListener('click', async () => {
      const b = $('manageBtn'); b.setAttribute('aria-busy', 'true');
      const r = await api('/api/billing/manage', { method: 'POST', body: {} });
      b.removeAttribute('aria-busy');
      if (r.ok && r.json.url) window.open(r.json.url, '_blank', 'noopener'); else Omixa.toast(r.json.error || 'Could not open subscription management.', { type: 'error' });
    });
  } else {
    actions.innerHTML = '<a class="btn btn-primary btn-sm" href="/pricing">Upgrade to Pro</a>';
  }

  // ---- free accounts: say what history and standards are, and where they come from
  if (!u.is_pro) {
    $('proUpsell').classList.remove('hidden');
    $('allHistory').classList.add('hidden');
    $('history').innerHTML = '<div class="empty-mini"><p>With Pro, every file you clean is saved here with its before and after score and a downloadable report. Your rows are never kept.</p><a class="btn btn-secondary btn-sm" href="/pricing">See Pro</a></div>';
    $('profiles').innerHTML = '<p class="muted">Save a standard like “Research dataset” once, and Pro checks every file against it.</p>';
    return;
  }

  // ---- Pro: real history, batches and standards
  const [pr, hr, br] = await Promise.all([api('/api/profiles/'), api('/api/sessions/'), api('/api/batches/')]);
  const profiles = (pr.json && pr.json.profiles) || [], sessions = (hr.json && hr.json.sessions) || [];
  const cls = s => s >= 85 ? 'badge-success' : s >= 60 ? 'badge-warning' : 'badge-danger';
  $('history').innerHTML = sessions.length ? `<ul class="list">${sessions.slice(0, 6).map(s => `<li>
      <div class="grow"><a href="/sessions/${esc(s.id)}">${esc(s.dataset_name)}</a><span>${fmtDate(s.created_at)}${s.issue_count != null ? ' · ' + esc(s.issue_count) + ' to check' : ''}</span></div>
      <span class="score-pair"><span class="from">${esc(s.score_before)}</span> → <span class="badge ${cls(s.score_after)}">${esc(s.score_after)}</span></span></li>`).join('')}</ul>`
    : '<div class="empty-mini"><p>Nothing yet. Files you clean while signed in appear here.</p><a class="btn btn-primary btn-sm" href="/clean">Clean a file</a></div>';

  const batches = (br.ok && br.json.batches) || [];
  if (batches.length) {
    $('batchesCard').classList.remove('hidden');
    const tone = st => st === 'completed' ? 'badge-success' : st === 'failed' ? 'badge-danger' : st === 'completed_with_errors' ? 'badge-warning' : 'badge-plan-free';
    $('batches').innerHTML = `<ul class="list">${batches.slice(0, 4).map(b => `<li>
      <div class="grow"><b>${esc(b.counts.completed)} of ${esc(b.counts.total)} files cleaned</b><span>${fmtDate(b.created_at)}</span></div>
      <span class="badge ${tone(b.status)}">${esc(String(b.status).replace(/_/g, ' '))}</span>
      ${b.download_all_url ? `<a class="btn btn-secondary btn-sm" href="${esc(b.download_all_url)}">Download ZIP</a>` : ''}</li>`).join('')}</ul>
      <p class="panel-foot muted">Batch results are kept for ${esc(batches[0].retention_hours)} hours, then deleted.</p>`;
  }

  $('profiles').innerHTML = profiles.length
    ? `<ul class="list">${profiles.slice(0, 4).map(p => `<li><div class="grow"><a href="/profiles/${esc(p.id)}">${esc(p.name)}</a><span>Updated ${fmtDay(p.updated_at)}</span></div></li>`).join('')}</ul>`
    : '<p class="muted">No standards yet. <a href="/profiles/new">Create one</a> to check files against your own rules.</p>';
  if (profiles.length) $('profiles').classList.remove('panel-body');
})();
