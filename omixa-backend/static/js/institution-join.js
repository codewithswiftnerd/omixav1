(function () {
  const box = document.getElementById('joinBox');
  const code = box.dataset.code;
  const $ = (id) => document.getElementById(id);
  const esc = Omixa.esc;
  async function load() {
    const info = await Omixa.api(`/api/institution/join/${encodeURIComponent(code)}`);
    if (!info.ok) { $('joinTitle').textContent = 'This link no longer works'; $('joinText').textContent = info.json.error || 'Ask for a new invite link.'; return; }
    const i = info.json;
    $('joinTitle').textContent = `Join ${i.institution} on Omixa`;
    $('joinText').innerHTML = `You’re invited as a <b>${esc(i.role_label.toLowerCase())}</b>${i.unit ? ` in <b>${esc(i.unit)}</b>` : ''}.
      Your university can see your name, email, role and how much you use Omixa (numbers only). It can’t see your questionnaires, responses or files.`;
    const m = await Omixa.me();
    if (!m.user) {
      $('joinActions').innerHTML = `<a class="kz-btn" href="/login?next=${encodeURIComponent('/join/' + code)}">Sign in to join</a>`;
      return;
    }
    $('joinActions').innerHTML = `<button type="button" class="kz-btn" id="joinBtn">Join as ${esc(m.user.email)}</button>`;
    $('joinBtn').addEventListener('click', async (e) => {
      e.target.disabled = true; e.target.textContent = 'Joining…';
      const r = await Omixa.api(`/api/institution/join/${encodeURIComponent(code)}`, { method: 'POST', body: {} });
      if (!r.ok) { e.target.disabled = false; e.target.textContent = 'Try again'; $('joinText').textContent = r.json.error || 'Could not join.'; return; }
      $('joinTitle').textContent = `You’ve joined ${r.json.joined}`;
      $('joinText').textContent = r.json.seat ? 'Your university gives you Omixa Pro while its plan runs.' : 'All of your university’s Pro seats are in use right now, so you’re on Free for the moment. Your institution admin can give you a seat.';
      $('joinActions').innerHTML = '<a class="kz-btn" href="/institution">Open My university</a>';
    });
  }
  load().catch(() => { $('joinTitle').textContent = 'Something went wrong'; $('joinText').textContent = 'Reload the page to try again.'; });
})();
