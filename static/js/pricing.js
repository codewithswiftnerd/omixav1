(function () {
  const msg = document.getElementById('priceMsg');
  document.querySelectorAll('[data-plan]').forEach(btn => btn.addEventListener('click', async () => {
    const plan = btn.getAttribute('data-plan');
    const m = await Omixa.me();
    if (!m.user) { window.location.href = '/login?next=' + encodeURIComponent('/pricing') + '&plan=' + plan; return; }
    btn.disabled = true; msg.textContent = 'Opening secure checkout…';
    const r = await Omixa.api('/api/billing/checkout', { method: 'POST', body: { plan } });
    if (r.ok && r.json.authorization_url) { window.location.href = r.json.authorization_url; return; }
    msg.textContent = r.json.error || 'Could not start checkout.';
    btn.disabled = false;
  }));
  // Passes: one payment, no renewal (accounts/passes.py).
  document.querySelectorAll('[data-pass]').forEach((btn) => btn.addEventListener('click', async () => {
    const m = await Omixa.me();
    if (!m.user) { window.location.href = '/login?next=' + encodeURIComponent('/pricing#pass-' + btn.dataset.pass); return; }
    btn.disabled = true; msg.textContent = 'Opening secure checkout…';
    const r = await Omixa.api('/api/billing/pass', { method: 'POST', body: { pass: btn.dataset.pass } });
    if (r.ok && r.json.authorization_url) { window.location.href = r.json.authorization_url; return; }
    msg.textContent = r.json.error || 'Could not start checkout.';
    btn.disabled = false;
  }));
  // Signed in on a plan that renews: show which button is theirs and turn the others into a switch.
  Omixa.me().then((m) => {
    const u = m && m.user;
    if (!u || !u.is_pro || !u.renews) return;
    const names = { pro_monthly: 'monthly', pro_annual: 'yearly', pro_team: 'Team' };
    document.querySelectorAll('[data-plan]').forEach((b) => {
      const p = b.getAttribute('data-plan');
      if (p === u.plan) { b.disabled = true; b.textContent = 'Your plan'; }
      else if (names[p]) b.textContent = `Switch to ${names[p]}`;
    });
    const until = u.subscription_expires ? new Date(u.subscription_expires * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' }) : null;
    msg.textContent = `If you switch, you pay for the new plan now and it starts when your current period ends${until ? ` (${until})` : ''}, so no paid days are lost. Your current plan then stops renewing.`;
  }).catch(() => {});
  const plan = new URLSearchParams(window.location.search).get('plan');
  if (plan) { const b = document.querySelector('[data-plan="' + plan + '"]'); if (b) b.focus(); }
})();
