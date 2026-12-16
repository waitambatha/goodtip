/* The gradient look ("Meet Good Tip", Dec 2026). Two jobs, home page only:

   1. The menu bar takes the colour of the section under it: a deep version
      of the pink-to-sky gradient over the pink sections, of the sky-to-lime
      gradient over the green ones, and deep green over the light ones.

   2. The hero plays a loop. Full gradient for 10 s so the words can be read;
      then the words slide right and the photos and clips open on the left
      (8 s); then they swap sides (8 s); then back to the full gradient.
      Wide screens only: on a phone the hero stays as it is. ?motion=0 (the
      site's opt-out) holds it on the full gradient. */
(function () {
  'use strict';
  var body = document.body;
  if (!body.classList.contains('look-meet')) return;

  /* ---- 1. menu bar -------------------------------------------------- */
  var nav = document.querySelector('.nav');
  var GROUNDS = [
    ['dusk', '.hero, .hw, .image-band.wm, .prz, .founding-pro, .wall-stage'],
    ['pitch', '.board-band, .cpx, .tmw-band, .footer'],
    ['contact', '.section.on-dark'],
  ];
  function groundAt(y) {
    var el = document.elementFromPoint(window.innerWidth / 2, y);
    while (el && el !== body) {
      for (var i = 0; i < GROUNDS.length; i++) {
        if (el.matches && el.matches(GROUNDS[i][1])) return GROUNDS[i][0];
      }
      el = el.parentElement;
    }
    return 'light';
  }
  var ticking = false;
  function paint() {
    ticking = false;
    if (!nav) return;
    var y = nav.getBoundingClientRect().bottom + 2;
    // Look through the bar itself, and through the sport loader while it
    // still covers the page: otherwise the first reading sees the loader,
    // calls it "light", and the bar flashes the wrong colour before the hero.
    var ld = document.getElementById('loader');
    nav.style.pointerEvents = 'none';
    if (ld) ld.style.pointerEvents = 'none';
    var g = groundAt(y);
    nav.style.pointerEvents = '';
    if (ld) ld.style.pointerEvents = '';
    if (nav.dataset.mtGround !== g) nav.dataset.mtGround = g;
  }
  function onScroll() { if (!ticking) { ticking = true; requestAnimationFrame(paint); } }
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  // The sport loader covers the page at first, so the first reading would see
  // it rather than the hero: read again as it leaves.
  paint();
  window.addEventListener('load', onScroll);
  [600, 1500, 3000, 5000].forEach(function (ms) { setTimeout(onScroll, ms); });

  /* ---- 2. hero: one screen, then the loop -------------------------- */
  var hero = document.querySelector('.hero[data-hero]');
  var copy = hero && hero.querySelector('.mt-copy');
  if (!hero || !copy) return;
  var wide = window.matchMedia('(min-width: 1000px)');

  // The hero fills the screen under the menu bar, and everything it says, from
  // "Good Tip, Mate." to the scoreboard, fits inside it: if the words need
  // more room than the screen has, they are scaled down to fit rather than
  // pushed below the fold.
  function fit() {
    if (nav) document.documentElement.style.setProperty('--mt-nav', nav.offsetHeight + 'px');
    if (!wide.matches) { copy.style.removeProperty('--mt-fit'); return; }
    var room = hero.clientHeight - 32;
    var need = copy.offsetHeight;          // layout size, unaffected by the scale
    copy.style.setProperty('--mt-fit', Math.min(1, room / need).toFixed(3));
  }
  fit();
  window.addEventListener('load', fit);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit);
  var rs;
  window.addEventListener('resize', function () { clearTimeout(rs); rs = setTimeout(fit, 120); });
  // The typed lines grow as they are typed; keep the fit honest meanwhile.
  if (window.ResizeObserver) new ResizeObserver(fit).observe(copy);

  if (!document.documentElement.classList.contains('gt-motion')) return;

  var STEPS = [
    ['', 10000],               // the full gradient, time to read
    ['mt-media-left', 8000],   // photos left, words right
    ['mt-media-right', 8000],  // swap
  ];
  var step = 0, timer = null;

  function show(cls) {
    // Words fade out, the layout changes under them, they slide back in.
    copy.classList.add('mt-out');
    setTimeout(function () {
      var wasRight = hero.classList.contains('mt-media-right');
      var bg = hero.querySelector('.hero-bg');
      if (cls === 'mt-media-left' && bg) {
        // Park the hidden panel on the left edge without animating, so it
        // wipes in from the left rather than sweeping across from the right.
        bg.style.transition = 'none';
        hero.classList.remove('mt-exit-right');
        void bg.offsetWidth;
        bg.style.transition = '';
      }
      hero.classList.remove('mt-media-left', 'mt-media-right');
      if (!cls && wasRight) hero.classList.add('mt-exit-right');   // leave by the right edge
      if (cls) hero.classList.add(cls);
      fit();
      requestAnimationFrame(function () { copy.classList.remove('mt-out'); });
    }, 420);
  }

  function next() {
    step = (step + 1) % STEPS.length;
    show(STEPS[step][0]);
    timer = setTimeout(next, STEPS[step][1]);
  }

  function start() {
    clearTimeout(timer);
    hero.classList.remove('mt-media-left', 'mt-media-right');
    step = 0;
    fit();
    if (!wide.matches) return;
    timer = setTimeout(next, STEPS[0][1]);
  }

  // Start once the typed-in hero has finished arriving (gt-hero.js fires
  // gt:typed), so the loop never cuts across the first impression; the first
  // 10 seconds then count from there.
  var started = false;
  function startOnce() { if (!started) { started = true; start(); } }
  if (hero.dataset.typed) startOnce();
  hero.addEventListener('gt:typed', startOnce);
  setTimeout(startOnce, 25000);   // in case the typing never runs
  if (wide.addEventListener) wide.addEventListener('change', start);
})();
