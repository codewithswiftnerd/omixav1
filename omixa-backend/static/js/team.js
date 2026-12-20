// Team plan: create the team, invite people by email, remove them; members see who they're with.
(async function () {
  const { esc, api } = Omixa;
  const body = document.getElementById('tmBody');
  const msg = (t, k) => { const m = document.getElementById('tmMsg'); m.className = 'alert alert-' + (k || 'info'); m.textContent = t; };

  async function load() {
    const r = await api('/api/team/');
    if (r.status === 401 || r.status === 503) { Omixa.goLogin(); return; }
    const t = r.json;
    if (t.role === 'owner') {
      const team = t.team, members = team.members || [];
      const free = team.seats - 1 - members.length;
      body.innerHTML = `<section class="card tm-card">
        <div class="card-title-row"><h2>${esc(team.name)}</h2><span class="badge badge-plan-pro">${members.length + 1} of ${esc(team.seats)} seats</span></div>
        ${t.active ? '' : '<div class="sx-warn"><strong>Your Team plan isn’t active</strong><p>Members lose Pro until it is renewed.</p></div>'}
        <ul class="tm-list">
          <li><span class="kz-avatar">${esc((team.owner_email || 'Y')[0].toUpperCase())}</span><div><b>${esc(team.owner_email || 'You')}</b><span>Owner</span></div></li>
          ${members.map(m => `<li><span class="kz-avatar">${esc(m.email[0].toUpperCase())}</span><div><b>${esc(m.email)}</b>
            <span>${m.status === 'active' ? 'Member · Pro' : 'Invited · joins when they sign in with this email'}</span></div>
            <button type="button" class="link-btn" data-remove="${esc(m.email)}">Remove</button></li>`).join('')}
        </ul>
        ${free > 0 ? `<form id="tmInvite" class="tm-invite"><input type="email" id="tmEmail" placeholder="colleague@university.edu.ng" required aria-label="Email to invite">
          <button class="kz-btn" type="submit">Invite</button></form><p class="hint">${free} seat${free === 1 ? '' : 's'} left.</p>`
          : '<p class="hint">All seats are in use.</p>'}
      </section>`;
      const f = document.getElementById('tmInvite');
      if (f) f.addEventListener('submit', async e => {
        e.preventDefault();
        const r2 = await api('/api/team/members', { method: 'POST', body: { email: document.getElementById('tmEmail').value } });
        if (!r2.ok) msg(r2.json.error, 'error'); else { msg('Invite saved. They join the moment they sign in with that email.', 'success'); load(); }
      });
    } else if (t.role === 'member') {
      body.innerHTML = `<section class="card tm-card"><div class="card-title-row"><h2>${esc(t.team.name)}</h2><span class="badge badge-plan-pro">Member</span></div>
        <p>You have Omixa Pro through this team (owner: ${esc(t.team.owner_email)}). You can use the team’s shared cleaning recipes.</p>
        <button type="button" class="kz-btn kz-btn-ghost kz-btn-sm" id="tmLeave">Leave team</button></section>`;
      document.getElementById('tmLeave').addEventListener('click', async () => { await api('/api/team/leave', { method: 'POST', body: {} }); load(); });
    } else if (t.can_create) {
      body.innerHTML = `<section class="card tm-card"><h2>Name your team</h2><form id="tmCreate" class="tm-invite">
        <input id="tmName" placeholder="e.g. Unilag Public Health Lab" required aria-label="Team name"><button class="kz-btn" type="submit">Create team</button></form></section>`;
      document.getElementById('tmCreate').addEventListener('submit', async e => {
        e.preventDefault();
        const r2 = await api('/api/team/', { method: 'POST', body: { name: document.getElementById('tmName').value } });
        if (!r2.ok) msg(r2.json.error, 'error'); else load();
      });
    } else {
      body.innerHTML = `<section class="card tm-card tm-pitch"><h2>Omixa for teams</h2>
        <ul class="kz-cov-list tm-why"><li><b>${esc(t.seats)} people, one plan</b><span>Everyone gets every Pro feature.</span></li>
        <li><b>Shared cleaning recipes</b><span>The whole team cleans data the same way.</span></li>
        <li><b>Live Google Forms and Kobo cleaning</b><span>Field data arrives clean for everyone.</span></li></ul>
        <p class="tm-price"><b>₦${Number(t.price_ngn || 0).toLocaleString()}</b> a month for the whole team</p>
        <a class="kz-btn kz-btn-lg" href="/pricing#team">Start a Team plan</a></section>`;
    }
    body.querySelectorAll('[data-remove]').forEach(b => b.addEventListener('click', async () => {
      await api('/api/team/members', { method: 'DELETE', body: { email: b.dataset.remove } }); load();
    }));
  }
  load();
})();
