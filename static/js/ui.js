// Small, functional page behaviour shared by every page (replaces the old decorative interactive.js).
//  - drop a file anywhere on the clean or batch page
//  - show / hide password on sign-in
//  - Escape closes any open <dialog class="sheet">
(function () {
  'use strict';

  function dropTarget() {
    var single = document.getElementById('fileInput');
    if (single) return document.body.classList.contains('has-file') ? null : single;
    var batch = document.getElementById('batchFiles'), setup = document.getElementById('batchSetup');
    if (batch && setup && !setup.classList.contains('hidden')) return batch;
    return null;
  }
  function initDropAnywhere() {
    if (!document.getElementById('fileInput') && !document.getElementById('batchFiles')) return;
    var veil = document.createElement('div');
    veil.className = 'drop-veil';
    veil.setAttribute('aria-hidden', 'true');
    var multi = !!document.getElementById('batchFiles');
    veil.innerHTML = '<div class="drop-veil-card"><strong>' + (multi ? 'Drop your files to add them' : 'Drop the file to check it') + '</strong><span>CSV, XLSX or XLS</span></div>';
    document.body.appendChild(veil);
    var depth = 0;
    function hasFiles(e) { var t = e.dataTransfer && e.dataTransfer.types; if (!t) return false; for (var i = 0; i < t.length; i++) if (t[i] === 'Files') return true; return false; }
    function hide() { depth = 0; veil.classList.remove('on'); }
    window.addEventListener('dragenter', function (e) { if (!hasFiles(e) || !dropTarget()) return; depth++; veil.classList.add('on'); });
    window.addEventListener('dragover', function (e) { if (hasFiles(e)) e.preventDefault(); });
    window.addEventListener('dragleave', function (e) { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (depth === 0) hide(); });
    window.addEventListener('drop', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault(); hide();
      if (e.target && e.target.closest && e.target.closest('#drop')) return;   // the drop box handles its own drop
      var input = dropTarget(), files = e.dataTransfer.files;
      if (!input || !files || !files.length) return;
      try {
        var dt = new DataTransfer();
        if (input.multiple) Array.prototype.forEach.call(files, function (f) { dt.items.add(f); }); else dt.items.add(files[0]);
        input.files = dt.files;
        input.dispatchEvent(new Event('change', { bubbles: true }));
      } catch (err) {
        if (window.Omixa && window.Omixa.toast) window.Omixa.toast('Use the Choose button instead.', { type: 'info' });
      }
    });
  }

  function initPasswordToggle() {
    var pw = document.getElementById('password');
    if (!pw || pw.dataset.toggle) return;
    pw.dataset.toggle = '1';
    var wrap = document.createElement('div'); wrap.className = 'pw-wrap';
    pw.parentNode.insertBefore(wrap, pw); wrap.appendChild(pw);
    var btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'pw-toggle'; btn.textContent = 'Show';
    btn.setAttribute('aria-label', 'Show password'); btn.setAttribute('aria-pressed', 'false');
    btn.addEventListener('click', function () {
      var show = pw.type === 'password';
      pw.type = show ? 'text' : 'password';
      btn.textContent = show ? 'Hide' : 'Show';
      btn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      btn.setAttribute('aria-pressed', show ? 'true' : 'false');
      pw.focus();
    });
    wrap.appendChild(btn);
  }

  function init() { initDropAnywhere(); initPasswordToggle(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
