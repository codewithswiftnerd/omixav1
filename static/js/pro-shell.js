// Pro sidebar: shows who is signed in and wires the sidebar "Sign out" button.
(async function () {
  if (!window.Omixa) return;
  const nameEl = document.getElementById('sideName');
  const mailEl = document.getElementById('sideEmail');
  const avatar = document.getElementById('sideAvatar');
  const out = document.getElementById('sideSignOut');
  if (out) out.addEventListener('click', async () => {
    out.disabled = true;
    await Omixa.api('/api/auth/logout', { method: 'POST', body: {} });
    window.location.href = '/';
  });
  try {
    const m = await Omixa.me();
    if (!m.user) return;
    const u = m.user;
    if (nameEl) nameEl.textContent = u.name || 'Your account';
    if (mailEl) mailEl.textContent = u.email || '';
    const letter = ((u.name || u.email || 'O').trim()[0] || 'O').toUpperCase();
    if (avatar) avatar.textContent = letter;
    const top = document.getElementById('topAvatar');
    if (top) top.textContent = letter;
  } catch (e) { /* sidebar stays generic */ }
})();
