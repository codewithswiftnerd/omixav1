/* Omixa opening splash (once per browser session). Five short scenes from a real spreadsheet:
     1. "lagos", "LAGOS " and "Lag."  -> one "Lagos"           (they dodge the pointer; tap to tidy)
     2. a crooked column of dates     -> 2024-03-03 x3        (rows lean with the pointer; tap to line up)
     3. "Ada Obi" entered twice       -> one left             (swipe the copy away, or tap)
     4. "You bring the mess. We sort it."                     (words lean toward the pointer; tap to go on)
     5. the violet selection bar becomes the middle page of the Omixa mark; the eye follows the pointer;
        tap the O and the view dives through it into the page.
   Everything also happens by itself, so doing nothing still gives a ~10 second intro. Once the visitor
   joins in, later scenes wait a little longer for them. Pointer moves add depth (parallax) throughout.
   Skipped for reduced motion. "Skip intro" or Escape leave at once.
   ?splash=1 replays it; ?splash=capture exposes el.omxCapture for frame-by-frame video. */
(function () {
  var root = document.documentElement;
  var el = document.getElementById('omxSplash');
  if (!el || !root.classList.contains('splash-on')) return;

  var capture = /[?&]splash=capture/.test(location.search);
  var reduced = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var touch = window.matchMedia && matchMedia('(pointer: coarse)').matches;
  var done = false;
  var $ = function (s) { return el.querySelector(s); };
  var $$ = function (s) { return [].slice.call(el.querySelectorAll(s)); };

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
  if (reduced && !capture) {
    done = true; try { sessionStorage.setItem('omx-splash', '1'); } catch (e) {}
    root.classList.remove('splash-on'); el.parentNode.removeChild(el); return;
  }

  // ---- helpers ----
  function box(node) {      // position inside the splash, ignoring transforms that are still animating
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
  var ref = $('.ms-ref'), val = $('.ms-val'), hintT = $('.ms-hint-t');
  function fx(cell, text) { ref.textContent = cell; val.textContent = text; val.classList.remove('flash'); void val.offsetWidth; val.classList.add('flash'); }
  function add(c) { c.split(' ').forEach(function (k) { el.classList.add(k); }); }
  function hint(text) { if (text) { hintT.textContent = text; add('hint'); } else el.classList.remove('hint'); }
  function markRect(x0, y0, x1, y1) {   // a rectangle in the mark's own units (viewBox 215 195 630 675)
    var m = box($('.ms-markbox')), k = m.w / 630;
    return { x: m.x + (x0 - 215) * k, y: m.y + (y0 - 195) * k, w: (x1 - x0) * k, h: (y1 - y0) * k, k: k };
  }
  var tapWord = touch ? 'Tap' : 'Click';

  // ---- scenes: enter, then an action the visitor can trigger (or that happens by itself), then a short hold ----
  // auto: seconds before the action happens by itself; min: earliest the visitor can trigger it;
  // wait: how long to wait instead once the visitor has joined in; hold: pause after the action.
  var scenes = [
    { auto: 1.05, min: 0.45, wait: 4.5, hold: 1.15,
      enter: function () { fx('B2', 'LAGOS '); add('fxon g1in'); },
      prompt: tapWord + ' to tidy it',
      act: function () {
        add('g1merge'); fx('B2', 'Lagos');
        var b = box($('.ms-clean')); bar(b.x, b.y + b.h * 0.08, b.w, b.h * 0.88, '14px');
      } },
    { auto: 0.75, min: 0.5, wait: 4.5, hold: 0.95,
      enter: function () {
        add('g1out g2in'); fx('C5', '3rd March');
        var c = box($('.ms-g2 .ms-col')); bar(c.x - 26, c.y + c.h / 2 - 5, 10, 10, '50%');
      },
      prompt: tapWord + ' to line them up',
      act: function () {
        add('g2snap'); fx('C5', '2024-03-03');
        var c = box($('.ms-g2 .ms-col')); bar(c.x - 26, c.y + 4, 6, c.h - 8, '3px');
      } },
    { auto: 1.0, min: 0.5, wait: 5, hold: 0.55,
      enter: function () {
        add('g2out g3in'); fx('A9', 'Ada Obi');
        var d = box($('.ms-d2')); bar(d.x - 20, d.y + d.h / 2 - 5, 10, 10, '50%');
      },
      at: [[0.5, function () { var d = box($('.ms-d2')); bar(d.x, d.y, d.w, d.h, '12px'); }]],
      prompt: touch ? 'Swipe the copy away' : 'Drag the copy away',
      act: function () {
        var d2 = $('.ms-d2'); d2.classList.remove('dragging'); d2.style.transform = '';
        add('g3gone'); var d = box(d2); bar(d.x + d.w, d.y + d.h / 2, 0, 0, '12px'); fx('A9', 'Ada Obi  (1 of 1)');
      } },
    { auto: 1.1, min: 0.6, wait: 4, hold: 0.7,
      enter: function () { add('g3out g4in fxoff'); bar(innerWidth / 2, innerHeight / 2, 0, 0, '6px', 0); },
      at: [[0.55, function () { add('g4b'); }]],
      prompt: tapWord + ' to carry on',
      act: function () { add('g4b'); var u = box($('.ms-u')); bar(u.x, u.y + u.h * 0.92, u.w, 10, '5px'); } },
    { auto: 1.9, min: 1.0, wait: 6, hold: 0.8,
      enter: function () {
        add('g4out g5in');
        var r = markRect(293, 256, 773, 808);
        bar(r.x, r.y, r.w, r.h, (73 * r.k) + 'px 0 0 ' + (73 * r.k) + 'px');
      },
      at: [[0.55, function () { add('g5mid'); el.style.setProperty('--bo', 0); }],
           [0.65, function () { add('g5o'); }],
           [0.9, function () { add('g5word'); }],
           [1.3, function () { blink(); }]],
      prompt: tapWord + ' the O to go in',
      act: function () {
        blink();
        var e = markRect(605, 432, 706, 636);
        el.style.setProperty('--ox', (e.x + e.w / 2) + 'px'); el.style.setProperty('--oy', (e.y + e.h / 2) + 'px');
        void el.offsetWidth; add('exit');
      },
      after: [[0.45, function () { add('exit2'); }], [0.8, function () { finish(false); }]] }
  ];
  function blink() { el.classList.remove('g5blink'); void el.offsetWidth; add('g5blink'); }

  var T = 0, si = -1, sceneAt = 0, actAt = -1, atDone = 0, afterDone = 0, engaged = false;
  function cur() { return scenes[si]; }
  function startScene(i) {
    si = i; sceneAt = T; actAt = -1; atDone = 0; afterDone = 0;
    hint(null); scenes[i].enter();
    resetPointerEffects();
  }
  function doAct(byVisitor) {
    var s = cur(); if (!s || actAt >= 0) return;
    if (byVisitor) engage();
    actAt = T; hint(null); s.act();
  }
  function update(dt) {
    if (done) return;
    T += dt;
    if (si < 0) { if (T >= 0.15) startScene(0); return; }
    var s = cur(), since = T - sceneAt;
    while (s.at && atDone < s.at.length && since >= s.at[atDone][0]) { s.at[atDone][1](); atDone++; }
    if (actAt < 0) {
      if (since >= Math.max(s.min, 0.35) && !el.classList.contains('hint')) hint(s.prompt);
      if (since >= (engaged ? s.wait : s.auto)) doAct(false);
      return;
    }
    var after = T - actAt;
    while (s.after && afterDone < s.after.length && after >= s.after[afterDone][0]) { s.after[afterDone][1](); afterDone++; }
    if (!s.after && after >= s.hold && si < scenes.length - 1) startScene(si + 1);
  }
  function tap() {
    var s = cur(); if (!s || actAt >= 0) return;
    if (T - sceneAt >= s.min) doAct(true);
  }

  // ---- pointer: depth everywhere, plus a different response in each scene ----
  var W = innerWidth, H = innerHeight;
  window.addEventListener('resize', function () { W = innerWidth; H = innerHeight; });
  var vs = $$('.ms-v'), rows = $$('.ms-g2 .ms-row'), words = $$('.ms-say i'), eye = $('.ms-eye'), d2 = $('.ms-d2');
  function resetPointerEffects() {
    vs.forEach(function (v) { v.style.removeProperty('--px'); v.style.removeProperty('--py'); v.style.removeProperty('--pr'); });
    words.forEach(function (w) { w.style.translate = ''; });
  }
  var drag = null, lastP = null, travelled = 0;
  function engage() { if (!engaged) { engaged = true; add('engaged'); } }
  function point(x, y) {
    var nx = x / W - 0.5, ny = y / H - 0.5;
    // moving the pointer around counts as joining in: the scenes then wait for the visitor
    if (lastP) { travelled += Math.abs(x - lastP[0]) + Math.abs(y - lastP[1]); if (travelled > 160) engage(); }
    lastP = [x, y];
    var depth = Math.min(1, W / 900);   // gentler on small screens so wide lines never touch the edge
    el.style.setProperty('--gx', (-nx * 22 * depth).toFixed(1) + 'px'); el.style.setProperty('--gy', (-ny * 16 * depth).toFixed(1) + 'px');
    el.style.setProperty('--gx2', (nx * 30).toFixed(1) + 'px'); el.style.setProperty('--gy2', (ny * 22).toFixed(1) + 'px');
    if (si === 0 && actAt < 0) {          // the messy spellings dodge the pointer
      vs.forEach(function (v) {
        var r = v.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        var dx = cx - x, dy = cy - y, d = Math.sqrt(dx * dx + dy * dy) || 1, R = Math.max(160, r.width * 0.9);
        var f = d < R ? (1 - d / R) : 0;
        v.style.setProperty('--px', (dx / d * f * 70).toFixed(1) + 'px');
        v.style.setProperty('--py', (dy / d * f * 70).toFixed(1) + 'px');
        v.style.setProperty('--pr', (f * (dx > 0 ? 9 : -9)).toFixed(1) + 'deg');
      });
    }
    if (si === 1 && actAt < 0) {          // the crooked rows lean with the pointer
      rows.forEach(function (r, i) { r.style.setProperty('--lean', (nx * (i % 2 ? 10 : -8)).toFixed(1) + 'deg'); });
    }
    if (si === 3) {                       // words lean toward the pointer
      words.forEach(function (w) {
        var r = w.getBoundingClientRect(), dx = x - (r.left + r.width / 2), dy = y - (r.top + r.height / 2);
        var d = Math.sqrt(dx * dx + dy * dy) || 1, f = Math.max(0, 1 - d / 260);
        w.style.translate = (dx / d * f * 14).toFixed(1) + 'px ' + (dy / d * f * 10).toFixed(1) + 'px';
      });
    }
    if (si === 4) {                       // the mark turns toward the pointer and its eye follows
      el.style.setProperty('--ry', (nx * 26).toFixed(1) + 'deg'); el.style.setProperty('--rx', (-ny * 18).toFixed(1) + 'deg');
      var m = $('.ms-markbox').getBoundingClientRect(), ex = x - (m.left + m.width * 0.68), ey = y - (m.top + m.height * 0.5);
      var dd = Math.sqrt(ex * ex + ey * ey) || 1, k = Math.min(1, dd / 200);
      eye.style.translate = (ex / dd * 34 * k).toFixed(1) + 'px ' + (ey / dd * 28 * k).toFixed(1) + 'px';
    }
    if (drag) {                           // dragging the duplicate row
      drag.dx = x - drag.x;
      d2.style.transform = 'translateX(' + drag.dx + 'px) rotate(' + (drag.dx * 0.03).toFixed(2) + 'deg)';
    }
  }
  function down(x, y) {
    engage();
    if (si === 2 && actAt < 0 && T - sceneAt >= 0.3) { drag = { x: x, dx: 0 }; d2.classList.add('dragging'); el.style.setProperty('--bo', 0); }
    else drag = null;
  }
  function up() {
    if (drag) {
      var moved = Math.abs(drag.dx); drag = null;
      if (moved > 50 || moved < 6) { doAct(true); }          // swiped far enough, or just tapped
      else { d2.classList.remove('dragging'); d2.style.transform = ''; el.style.setProperty('--bo', 1); }
      return;
    }
    tap();
  }
  el.addEventListener('pointermove', function (e) { point(e.clientX, e.clientY); });
  el.addEventListener('pointerdown', function (e) {
    if (e.target.closest('.ms-skip')) return;
    point(e.clientX, e.clientY); down(e.clientX, e.clientY);
  });
  el.addEventListener('pointerup', function (e) { if (!e.target.closest('.ms-skip')) up(); });
  el.addEventListener('pointercancel', function () { if (drag) { drag = null; d2.classList.remove('dragging'); d2.style.transform = ''; el.style.setProperty('--bo', 1); } });

  $('.ms-skip').addEventListener('click', function () { finish(true); });
  document.addEventListener('keydown', function (e) {
    if (done) return;
    if (e.key === 'Escape') finish(true);
    else if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowRight') { e.preventDefault(); tap(); }
  });

  if (capture) {
    el.omxCapture = {
      step: update, time: function () { return T; },
      point: point, down: function (x, y) { point(x, y); down(x, y); }, up: up,
      scene: function () { return si; }, acted: function () { return actAt >= 0; }
    };
    return;
  }
  var last = null;
  function frame(now) {
    if (done) return;
    if (last === null) last = now;
    update(Math.min(0.1, (now - last) / 1000)); last = now;
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();
