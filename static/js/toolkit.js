/* Home page tab lists ("From your topic to your finished report", "Everything else in Omixa Pro"). Plays through the features by itself while it is on
   screen (a thin bar under the current one shows the time left) and stops for good once the visitor picks one.
   Arrow keys move between tabs. */
[].forEach.call(document.querySelectorAll('[data-tk]'), function (body) {
  var tabs = [].slice.call(body.querySelectorAll('.tk-tab'));
  var reduced = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var DUR = 5200, timer = null, auto = !reduced, visible = false, idx = 0;

  tabs.forEach(function (t) { var s = document.createElement('span'); s.className = 'tk-timer'; s.appendChild(document.createElement('i')); t.appendChild(s); });
  body.style.setProperty('--tk-dur', DUR + 'ms');

  function show(i, focus) {
    idx = (i + tabs.length) % tabs.length;
    tabs.forEach(function (t, k) {
      var on = k === idx, panel = document.getElementById(t.getAttribute('aria-controls'));
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
      if (panel) { panel.hidden = !on; panel.classList.toggle('is-on', on); }
    });
    if (focus) tabs[idx].focus();
    // keep the chosen chip in view on phones (horizontal list)
    var list = tabs[idx].parentNode;
    if (list.scrollWidth > list.clientWidth) list.scrollTo({ left: tabs[idx].offsetLeft - 20, behavior: reduced ? 'auto' : 'smooth' });
    schedule();
  }
  function schedule() {
    clearTimeout(timer);
    // restart the little progress bar on the current tab
    body.classList.remove('is-auto'); void body.offsetWidth;
    if (auto && visible) { body.classList.add('is-auto'); timer = setTimeout(function () { show(idx + 1); }, DUR); }
  }
  function stopAuto() { auto = false; clearTimeout(timer); body.classList.remove('is-auto'); }

  tabs.forEach(function (t, i) {
    t.addEventListener('click', function () { stopAuto(); show(i); });
    t.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { e.preventDefault(); stopAuto(); show(idx + 1, true); }
      if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { e.preventDefault(); stopAuto(); show(idx - 1, true); }
    });
  });
  body.addEventListener('pointerenter', function (e) { if (e.pointerType === 'mouse') { clearTimeout(timer); body.classList.remove('is-auto'); } });
  body.addEventListener('pointerleave', function (e) { if (e.pointerType === 'mouse') schedule(); });

  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (entries) {
      visible = entries[0].isIntersecting; schedule();
    }, { threshold: 0.35 }).observe(body);
  }
});
