/* Home, "How it works" (client, 15 Dec 2026): real screens from the app, one
   at a time, moved by hand only. Arrows, the three step buttons, arrow keys
   once the section has focus, and a swipe on a phone. No autoplay. */
(function () {
  'use strict';
  var sec = document.querySelector('[data-hx]');
  if (!sec) return;
  var slides = [].slice.call(sec.querySelectorAll('.hx-slide'));
  var steps = [].slice.call(sec.querySelectorAll('.hx-step'));
  var cap = sec.querySelector('[data-hx-cap]'), num = sec.querySelector('[data-hx-n]');
  var at = 0;

  function go(i) {
    at = (i + slides.length) % slides.length;
    slides.forEach(function (s, k) { s.classList.toggle('on', k === at); });
    var st = slides[at].getAttribute('data-step');
    steps.forEach(function (b) {
      var on = b.getAttribute('data-step') === st;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    cap.innerHTML = slides[at].getAttribute('data-cap');
    num.textContent = at + 1;
    var next = slides[at + 1] && slides[at + 1].querySelector('img');
    if (next) next.loading = 'eager';
  }

  sec.querySelector('[data-prev]').addEventListener('click', function () { go(at - 1); });
  sec.querySelector('[data-next]').addEventListener('click', function () { go(at + 1); });
  steps.forEach(function (b) {
    b.addEventListener('click', function () { go(+b.getAttribute('data-go')); });
  });
  sec.addEventListener('keydown', function (e) {
    if (e.target.closest('input, textarea')) return;
    if (e.key === 'ArrowRight') { go(at + 1); e.preventDefault(); }
    if (e.key === 'ArrowLeft') { go(at - 1); e.preventDefault(); }
  });
  var x0 = null, frame = sec.querySelector('.hx-frame');
  frame.addEventListener('touchstart', function (e) { x0 = e.touches[0].clientX; }, { passive: true });
  frame.addEventListener('touchend', function (e) {
    if (x0 === null) return;
    var dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 40) go(at + (dx < 0 ? 1 : -1));
  });
})();
