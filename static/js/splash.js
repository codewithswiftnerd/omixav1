/* Omixa opening splash (about 10 seconds, once per browser session).
   Three kinds of mess from a real spreadsheet tidy themselves under a violet selection bar:
     1. "lagos", "LAGOS " and "Lag." collapse into one "Lagos"
     2. a crooked column of dates straightens and agrees on 2024-03-03
     3. a name entered twice loses its copy
   then "You bring the mess. We sort it.", the bar becomes the violet middle page of the Omixa mark,
   and the view dives through the O's eye into the page.
   A formula bar at the top shows what is in the "cell" at each moment.
   Skipped for people who ask for reduced motion. Skip button or Escape leave at once.
   ?splash=1 replays it; ?splash=capture exposes el.omxCapture (step / time) for frame-by-frame video. */
(function () {
  var root = document.documentElement;
  var el = document.getElementById('omxSplash');
  if (!el || !root.classList.contains('splash-on')) return;

  var capture = /[?&]splash=capture/.test(location.search);
  var reduced = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var done = false;
  var $ = function (s) { return el.querySelector(s); };

  function cleanup() {
    root.classList.remove('splash-on');
    if (el.parentNode) el.parentNode.removeChild(el);
    if (!reduced) { root.classList.add('intro-reveal'); setTimeout(function () { root.classList.remove('intro-reveal'); }, 1100); }
  }
  function finish(fast) {
    if (done) return;
    done = true;
    try { sessionStorage.setItem('omx-splash', '1'); } catch (e) {}
    if (fast) { el.style.transition = 'opacity .3s ease'; el.style.opacity = '0'; setTimeout(cleanup, 320); }
    else cleanup();
  }
  if (reduced && !capture) { done = true; try { sessionStorage.setItem('omx-splash', '1'); } catch (e) {} root.classList.remove('splash-on'); el.parentNode.removeChild(el); return; }

  // Position of an element inside the splash, ignoring any transforms still animating
  function box(node) {
    var x = 0, y = 0, n = node;
    while (n && n !== el) { x += n.offsetLeft; y += n.offsetTop; n = n.offsetParent; }
    return { x: x, y: y, w: node.offsetWidth, h: node.offsetHeight };
  }
  function bar(x, y, w, h, r, o) {
    var s = el.style;
    s.setProperty('--bx', x + 'px'); s.setProperty('--by', y + 'px');
    s.setProperty('--bw', w + 'px'); s.setProperty('--bh', h + 'px');
    s.setProperty('--br', r); s.setProperty('--bo', o === undefined ? 1 : o);
  }
  var ref = $('.ms-ref'), val = $('.ms-val');
  function fx(cell, text) {
    ref.textContent = cell; val.textContent = text;
    val.classList.remove('flash'); void val.offsetWidth; val.classList.add('flash');
  }
  function add(c) { c.split(' ').forEach(function (k) { el.classList.add(k); }); }

  // Mark geometry, in the svg's own units (viewBox 215 195 630 675)
  function markRect(x0, y0, x1, y1) {
    var m = box($('.ms-markbox')), k = m.w / 630;
    return { x: m.x + (x0 - 215) * k, y: m.y + (y0 - 195) * k, w: (x1 - x0) * k, h: (y1 - y0) * k, k: k };
  }

  var steps = [
    [0.1, function () { fx('B2', 'LAGOS '); add('fxon'); }],
    [0.15, function () { add('g1in'); }],
    [1.2, function () {   // select and tidy
      add('g1merge'); fx('B2', 'Lagos');
      var b = box($('.ms-clean')); bar(b.x, b.y + b.h * 0.08, b.w, b.h * 0.88, '14px');
    }],
    [2.35, function () {
      add('g1out g2in'); fx('C5', '3rd March');
      var c = box($('.ms-g2 .ms-col')); bar(c.x - 26, c.y + c.h / 2 - 5, 10, 10, '50%');
    }],
    [3.1, function () {
      add('g2snap'); fx('C5', '2024-03-03');
      var c = box($('.ms-g2 .ms-col')); bar(c.x - 26, c.y + 4, 6, c.h - 8, '3px');
    }],
    [4.05, function () {
      add('g2out g3in'); fx('A9', 'Ada Obi');
      var d = box($('.ms-d2')); bar(d.x - 20, d.y + d.h / 2 - 5, 10, 10, '50%');
    }],
    [4.55, function () { var d = box($('.ms-d2')); bar(d.x, d.y, d.w, d.h, '12px'); }],
    [5.05, function () { add('g3gone'); var d = box($('.ms-d2')); bar(d.x + d.w, d.y + d.h / 2, 0, 0, '12px'); fx('A9', 'Ada Obi  (1 of 1)'); }],
    [5.6, function () { add('g3out g4in fxoff'); bar(innerWidth / 2, innerHeight / 2, 0, 0, '6px', 0); }],
    [6.15, function () { add('g4b'); }],
    [6.7, function () {
      var u = box($('.ms-u')), b = box($('.ms-g4 .b'));
      // the underline starts from the left edge of "sort it." on its line
      bar(u.x, u.y + u.h * 0.92, u.w, 10, '5px');
      if (!u.w) bar(b.x, b.y + b.h, b.w, 10, '5px');
    }],
    [7.4, function () {
      add('g4out g5in');
      var r = markRect(293, 256, 773, 808);
      bar(r.x, r.y, r.w, r.h, (73 * r.k) + 'px 0 0 ' + (73 * r.k) + 'px');
    }],
    [7.95, function () { add('g5mid'); el.style.setProperty('--bo', 0); }],
    [8.05, function () { add('g5o'); }],
    [8.3, function () { add('g5word'); }],
    [8.7, function () { add('g5blink'); }],
    [9.3, function () {
      var e = markRect(605, 432, 706, 636);
      el.style.setProperty('--ox', (e.x + e.w / 2) + 'px'); el.style.setProperty('--oy', (e.y + e.h / 2) + 'px');
      void el.offsetWidth; add('exit');
    }],
    [9.75, function () { add('exit2'); }],
    [10.1, function () { finish(false); }]
  ];

  var T = 0, si = 0;
  function update(dt) {
    if (done) return;
    T += dt;
    while (si < steps.length && T >= steps[si][0]) { steps[si][1](); si++; }
  }

  $('.ms-skip').addEventListener('click', function () { finish(true); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') finish(true); });

  if (capture) { el.omxCapture = { step: update, time: function () { return T; } }; return; }
  var last = null;
  function frame(now) {
    if (done) return;
    if (last === null) last = now;
    update(Math.min(0.1, (now - last) / 1000)); last = now;
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();
