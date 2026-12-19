(function () {
  const box = document.getElementById('certBox'), id = box.dataset.id;
  const $ = (x) => document.getElementById(x);
  fetch(`/api/academy/certificates/${encodeURIComponent(id)}`).then((r) => r.json().then((j) => ({ ok: r.ok, j }))).then(({ ok, j }) => {
    if (!ok) { $('certTitle').textContent = 'No certificate with this number'; $('certText').textContent = 'Check the number on the certificate. Omixa Academy numbers look like OMX-A-1A2B3C4D.'; return; }
    const c = j.certificate;
    $('certTitle').textContent = 'This certificate is genuine';
    $('certText').textContent = `${c.name} completed “${c.course_title}” on Omixa Academy on ${new Date(c.issued_at * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}` + (c.instructors && c.instructors.length ? `, taught by ${c.instructors.join(', ')}.` : '.');
    $('certActions').innerHTML = `<a class="kz-btn" href="/api/academy/certificates/${encodeURIComponent(c.id)}.pdf">Download the certificate</a>`;
  }).catch(() => { $('certTitle').textContent = 'Couldn’t check right now'; });
})();
