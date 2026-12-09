/* GoodTip shared UI enhancements
   - "ddx" elegant dropdowns: progressively replaces native <select> elements
     (skips any select marked data-native) while keeping the native element as
     the source of truth, so existing change-listeners and form posts keep working.
   Image rotation lives in gt-scenes.js. */
(function () {
  'use strict';

  /* ---------------- elegant dropdowns ---------------- */
  function closeAll(except) {
    document.querySelectorAll('.ddx.open').forEach(function (d) {
      if (d === except) return;
      d.classList.remove('open');
      /* Each dropdown owns the viewport placement of its own menu, so it is
         told to undo it rather than reached into from here. */
      d.dispatchEvent(new CustomEvent('gt:ddxclose'));
    });
  }

  function enhanceSelect(sel) {
    if (sel.dataset.ddx || sel.hasAttribute('data-native') || sel.multiple) return;
    sel.dataset.ddx = '1';

    /* Tell the floating-label field it no longer holds a native select. The
       label is positioned over the control and floats up when the select has
       focus or a value — neither of which happens any more, because the select
       is now a hidden 1px element and the visible control is a button beside
       it. Without this the label sits on top of the button's text. */
    var field = sel.closest('.field');
    if (field) field.classList.add('has-ddx');

    var dd = document.createElement('div');
    dd.className = 'ddx';
    sel.parentNode.insertBefore(dd, sel);
    dd.appendChild(sel);

    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ddx-btn';
    btn.setAttribute('aria-haspopup', 'listbox');
    btn.innerHTML = '<span class="ddx-val"></span>' +
      '<svg class="ddx-chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    var menu = document.createElement('div');
    menu.className = 'ddx-menu';
    menu.setAttribute('role', 'listbox');
    dd.appendChild(btn);
    dd.appendChild(menu);

    var val = btn.querySelector('.ddx-val');

    function label() {
      var o = sel.options[sel.selectedIndex];
      var txt = o ? o.textContent.trim() : '';
      val.textContent = txt;
      val.classList.toggle('is-placeholder', !sel.value);
    }

    /* menu is rebuilt on every open so dynamically hidden/disabled options
       (e.g. the Good List sub-category filter) always render correctly */
    function build() {
      menu.innerHTML = '';
      [].slice.call(sel.options).forEach(function (o) {
        if (o.hidden || o.disabled) return;
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'ddx-opt' + (o.index === sel.selectedIndex ? ' on' : '');
        b.setAttribute('role', 'option');
        b.textContent = o.textContent.trim();
        b.addEventListener('click', function () {
          dd.classList.remove('open');
          dd.dispatchEvent(new CustomEvent('gt:ddxclose'));
          if (sel.selectedIndex !== o.index) {
            sel.selectedIndex = o.index;
            label();
            sel.dispatchEvent(new Event('change', { bubbles: true }));
          }
        });
        menu.appendChild(b);
      });
    }

    /* ---- THE MENU HAS TO ESCAPE ITS CONTAINER ---------------------------
       The leaderboard's competition bar is `overflow-x: auto` so the row of
       chips can scroll sideways on one line. That makes it a clipping box, and
       the menu — an absolutely positioned child of the control inside it — was
       cut off at the bar's own height: three options showing as a sliver, the
       rest unreachable, and the bar stretched by whatever did fit.

       So when an ancestor clips, the open menu switches to `position: fixed`
       and is measured against the button in viewport coordinates. Fixed is
       relative to the viewport UNLESS an ancestor is transformed, in which case
       it is relative to that ancestor and this would place it wrongly — so a
       transformed ancestor keeps the ordinary absolute menu, which is correct
       there because a transformed box is not a clipping one.

       The menu stays where it is in the DOM either way. Portalling it to
       <body> would place it above everything just as well and would silently
       drop every scoped rule that styles it — .contact-shell's dark menu, the
       dashboard picker's larger one — which is a worse bug than the one being
       fixed. */
    function ancestors() {
      var out = [], n = dd.parentNode;
      while (n && n.nodeType === 1 && n !== document.body) { out.push(n); n = n.parentNode; }
      return out;
    }
    function needsFixed() {
      var clipped = false;
      return ancestors().every(function (n) {
        var cs = getComputedStyle(n);
        if (cs.transform !== 'none' || cs.perspective !== 'none' ||
            (cs.filter && cs.filter !== 'none')) return false;
        /* A [data-form-shell] is not transformed yet at the moment a click
           both opens it (gt-formfocus.js) and opens a menu inside it (this
           file) — that lands a setTimeout later. place() measures the button
           in viewport coordinates, which is only correct while fixed really
           is relative to the viewport; the instant the shell's centring
           transform lands, fixed becomes relative to the shell instead, and
           those same pixels are reinterpreted against the shell's box and
           land nowhere near it — clipped away by the shell's own overflow.
           There is no repositioning that survives that switch, so a menu
           inside a form shell never escapes to fixed, transformed yet or
           not; the shell is spacious enough that its own overflow:auto is
           the fallback, not a clipping strip like the one this is for. */
        if (n.hasAttribute('data-form-shell')) return false;
        if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') clipped = true;
        return true;
      }) && clipped;
    }

    function place() {
      if (!menu.classList.contains('is-fixed')) return;
      var r = btn.getBoundingClientRect();
      var gap = 8, edge = 10;
      var below = window.innerHeight - r.bottom - gap - edge;
      var above = r.top - gap - edge;
      var up = below < 180 && above > below;
      /* A menu may be roomier than its button (--ddx-min-w, --ddx-max-h —
         the public forms set them, client 6 Oct 2026: "the dropdown looks
         squeezed"), never wider than the window. */
      var ms = getComputedStyle(menu);
      var minW = parseFloat(ms.getPropertyValue('--ddx-min-w')) || 0;
      var maxH = parseFloat(ms.getPropertyValue('--ddx-max-h')) || 300;
      var w = Math.min(Math.max(r.width, minW), window.innerWidth - edge * 2);
      menu.style.width = w + 'px';
      menu.style.left = Math.max(edge, Math.min(r.left, window.innerWidth - w - edge)) + 'px';
      menu.style.maxHeight = Math.max(140, Math.min(maxH, up ? above : below)) + 'px';
      if (up) {
        menu.style.top = 'auto';
        menu.style.bottom = (window.innerHeight - r.top + gap) + 'px';
      } else {
        menu.style.bottom = 'auto';
        menu.style.top = (r.bottom + gap) + 'px';
      }
    }
    /* The menu fades out rather than vanishing, so the placement is held for
       the length of that fade — dropped the instant it closed, the menu would
       snap back into the flow of a clipping box and finish its fade there. */
    var unplaceT = null;
    function unplace() {
      if (unplaceT) clearTimeout(unplaceT);
      unplaceT = setTimeout(function () {
        unplaceT = null;
        if (dd.classList.contains('open')) return;
        menu.classList.remove('is-fixed');
        menu.style.cssText = '';
      }, 220);
    }
    /* Capture phase: the bar the control sits in scrolls too, and a scroll
       inside it does not bubble. */
    window.addEventListener('scroll', function () {
      if (dd.classList.contains('open')) place();
    }, true);
    window.addEventListener('resize', function () {
      if (dd.classList.contains('open')) place();
    });
    dd.addEventListener('gt:ddxclose', unplace);

    /* On a phone the form stays in the page, so a menu opened low on the
       screen brings itself into view, every option within a thumb's reach.
       After the open transition: mid-way the menu is still 8px high of home. */
    function reveal() {
      setTimeout(function () {
        if (dd.classList.contains('open')) menu.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      }, 190);
    }

    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (sel.disabled) return;
      closeAll(dd);
      if (!dd.classList.contains('open')) build();
      dd.classList.toggle('open');
      if (dd.classList.contains('open')) {
        if (unplaceT) { clearTimeout(unplaceT); unplaceT = null; }
        if (needsFixed()) { menu.classList.add('is-fixed'); place(); }
        else if (window.matchMedia('(max-width: 760px)').matches) reveal();
      } else {
        unplace();
      }
    });
    btn.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { dd.classList.remove('open'); unplace(); }
    });
    sel.addEventListener('change', label);
    label();

    function syncDisabled() { btn.classList.toggle('is-disabled', sel.disabled); }
    new MutationObserver(syncDisabled).observe(sel, { attributes: true, attributeFilter: ['disabled'] });
    syncDisabled();
  }

  document.addEventListener('click', function () { closeAll(null); });

  function init() {
    /* The public contact form was missing from this list, so its "I'm
       interested in…" field was the one raw native select left on the site —
       an OS-drawn popup in the middle of a designed dark panel. The waiting
       list's two optional fields (client, 27 Sep 2026: "the drop down on the
       form needs to be enhanced") were the same gap on a light card, which is
       why .tmw-card is here rather than folded into .mini-form. */
    document.querySelectorAll(
      '.app-main select, .admin-main select, .gl-filterbar select, ' +
      '.mini-form select, .contact-shell select, .tmw-card select'
    ).forEach(enhanceSelect);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  /* AND AGAIN AFTER ANYTHING htmx BRINGS IN. Members and Charities swap the
     whole panel when a card is pressed, so Team management's role pickers
     arrive after this ran once — they were left as raw OS dropdowns sitting in
     the middle of a designed board. `enhanceSelect` marks what it has already
     done (data-ddx), so re-running over the page is a no-op for everything
     that was here before the swap. */
  document.body && document.body.addEventListener('htmx:afterSettle', init);
})();

/* Nav "Manage" dropdown. Click to open, click-away / Escape to close. */
(function () {
  'use strict';
  document.querySelectorAll('[data-anmenu]').forEach(function (menu) {
    var btn = menu.querySelector('.an-menu-btn');
    var panel = menu.querySelector('.an-menu-panel');
    if (!btn || !panel) return;

    function close() {
      panel.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
    }
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      var wasHidden = panel.hidden;
      panel.hidden = !wasHidden;
      btn.setAttribute('aria-expanded', String(wasHidden));
      // Re-measure this panel's scroll lists now that they're actually
      // visible — see the gt:rescan listener in gt-lists.js for why.
      if (wasHidden) {
        document.dispatchEvent(new CustomEvent('gt:rescan', { detail: panel }));
      }
    });
    document.addEventListener('click', function (e) {
      if (!menu.contains(e.target)) close();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') close();
    });
  });
})();

/* Switch-organisation filter — only rendered once an account has more than a
   handful of orgs (see .an-ctx-filter-wrap in app_base.html). Everything is
   already in the DOM, so this is a plain text match, no fetch. */
(function () {
  'use strict';
  document.querySelectorAll('[data-anctx-filter]').forEach(function (input) {
    var list = input.closest('.an-ctx').querySelector('[data-anctx-list]');
    if (!list) return;
    var rows = Array.prototype.slice.call(list.querySelectorAll('[data-anctx-row-form]'));
    input.addEventListener('input', function () {
      var q = input.value.trim().toLowerCase();
      rows.forEach(function (form) {
        var name = form.querySelector('.mi-txt b').textContent.toLowerCase();
        form.hidden = q.length > 0 && name.indexOf(q) === -1;
      });
    });
    input.addEventListener('click', function (e) { e.stopPropagation(); });
  });
})();

/* Hover (or focus, for keyboard use) an organisation row in the nav switcher
   to preview ITS groups beside it, without first switching into it. Every
   org's groups block is already in the DOM (app_base.html, data-org-groups)
   — this only ever toggles which one is hidden, no fetch, so the preview is
   instant. Each block's own forms already point at that org's switch_org /
   switch_group, so clicking a group works whichever org's block is showing. */
(function () {
  'use strict';
  document.querySelectorAll('.an-ctx').forEach(function (menu) {
    var groupsCol = menu.querySelector('[data-anctx-groups-col]');
    if (!groupsCol) return;
    var blocks = groupsCol.querySelectorAll('[data-org-groups]');
    var timer = null;

    function show(orgId) {
      var matched = null;
      blocks.forEach(function (b) {
        var on = b.getAttribute('data-org-groups') === orgId;
        b.hidden = !on;
        if (on) matched = b;
      });
      // The block just un-hidden was measured at 0 height while hidden (see
      // the gt:rescan listener in gt-lists.js) — it needs a fresh look now.
      if (matched) document.dispatchEvent(new CustomEvent('gt:rescan', { detail: matched }));
    }

    menu.querySelectorAll('[data-anctx-org-row]').forEach(function (row) {
      var orgId = row.getAttribute('data-org-id');
      function preview() {
        clearTimeout(timer);
        timer = setTimeout(function () { show(orgId); }, 80);
      }
      row.addEventListener('mouseenter', preview);
      row.addEventListener('focus', preview);
    });
  });
})();

/* Recap conversation starters.
 *
 * A starter is a suggestion, not a message. Tapping one drops the line into
 * that member's own reply box and puts the cursor at the end of it, so the
 * thing that lands on the Wall is something they chose to send and could
 * edit first. Nothing here posts, and nothing on the Wall is ever written in
 * a member's voice.
 *
 * Delegated from the document so it survives an htmx swap of the feed.
 */
(function () {
  'use strict';
  document.addEventListener('click', function (e) {
    var chip = e.target.closest('[data-recap-starter]');
    if (!chip) return;
    var card = document.getElementById('post-' + chip.dataset.post);
    var box = card && card.querySelector('.gpt-replybox textarea');
    if (!box) return;
    box.value = chip.textContent.trim();
    box.focus();
    box.setSelectionRange(box.value.length, box.value.length);
    /* the reply box grows with its content (data-grow) */
    box.dispatchEvent(new Event('input', { bubbles: true }));
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  });
})();

/* ---------------------------------------------------------------------------
 * CARRY: AN ORGANISATION AND THE GROUPS INSIDE IT
 *
 * partials/_carry_rooms.html renders each organisation as one master checkbox
 * over a disclosure of its rooms. The master carries no `name` — the rooms are
 * what post — so this is the whole of the connection between them:
 *
 *   master toggled   → every room in that organisation follows it
 *   a room toggled   → the master shows all / none / some
 *
 * "Some" is the indeterminate state rather than a third class, because that is
 * what the property is for and it is what a screen reader announces as "mixed".
 *
 * Delegated from the document, and it has to be: this markup is injected into
 * the confirm sheet with innerHTML after a fetch, so nothing bound at load
 * would ever see it. The same handler serves the standalone review page, where
 * the markup is there from the start.
 * ------------------------------------------------------------------------- */
(function () {
  'use strict';

  function children(org) {
    return Array.prototype.slice.call(org.querySelectorAll('[data-cs-child]'));
  }

  function paintMaster(org) {
    var master = org.querySelector('[data-cs-master]');
    if (!master) return;
    var kids = children(org);
    if (!kids.length) return;
    var on = kids.filter(function (k) { return k.checked; }).length;
    master.checked = on === kids.length;
    master.indeterminate = on > 0 && on < kids.length;
    /* The card dims when nothing under it is going anywhere, so "off" reads
       as a state of the organisation rather than only of a small box. */
    org.classList.toggle('is-off', on === 0);
  }

  document.addEventListener('change', function (e) {
    var box = e.target;
    if (!box || box.type !== 'checkbox') return;
    var org = box.closest ? box.closest('[data-cs-org]') : null;
    if (!org) return;

    if (box.hasAttribute('data-cs-master')) {
      /* Clicking a mixed master means "all of it" — the alternative is a
         control whose next state you cannot predict from looking at it. */
      var want = box.indeterminate ? true : box.checked;
      box.indeterminate = false;
      box.checked = want;
      children(org).forEach(function (k) { k.checked = want; });
      org.classList.toggle('is-off', !want);
    } else if (box.hasAttribute('data-cs-child')) {
      paintMaster(org);
    }
  });

  /* Every organisation on screen starts consistent, including ones that
     arrive later inside the sheet. */
  function paintAll(root) {
    (root || document).querySelectorAll('[data-cs-org]').forEach(paintMaster);
  }
  document.addEventListener('DOMContentLoaded', function () { paintAll(); });
  document.body && paintAll();
  document.addEventListener('gt:carry-rendered', function () { paintAll(); });
})();

/* ---------------------------------------------------------------------------
 * THE CARD STRIP THAT SWITCHES A PANEL
 *
 * Members and Charities are a row of cards over one box: pressing a card swaps
 * the box (hx-target=".ppanel") rather than reloading the screen, so the
 * sheet's loader never plays for a change to one region of a page already on
 * screen — "it should not be the whole page loading when it's an action where
 * we have a loading loader".
 *
 * htmx swaps the panel; it cannot know which card should now look pressed,
 * because the response is the panel and the panel does not know what pointed at
 * it. That is this. Read off the anchor, set before the request, so the card
 * lights the moment it is pressed rather than when the bytes land.
 * ------------------------------------------------------------------------- */
(function () {
  'use strict';

  document.addEventListener('click', function (e) {
    var card = e.target.closest && e.target.closest('[data-panel-link]');
    if (!card) return;
    var strip = card.closest('.pcards');
    if (!strip) return;
    strip.querySelectorAll('.pcard').forEach(function (c) {
      c.classList.toggle('on', c === card);
    });
  });

  /* The panel being fetched is the one that dims — htmx puts .htmx-request on
     the element that MADE the request, which is a card, so without this the
     card would flicker and the box it is fetching would sit still. */
  document.body.addEventListener('htmx:beforeRequest', function (e) {
    var t = e.detail && e.detail.elt;
    if (!t || !t.closest || !t.closest('[data-panel-link]')) return;
    var panel = document.querySelector('.ppanel');
    if (panel) panel.classList.add('is-swapping');
  });
  document.body.addEventListener('htmx:afterSwap', function () {
    var panel = document.querySelector('.ppanel');
    if (panel) panel.classList.remove('is-swapping');
  });
})();

/* ---------------------------------------------------------------------------
 * COMPETITION CHIPS ON A PHONE (16 Nov 2026). On a phone the ladder, stats,
 * leaderboard and My Tips competition list is one sideways row, and nothing
 * said there was more: the fifth chip sat cut off at the edge. The chosen one
 * is brought into view, and the row is marked while more lies past either
 * edge so the CSS can fade that side.
 * ------------------------------------------------------------------------- */
(function () {
  'use strict';
  function mark(list) {
    var more = list.scrollWidth - list.clientWidth > 4;
    list.classList.toggle('more-right', more && list.scrollLeft + list.clientWidth < list.scrollWidth - 4);
    list.classList.toggle('more-left', more && list.scrollLeft > 4);
  }
  function wire(root) {
    (root || document).querySelectorAll('.tk-side-menu .ds-list, .mc-subsheet .pnav-opts, .mc-subsheet .pcards').forEach(function (list) {
      var on = list.querySelector('.ds-row.on, .pnav-opt.on, .pcard.on');
      if (on && list.scrollWidth > list.clientWidth) {
        var item = on.parentElement === list ? on : on.parentElement;
        list.scrollLeft = item.offsetLeft - list.offsetLeft - (list.clientWidth - item.offsetWidth) / 2;
      }
      mark(list);
      if (!list.dataset.chipsWired) {
        list.dataset.chipsWired = '1';
        list.addEventListener('scroll', function () { mark(list); }, { passive: true });
      }
    });
  }
  document.addEventListener('DOMContentLoaded', function () { wire(); });
  document.addEventListener('htmx:afterSettle', function (e) { wire(e.target); });
  window.addEventListener('resize', function () { wire(); });
})();


/* The top bar's real height as --nav-h (17 Nov 2026), so the page frame can
   reach exactly to the bottom of the screen on every device. */
(function () {
  'use strict';
  function set() {
    var nav = document.querySelector('.app-nav');
    if (nav) {
      document.documentElement.style.setProperty('--nav-h', nav.offsetHeight + 'px');
      /* Messages and the Wall size their panes from --gt-navh. */
      if (document.body) document.body.style.setProperty('--gt-navh', nav.offsetHeight + 'px');
    }
  }
  set();
  document.addEventListener('DOMContentLoaded', set);
  window.addEventListener('resize', set);
})();

/* Phone menu: mark the link for the page you are on (longest matching path,
   so /leagues/5/ladder/ beats /leagues/5/). */
(function () {
  'use strict';
  var box = document.querySelector('[data-sheet-links]');
  if (!box) return;
  var here = location.pathname, best = null, bestLen = 0;
  box.querySelectorAll('a[href]').forEach(function (a) {
    var p = new URL(a.href, location.href).pathname;
    if ((here === p || here.indexOf(p.replace(/\/?$/, '/')) === 0) && p.length > bestLen) { best = a; bestLen = p.length; }
  });
  if (best) best.setAttribute('aria-current', 'page');
})();

/* THE REAL VISIBLE HEIGHT (client, 20 Nov 2026, on an Android phone: "when I
   scroll down there's a whole green void at the bottom ... when I start
   chatting the void again comes"). 100dvh is what the browser *thinks* the
   screen is; with the address bar sliding and the keyboard open, a real
   phone disagrees, and the framed pages ended short of the screen or floated
   above the keyboard. --app-h is the height actually on screen, from the
   visual viewport, kept current as the bar and the keyboard come and go.
   The framed pages size themselves from it, and the page behind the frame
   is pinned at the top so it can never be dragged past the frame. */
(function () {
  'use strict';
  var root = document.documentElement, vv = window.visualViewport;
  function framed() { return document.body && document.body.matches('.sheet-page, .mc-page, .gtm-page'); }
  function apply() {
    var h = vv ? vv.height : window.innerHeight;
    root.style.setProperty('--app-h', Math.round(h) + 'px');
    if (framed() && window.matchMedia('(max-width: 900px)').matches && (window.scrollY || root.scrollTop)) window.scrollTo(0, 0);
  }
  apply();
  if (vv) { vv.addEventListener('resize', apply); vv.addEventListener('scroll', apply); }
  window.addEventListener('resize', apply);
  window.addEventListener('orientationchange', function () { setTimeout(apply, 250); });
  document.addEventListener('htmx:afterSettle', apply);
})();

/* TAP A ROW, SEE THE WHOLE ROW (client, 20 Nov 2026: "you can just click and
   be able to see the data of that specific person"). On a phone the console
   and HQ tables slide sideways; tapping a row's first cell opens a sheet that
   lists every column of that row under its heading, actions included. */
(function () {
  'use strict';
  var mq = window.matchMedia('(max-width: 760px)');
  var sheet;
  function close() { if (sheet) { sheet.remove(); sheet = null; } }
  function open(row) {
    var table = row.closest('table');
    var heads = [].map.call(table.querySelectorAll('thead th'), function (th) { return th.textContent.trim(); });
    close();
    sheet = document.createElement('div');
    sheet.className = 'rowx';
    var html = '<div class="rowx-back" data-rowx-close></div><div class="rowx-panel" role="dialog" aria-modal="true">' +
      '<button type="button" class="rowx-x" aria-label="Close" data-rowx-close>&times;</button><dl>';
    [].forEach.call(row.children, function (td, i) {
      if (!td.innerHTML.trim()) return;
      html += '<div class="rowx-row' + (i === 0 ? ' is-first' : '') + '"><dt>' + (heads[i] || '') + '</dt><dd>' + td.innerHTML + '</dd></div>';
    });
    sheet.innerHTML = html + '</dl></div>';
    document.body.appendChild(sheet);
  }
  document.addEventListener('click', function (e) {
    if (e.target.closest && e.target.closest('[data-rowx-close]')) { close(); return; }
    if (!mq.matches) return;
    var td = e.target.closest && e.target.closest(':is(.mc .gx-table, body.adx-page .atable) tbody td:first-child');
    if (!td || e.target.closest('a, button, form, details, input, select')) return;
    open(td.parentElement);
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
})();

/* ---------------------------------------------------------------------------
 * NO BLANK PAGES (client, 9 Dec 2026: "My Tips was having nothing, then I
 * refreshed and it all came"). Every page that swaps itself in place
 * (#tipsPage, #boardPage, #ladderPage ... hx-select on a boosted wrapper)
 * fades the old content out with .htmx-swapping / .htmx-settling, which
 * app.css draws at opacity 0. Two ways that left a page whose content was
 * all there and invisible:
 *
 *   1. Back / forward. htmx keeps a snapshot of each page for history, and
 *      the snapshot could be taken while the region was mid-fade, so going
 *      back restored it with the fade class still on. The browser's own
 *      back-forward cache can do the same. Both are cleared on restore.
 *
 *   2. An answer without the region in it. A boosted link that ended on a
 *      different kind of page (sign-in, the gate, an error page) gave
 *      hx-select nothing to pick, and htmx swapped that nothing in. Such an
 *      answer is now opened as a normal page load instead.
 * ------------------------------------------------------------------------- */
(function () {
  'use strict';

  function unstick() {
    document.querySelectorAll('.htmx-swapping, .htmx-settling').forEach(function (el) {
      el.classList.remove('htmx-swapping', 'htmx-settling');
    });
  }

  document.addEventListener('htmx:historyRestore', unstick);
  window.addEventListener('popstate', function () { setTimeout(unstick, 0); setTimeout(unstick, 700); });
  window.addEventListener('pageshow', function (e) { if (e.persisted) unstick(); });
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', unstick);
  } else {
    unstick();
  }

  document.addEventListener('htmx:beforeSwap', function (e) {
    var d = e.detail || {};
    if (!d.shouldSwap || !d.xhr || !d.elt || !d.elt.closest) return;
    var holder = d.elt.closest('[hx-select]');
    var sel = holder && holder.getAttribute('hx-select');
    if (!sel || sel === 'unset' || sel.charAt(0) !== '#') return;
    var html = d.xhr.responseText || '';
    var id = sel.slice(1);
    if (html.indexOf('id="' + id + '"') !== -1 || html.indexOf("id='" + id + "'") !== -1) return;
    d.shouldSwap = false;
    var verb = d.requestConfig && d.requestConfig.verb;
    window.location.href = (verb === 'get' && d.xhr.responseURL) ? d.xhr.responseURL : window.location.href;
  });
})();
