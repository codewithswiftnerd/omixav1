/* Omixa home page: scroll-linked motion, element by element.

   Every [data-scene] block has a progress p (0 = just entering at the bottom of the screen,
   1 = settled) tied directly to the scroll position, so everything plays backwards when you
   scroll up. Inside a scene, each element marked [data-m] moves on its own:

     data-m="x,y,rot,scale,delay"   where it starts (px, px, deg, scale) and how late it starts (0-0.8)
     data-depth="n"                 extra parallax: keeps drifting by n px per screen while visible,
                                    so phones and cards move at a different speed from the text

   Headings fade from almost invisible to ink (CSS, via --p on the scene).
   Decoration only; skipped completely when the visitor prefers reduced motion. */
(function () {
  'use strict';
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var scenes = Array.prototype.slice.call(document.querySelectorAll('[data-scene]'));
  if (!scenes.length) return;
  document.documentElement.classList.add('delight');

  var small = window.matchMedia('(max-width: 900px)');
  function clamp(x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
  function easeOut(x) { return 1 - Math.pow(1 - x, 3); }

  var items = scenes.map(function (scene) {
    var els = Array.prototype.slice.call(scene.querySelectorAll('[data-m],[data-depth]')).map(function (el) {
      var m = (el.getAttribute('data-m') || '0,0,0,1,0').split(',').map(parseFloat);
      return { el: el, x: m[0] || 0, y: m[1] || 0, r: m[2] || 0, s: isNaN(m[3]) ? 1 : m[3], d: m[4] || 0,
               depth: parseFloat(el.getAttribute('data-depth')) || 0, sticker: el.classList.contains('stk') };
    });
    return { scene: scene, els: els };
  });

  var ticking = false;
  function update() {
    ticking = false;
    var vh = window.innerHeight || 800, k = small.matches ? 0.55 : 1;
    for (var i = 0; i < items.length; i++) {
      var sc = items[i].scene, r = sc.getBoundingClientRect();
      if (r.bottom < -300 || r.top > vh + 300) continue;
      var p = clamp((vh - r.top) / (vh * 0.55));               // entering
      var c = ((r.top + r.height / 2) - vh / 2) / vh;           // -ish 1..1: where the block sits on screen
      sc.style.setProperty('--p', easeOut(p).toFixed(3));
      for (var j = 0; j < items[i].els.length; j++) {
        var it = items[i].els[j];
        var q = easeOut(clamp((p - it.d) / (1 - it.d)));
        var tx = it.x * (1 - q) * k, ty = (it.y * (1 - q) + it.depth * c) * k;
        var rot = it.r * (1 - q), s = it.s + (1 - it.s) * q;
        if (it.sticker) {   // stickers keep their own drag offset and tilt, so animate through variables
          it.el.style.setProperty('--ex', tx.toFixed(1) + 'px'); it.el.style.setProperty('--ey', ty.toFixed(1) + 'px');
          it.el.style.setProperty('--er', rot.toFixed(2) + 'deg'); it.el.style.setProperty('--es', s.toFixed(3));
        } else {
          it.el.style.transform = 'translate3d(' + tx.toFixed(1) + 'px,' + ty.toFixed(1) + 'px,0) rotate(' + rot.toFixed(2) + 'deg) scale(' + s.toFixed(3) + ')';
        }
        it.el.style.opacity = it.el.hasAttribute('data-m') ? Math.min(1, q * 1.4).toFixed(3) : '';
      }
    }
  }
  function request() { if (!ticking) { ticking = true; requestAnimationFrame(update); } }
  window.addEventListener('scroll', request, { passive: true });
  window.addEventListener('resize', request);
  update();
})();

/* Works-with stickers: drag them around the desk (mouse or finger); a tap without moving
   opens the sticker to show how Omixa works with that tool. Positions are not saved. */
(function () {
  'use strict';
  var desk = document.getElementById('wwDesk');
  if (!desk) return;
  Array.prototype.forEach.call(desk.querySelectorAll('.stk'), function (stk) {
    var sx = 0, sy = 0, bx = 0, by = 0, moved = false, id = null;
    stk.addEventListener('pointerdown', function (e) {
      id = e.pointerId; moved = false; sx = e.clientX; sy = e.clientY;
      bx = parseFloat(stk.style.getPropertyValue('--dx')) || 0; by = parseFloat(stk.style.getPropertyValue('--dy')) || 0;
      stk.setPointerCapture(id);
    });
    stk.addEventListener('pointermove', function (e) {
      if (e.pointerId !== id) return;
      var dx = e.clientX - sx, dy = e.clientY - sy;
      if (!moved && Math.abs(dx) + Math.abs(dy) < 6) return;
      moved = true; stk.classList.add('is-dragging');
      stk.style.setProperty('--dx', (bx + dx) + 'px'); stk.style.setProperty('--dy', (by + dy) + 'px');
    });
    function end(e) {
      if (e.pointerId !== id) return;
      id = null; stk.classList.remove('is-dragging');
      if (!moved) {
        var open = stk.classList.contains('is-open');
        Array.prototype.forEach.call(desk.querySelectorAll('.stk.is-open'), function (o) { o.classList.remove('is-open'); });
        if (!open) stk.classList.add('is-open');
      }
    }
    stk.addEventListener('pointerup', end);
    stk.addEventListener('pointercancel', end);
  });
})();
