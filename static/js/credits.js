// Daily free cleans: the balance pill (OPay-style), the friendly "out of cleans" sheet, and the invite card.
(function () {
  const base = (window.OMIXA_API_BASE || '').trim().replace(/\/$/, '') || window.location.origin;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let last = null;

  function paint(st) {
    if (!st) return;
    last = st;
    document.querySelectorAll('[data-credits]').forEach(el => {
      el.classList.toggle('is-pro', !!st.unlimited);
      el.classList.toggle('is-empty', !st.unlimited && st.total_left <= 0);
      el.innerHTML = st.unlimited
        ? '<span class="cr-dot" aria-hidden="true"></span><b>Unlimited</b> cleaning with Pro'
        : `<span class="cr-dot" aria-hidden="true"></span><b>${esc(st.total_left)}</b> of ${esc(st.limit + (st.bonus || 0))} free cleans left today`;
    });
    const inv = document.getElementById('inviteCard');
    if (inv && st.invite) {
      inv.classList.remove('hidden');
      inv.querySelector('[data-invite-link]').value = st.invite.link;
      inv.querySelector('[data-invite-bonus]').textContent = st.invite.bonus;
      inv.querySelector('[data-invite-joined]').textContent = st.invite.joined;
    }
  }

  async function refresh() {
    try {
      const r = await fetch(base + '/api/credits/', { credentials: 'include' });
      if (r.ok) paint(await r.json());
    } catch (e) { /* the pill simply stays hidden */ }
  }

  function outOfCleans(st) {
    let d = document.getElementById('creditsDialog');
    if (!d) {
      d = document.createElement('dialog');
      d.id = 'creditsDialog';
      d.className = 'm-dialog cr-dialog';
      document.body.appendChild(d);
    }
    d.innerHTML = `<div class="cr-sheet">
      <h2>Your free cleans are finished for today</h2>
      <p>You've used today's ${esc((st && st.limit) || 5)} free cleans. Upgrade to Pro to keep cleaning, as much as you like. Or invite a friend from your dashboard: you both get extra free cleans.</p>
      <div class="cr-actions">
        <a class="kz-btn kz-btn-lg" href="/pricing">Upgrade to Pro</a>
        <button type="button" class="link-btn" data-close>Not now</button>
      </div></div>`;
    d.querySelector('[data-close]').addEventListener('click', () => d.close());
    if (d.showModal) d.showModal(); else d.setAttribute('open', '');
  }

  document.addEventListener('click', async e => {
    const b = e.target.closest && e.target.closest('[data-copy-invite]');
    if (!b) return;
    const input = document.querySelector('[data-invite-link]');
    try { await navigator.clipboard.writeText(input.value); b.textContent = 'Copied!'; }
    catch (err) { input.select(); }
    setTimeout(() => { b.textContent = 'Copy link'; }, 1800);
  });

  window.OmixaCredits = { refresh, paint, outOfCleans, get last() { return last; } };
  refresh();
})();
