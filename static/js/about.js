/* About page: "Which one sounds like you?" and the table with a line you can drag. Both work with the keyboard. */
(function () {
  var tabs = [].slice.call(document.querySelectorAll('.ab-chips [role=tab]'));
  function show(i, focus) {
    i = (i + tabs.length) % tabs.length;
    tabs.forEach(function (t, k) {
      t.setAttribute('aria-selected', k === i ? 'true' : 'false'); t.tabIndex = k === i ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = k !== i;
    });
    if (focus) tabs[i].focus();
  }
  tabs.forEach(function (t, i) {
    t.addEventListener('click', function () { show(i); });
    t.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { e.preventDefault(); show(i + 1, true); }
      if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { e.preventDefault(); show(i - 1, true); }
    });
  });

  var box = document.getElementById('abBa');
  if (!box) return;
  var range = box.querySelector('input'), touched = false;
  function set(v) { box.style.setProperty('--x', v + '%'); }
  range.addEventListener('input', function () { touched = true; set(range.value); });
  set(range.value);
  // the first time it comes into view the line moves by itself once, so people know they can
  if ('IntersectionObserver' in window && !(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches)) {
    var io = new IntersectionObserver(function (en) {
      if (!en[0].isIntersecting) return;
      io.disconnect();
      var t0 = null;
      requestAnimationFrame(function step(t) {
        if (touched) return;
        t0 = t0 || t;
        var p = Math.min(1, (t - t0) / 1800), v = 50 + Math.sin(p * Math.PI * 2) * 34 * (1 - p * .4);
        set(p < 1 ? v : 50); range.value = p < 1 ? v : 50;
        if (p < 1) requestAnimationFrame(step);
      });
    }, { threshold: .6 });
    io.observe(box);
  }
})();
