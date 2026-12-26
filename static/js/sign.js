/* Sign-in pages: the circles on the coloured side drift a little towards the pointer. Decoration only. */
(function () {
  var box = document.querySelector('.si');
  if (!box || !window.matchMedia || matchMedia('(prefers-reduced-motion: reduce)').matches || !matchMedia('(pointer: fine)').matches) return;
  box.addEventListener('pointermove', function (e) {
    var r = box.getBoundingClientRect();
    box.style.setProperty('--mx', ((e.clientX - r.left) / r.width - .5).toFixed(3));
    box.style.setProperty('--my', ((e.clientY - r.top) / r.height - .5).toFixed(3));
  });
  box.addEventListener('pointerleave', function () { box.style.setProperty('--mx', 0); box.style.setProperty('--my', 0); });
})();
