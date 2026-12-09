/* Landing pages: the GA4 events from Ian's brief (cta_click, faq_open), the
   sticky join bar on phones, the table-of-contents highlight on guides, and
   the ultimate guide's PDF form, which answers on the same page. */
(function () {
  'use strict';
  function track(name, params) {
    if (typeof window.gtag === 'function') window.gtag('event', name, params || {});
  }
  var root = document.querySelector('[data-keyword]');
  var keyword = root ? root.getAttribute('data-keyword') : '';

  /* cta_click: position is hero, mid, sticky or closing. */
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('[data-cta]');
    if (!a) return;
    track('cta_click', { position: a.getAttribute('data-cta'), page_path: location.pathname, primary_keyword: keyword });
  });

  /* faq_open, once per question per visit; aria-expanded follows the details. */
  var seen = {};
  document.querySelectorAll('.lp-faq details').forEach(function (d) {
    var s = d.querySelector('summary');
    d.addEventListener('toggle', function () {
      if (s) s.setAttribute('aria-expanded', d.open ? 'true' : 'false');
      var q = s ? s.textContent.trim() : '';
      if (d.open && q && !seen[q]) { seen[q] = 1; track('faq_open', { question: q, page_path: location.pathname }); }
    });
  });

  /* Sticky join bar: appears once the hero has scrolled away, phones only
     (the CSS hides it above 760px), and steps aside for the closing band. */
  var bar = document.querySelector('[data-lp-sticky]');
  var hero = document.querySelector('[data-lp-hero]');
  var close = document.querySelector('.lp-close');
  if (bar && hero && 'IntersectionObserver' in window) {
    var past = false, atEnd = false;
    var paint = function () { bar.classList.toggle('on', past && !atEnd); bar.setAttribute('aria-hidden', past && !atEnd ? 'false' : 'true'); };
    new IntersectionObserver(function (es) {
      es.forEach(function (en) { past = !en.isIntersecting && en.boundingClientRect.top < 0; });
      paint();
    }).observe(hero);
    if (close) new IntersectionObserver(function (es) {
      es.forEach(function (en) { atEnd = en.isIntersecting; });
      paint();
    }).observe(close);
  }

  /* Guide table of contents: mark the section being read. */
  var toc = document.querySelectorAll('.lp-toc a[href^="#"]');
  if (toc.length && 'IntersectionObserver' in window) {
    var links = {};
    toc.forEach(function (a) { links[a.getAttribute('href').slice(1)] = a; });
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (en) {
        if (!en.isIntersecting) return;
        toc.forEach(function (a) { a.classList.remove('on'); a.removeAttribute('aria-current'); });
        var a = links[en.target.id];
        if (a) { a.classList.add('on'); a.setAttribute('aria-current', 'true'); }
      });
    }, { rootMargin: '-20% 0px -70% 0px' });
    Object.keys(links).forEach(function (id) { var el = document.getElementById(id); if (el) io.observe(el); });
  }

  /* The PDF form: email in, link out, no page change. */
  document.querySelectorAll('form[data-lp-pdf]').forEach(function (form) {
    var err = form.querySelector('[data-lp-pdf-error]');
    var wrap = form.parentNode;
    var done = wrap.querySelector('[data-lp-pdf-done]');
    var link = wrap.querySelector('[data-lp-pdf-link]');
    var btn = form.querySelector('button[type=submit]');
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var email = form.querySelector('input[name=email]');
      if (!email.value.trim() || !email.checkValidity()) {
        err.textContent = "That email address doesn't look right."; err.hidden = false; email.focus(); return;
      }
      err.hidden = true; btn.disabled = true;
      var body = new FormData(form);
      var utm = typeof window.gtUtm === 'function' ? window.gtUtm() : {};
      Object.keys(utm || {}).forEach(function (k) { body.append(k, utm[k]); });
      fetch(form.action, { method: 'POST', body: body, credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
        .then(function (r) { return r.json().catch(function () { return { ok: false }; }); })
        .then(function (j) {
          btn.disabled = false;
          if (!j.ok) { err.textContent = j.error || 'Something went wrong. Please try again.'; err.hidden = false; return; }
          track('pdf_request', { page_path: location.pathname, primary_keyword: keyword });
          form.hidden = true; done.hidden = false;
          if (j.url) { link.href = j.url; link.setAttribute('download', ''); link.focus(); }
          else { link.parentNode.textContent = "Thanks. We'll email the guide to you as soon as it's ready."; }
        })
        .catch(function () { btn.disabled = false; err.textContent = 'No connection. Please try again.'; err.hidden = false; });
    });
  });
})();
