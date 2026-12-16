/* How it works with screens instead of clips (client, 16 Dec 2026).

   The card still grows and spins open into the wide panel (gt-how.js). The
   right two thirds now show real screens from the app, one after another, and
   the left third explains whichever screen is up. gt-how.js already drives a
   non-video panel through [data-demo]: each segment arrives here as hw:play
   with the screen's name and how long it stays. */
(function () {
  'use strict';
  [].forEach.call(document.querySelectorAll('.hw-shots[data-demo]'), function (box) {
    var panel = box.closest('.hw-panel');
    var shots = [].slice.call(box.querySelectorAll('.hw-shot'));
    var t = panel && panel.querySelector('.hw-ex-t');
    var x = panel && panel.querySelector('.hw-ex');
    function show(name) {
      var hit = shots.filter(function (s) { return s.getAttribute('data-step') === name; })[0] || shots[0];
      shots.forEach(function (s) { s.classList.toggle('on', s === hit); });
      var img = hit.querySelector('img'); if (img) img.loading = 'eager';
      var nx = shots[shots.indexOf(hit) + 1]; if (nx) nx.querySelector('img').loading = 'eager';
      if (t) t.innerHTML = hit.getAttribute('data-t');
      if (x) x.innerHTML = hit.getAttribute('data-x');
    }
    box.addEventListener('hw:play', function (e) { show(e.detail && e.detail.step); });
    box.addEventListener('hw:stop', function () { show(shots[0].getAttribute('data-step')); });
  });
})();
