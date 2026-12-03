// Certificate check: hash the dropped file IN THE BROWSER (SHA-256) and compare with the certificate. No upload.
(function () {
  const drop = document.getElementById('vfDrop'), input = document.getElementById('vfFile'), state = document.getElementById('vfState');
  if (!drop || !input) return;
  const want = (drop.dataset.sha || '').toLowerCase();
  async function check(file) {
    state.innerHTML = '<h2>Checking…</h2>';
    const buf = await file.arrayBuffer();
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', buf))).map(b => b.toString(16).padStart(2, '0')).join('');
    const ok = hash === want;
    drop.classList.toggle('vf-ok', ok); drop.classList.toggle('vf-bad', !ok);
    state.innerHTML = ok
      ? '<span class="vf-mark vf-mark-ok">Match</span><h2>This is the certified file</h2><p>It is exactly the file Omixa cleaned. Nothing has been changed since.</p>'
      : '<span class="vf-mark vf-mark-bad">No match</span><h2>This file is different</h2><p>This file is different from the certified one. It may have been edited after cleaning, or it is a different file.</p>';
  }
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  input.addEventListener('change', () => input.files[0] && check(input.files[0]));
  drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('drag'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('drag'));
  drop.addEventListener('drop', e => { e.preventDefault(); drop.classList.remove('drag'); if (e.dataTransfer.files[0]) check(e.dataTransfer.files[0]); });
})();
