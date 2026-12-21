/* HQ > Landing pages: the preview, inside the admin's white sheet (client,
   21 Dec 2026: "that white section ... that is where I want the preview to
   be, and the preview should be the whole section ... and a phone preview";
   the real page opens separately, in a new tab).

   A viewer is [data-lpv]: a bar (Desktop / Tablet / Phone, Open in new tab)
   over a frame that fills the rest of its pane. The page is fetched from the
   admin's own preview address and written into a sandboxed frame (srcdoc):
   it never leaves the admin, its forms cannot send, its links stay put.

   window.gtLpv.show(viewer, {src, title, url}) draws a saved page (the list).
   A viewer with data-lpv-form posts that form instead, so it shows unsaved
   words (the editor); it redraws as you type while it is on screen.
   Template: templates/admin/hub/hq/_landing_preview.html. */
(function () {
  'use strict';

  var SIZES = { desktop: 0, tablet: 820, phone: 390 };

  function tame(frame) {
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

  function scrollToSection(frame, i) {
    var doc;
    try { doc = frame.contentDocument; } catch (e) { return; }
    if (!doc || i == null || i === '') return;
    var el = String(i) === '0' ? doc.querySelector('[data-lp-hero]') : doc.querySelector('[data-lp-i="' + i + '"]');
    if (!el) return;
    var top = el.getBoundingClientRect().top + frame.contentWindow.scrollY - 70;
    frame.contentWindow.scrollTo({ top: Math.max(0, top), behavior: 'auto' });
  }

  function Viewer(el) {
    var self = this;
    this.el = el;
    this.frame = el.querySelector('iframe');
    this.stage = el.querySelector('[data-lpv-stage]');
    this.state = el.querySelector('[data-lpv-state]');
    this.form = el.getAttribute('data-lpv-form') ? document.querySelector(el.getAttribute('data-lpv-form')) : null;
    this.src = el.getAttribute('data-lpv-src') || '';
    this.stale = true;
    this.section = null;
    el.querySelectorAll('[data-lpv-size]').forEach(function (b) {
      b.addEventListener('click', function () { self.size(b.getAttribute('data-lpv-size')); });
    });
    this.size('desktop');
    if (this.form) {
      var timer = null;
      var poke = function () {
        self.stale = true;
        if (!self.visible()) return;
        clearTimeout(timer);
        self.say('Changes waiting…');
        timer = setTimeout(function () { self.draw(true); }, 700);
      };
      this.form.addEventListener('input', poke);
      this.form.addEventListener('change', poke);
    }
  }
  Viewer.prototype.visible = function () { return this.el.offsetParent !== null; };
  Viewer.prototype.say = function (t) { if (this.state) this.state.textContent = t; };
  Viewer.prototype.size = function (name) {
    this.el.querySelectorAll('[data-lpv-size]').forEach(function (b) { b.classList.toggle('is-on', b.getAttribute('data-lpv-size') === name); });
    this.stage.setAttribute('data-size', name);
    this.frame.style.width = SIZES[name] ? SIZES[name] + 'px' : '100%';
  };
  Viewer.prototype.write = function (html, keepScroll) {
    var frame = this.frame, self = this, y = 0;
    if (keepScroll) { try { y = frame.contentWindow.scrollY; } catch (e) {} }
    frame.onload = function () {
      tame(frame);
      if (y) { try { frame.contentWindow.scrollTo(0, y); } catch (e) {} }
      else if (self.section != null) scrollToSection(frame, self.section);
      self.el.classList.remove('is-busy');
    };
    frame.srcdoc = html;
  };
  Viewer.prototype.draw = function (keepScroll) {
    var self = this, req;
    if (this.busy) { this.again = keepScroll; return; }
    this.busy = true;
    this.el.classList.add('is-busy');
    this.say('Drawing…');
    if (this.form) {
      var data = new FormData(this.form);
      Array.from(data.keys()).forEach(function (k) {
        if (data.getAll(k).some(function (x) { return x instanceof File; })) data.delete(k);
      });
      ['move', 'remove', 'add', 'then'].forEach(function (k) { data.delete(k); });
      req = fetch(this.src, { method: 'POST', body: data, credentials: 'same-origin' });
    } else {
      req = fetch(this.src, { credentials: 'same-origin' });
    }
    req.then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (h) { self.stale = false; self.write(h, keepScroll); self.say(self.form ? 'Showing your unsaved changes' : 'As it is saved'); })
      .catch(function () { self.el.classList.remove('is-busy'); self.say('The preview could not be drawn'); })
      .then(function () {
        self.busy = false;
        if (self.again !== undefined) { var k = self.again; self.again = undefined; self.draw(k); }
      });
  };
  /* Called when its tab opens: draw if anything changed, and jump to the
     section that was being edited. */
  Viewer.prototype.opened = function (section) {
    if (section != null) this.section = section;
    if (this.stale) this.draw(false);
    else if (section != null) scrollToSection(this.frame, section);
  };
  Viewer.prototype.show = function (opts) {
    this.src = opts.src;
    var t = this.el.querySelector('[data-lpv-title]');
    if (t) t.textContent = opts.title || '';
    var o = this.el.querySelector('[data-lpv-open]');
    if (o && opts.url) o.href = opts.url;
    this.section = null;
    this.frame.srcdoc = '';
    this.draw(false);
  };

  var viewers = [];
  document.querySelectorAll('[data-lpv]').forEach(function (el) { var v = new Viewer(el); el.gtLpv = v; viewers.push(v); });
  window.gtLpv = { get: function (el) { return el && el.gtLpv; }, all: viewers };
})();
