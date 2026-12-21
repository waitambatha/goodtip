/* HQ > Landing pages: the preview, inside the admin (client, 21 Dec 2026:
   "a preview should be just within that admin ... when I want to see the
   whole page, a button opens it as an independent page").

   The page is fetched from the admin's own preview address and written into
   a sandboxed frame (srcdoc), so it never leaves the admin, its forms cannot
   send anything, and its links do not wander off. Two ways in:

   - [data-lpv-modal]: the full-screen viewer (Desktop / Tablet / Phone,
     Open page, Close). Opened by any [data-lpv-show] button, which carries
     data-lpv-src (preview address), data-lpv-title and data-lpv-url (the
     real address, for "Open page").
   - [data-lpv-live]: the editor's small live preview. It posts the editor's
     form to data-lpv-src as you type and redraws, keeping its place; it
     scrolls to the section being edited (window.gtLpv.focus(i)).

   Template: templates/admin/hub/hq/_landing_preview.html. */
(function () {
  'use strict';

  var SIZES = { desktop: 1280, tablet: 820, phone: 390 };

  function tame(frame) {
    // Links stay put: hash links scroll the preview, everything else is inert.
    var doc;
    try { doc = frame.contentDocument; } catch (e) { return; }
    if (!doc) return;
    doc.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a[href]');
      if (!a) return;
      e.preventDefault();
      var h = a.getAttribute('href') || '';
      if (h.charAt(0) === '#' && h.length > 1) {
        var t = doc.getElementById(decodeURIComponent(h.slice(1)));
        if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }, true);
    doc.addEventListener('submit', function (e) { e.preventDefault(); }, true);
  }

  function write(frame, html, keepScroll) {
    var y = 0;
    if (keepScroll) { try { y = frame.contentWindow.scrollY; } catch (e) {} }
    frame.onload = function () {
      tame(frame);
      if (y) { try { frame.contentWindow.scrollTo(0, y); } catch (e) {} }
      frame.dispatchEvent(new CustomEvent('lpv:drawn'));
    };
    frame.srcdoc = html;
  }

  function scrollTo(frame, i) {
    var doc;
    try { doc = frame.contentDocument; } catch (e) { return; }
    if (!doc) return;
    var el = i === 0 || i === '0' ? doc.querySelector('[data-lp-hero]') : doc.querySelector('[data-lp-i="' + i + '"]');
    if (!el) return;
    var top = el.getBoundingClientRect().top + frame.contentWindow.scrollY - 70;
    frame.contentWindow.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
  }

  /* ---- the full-screen viewer ---- */
  var modal = document.querySelector('[data-lpv-modal]');
  if (modal && modal.parentNode !== document.body) document.body.appendChild(modal);  // above the admin's bars
  var mFrame = modal && modal.querySelector('iframe');
  var mStage = modal && modal.querySelector('[data-lpv-stage]');
  var lastFocus = null;

  function size(name) {
    if (!modal) return;
    modal.querySelectorAll('[data-lpv-size]').forEach(function (b) { b.classList.toggle('is-on', b.getAttribute('data-lpv-size') === name); });
    mStage.setAttribute('data-size', name);
    mFrame.style.width = name === 'desktop' ? '100%' : SIZES[name] + 'px';
  }

  function openModal(opts) {
    if (!modal) return;
    lastFocus = document.activeElement;
    modal.querySelector('[data-lpv-title]').textContent = opts.title || 'Preview';
    var open = modal.querySelector('[data-lpv-open]');
    if (opts.url) { open.href = opts.url; open.hidden = false; } else open.hidden = true;
    modal.hidden = false;
    document.documentElement.classList.add('lpv-locked');
    modal.classList.add('is-loading');
    var done = function () { modal.classList.remove('is-loading'); };
    if (opts.html) { write(mFrame, opts.html, false); mFrame.addEventListener('lpv:drawn', done, { once: true }); }
    else fetch(opts.src, { credentials: 'same-origin' }).then(function (r) { return r.text(); }).then(function (h) {
      write(mFrame, h, false); mFrame.addEventListener('lpv:drawn', done, { once: true });
      if (opts.section != null) mFrame.addEventListener('lpv:drawn', function () { setTimeout(function () { scrollTo(mFrame, opts.section); }, 120); }, { once: true });
    });
    if (opts.html && opts.section != null) mFrame.addEventListener('lpv:drawn', function () { setTimeout(function () { scrollTo(mFrame, opts.section); }, 120); }, { once: true });
    modal.querySelector('[data-lpv-close]').focus();
  }
  function closeModal() {
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    document.documentElement.classList.remove('lpv-locked');
    mFrame.srcdoc = '';
    if (lastFocus) lastFocus.focus();
  }

  if (modal) {
    size('desktop');
    modal.querySelectorAll('[data-lpv-size]').forEach(function (b) { b.addEventListener('click', function () { size(b.getAttribute('data-lpv-size')); }); });
    modal.querySelector('[data-lpv-close]').addEventListener('click', closeModal);
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeModal(); });
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-lpv-show]');
    if (!b) return;
    e.preventDefault();
    if (b.hasAttribute('data-lpv-from-live') && live) {
      openModal({ html: live.html, title: b.getAttribute('data-lpv-title'), url: b.getAttribute('data-lpv-url'), section: live.section });
      return;
    }
    openModal({ src: b.getAttribute('data-lpv-src'), title: b.getAttribute('data-lpv-title'), url: b.getAttribute('data-lpv-url') });
  });

  /* ---- the editor's small live preview ---- */
  var box = document.querySelector('[data-lpv-live]');
  var live = null;
  if (box) {
    var frame = box.querySelector('iframe');
    var viewport = box.querySelector('[data-lpv-viewport]');
    var form = document.querySelector(box.getAttribute('data-lpv-form'));
    var state = box.querySelector('[data-lpv-state]');
    live = { html: '', section: null, mode: 'desktop' };
    var timer = null, busy = false, again = false;

    function fit() {
      var w = SIZES[live.mode] || 1280, avail = viewport.clientWidth, h = viewport.clientHeight;
      var k = Math.min(1, avail / w);
      frame.style.width = w + 'px';
      frame.style.height = (h / k) + 'px';
      frame.style.transform = 'scale(' + k + ')';
      viewport.setAttribute('data-mode', live.mode);
    }
    function draw() {
      if (busy) { again = true; return; }
      busy = true;
      box.classList.add('is-busy');
      if (state) state.textContent = 'Updating…';
      var data = new FormData(form);
      // Uploads are never sent: the preview keeps the stored picture.
      Array.from(data.keys()).forEach(function (k) {
        var v = data.getAll(k);
        if (v.some(function (x) { return x instanceof File; })) data.delete(k);
      });
      ['move', 'remove', 'add', 'then'].forEach(function (k) { data.delete(k); });
      fetch(box.getAttribute('data-lpv-src'), { method: 'POST', body: data, credentials: 'same-origin' })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function (h) {
          live.html = h;
          write(frame, h, true);
          if (state) state.textContent = 'Up to date';
        })
        .catch(function () { if (state) state.textContent = 'Could not draw the preview'; })
        .then(function () {
          busy = false; box.classList.remove('is-busy');
          if (again) { again = false; draw(); }
        });
    }
    function soon() { clearTimeout(timer); if (state) state.textContent = 'Changes waiting…'; timer = setTimeout(draw, 700); }

    form.addEventListener('input', soon);
    form.addEventListener('change', soon);
    box.querySelectorAll('[data-lpv-mode]').forEach(function (b) {
      b.addEventListener('click', function () {
        live.mode = b.getAttribute('data-lpv-mode');
        box.querySelectorAll('[data-lpv-mode]').forEach(function (x) { x.classList.toggle('is-on', x === b); });
        fit();
      });
    });
    window.addEventListener('resize', fit);
    if (window.ResizeObserver) new ResizeObserver(fit).observe(viewport);
    fit();
    draw();

    window.gtLpv = {
      focus: function (i) {
        live.section = i;
        if (frame.contentDocument && frame.contentDocument.body && frame.contentDocument.body.children.length) scrollTo(frame, i);
        else frame.addEventListener('lpv:drawn', function () { scrollTo(frame, i); }, { once: true });
      },
      redraw: draw
    };
  }
})();
