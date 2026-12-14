/* Fixture card: the read toggle, and the last-five history dialog.
 *
 * Everything is delegated from the document rather than bound per card. The
 * fixture list is swapped wholesale by htmx while a round is live, and any
 * listener attached to a card would go with it — the cards that came back
 * would look identical and do nothing.
 */

/* ONE PRESS IS ONE PICK (client, 8 Dec 2026: "the buttons in the tipping
 * sections ... don't always click properly").
 *
 * Every tip control is a toggle — pressing the side you already chose takes
 * it back. So a double-click, or a double-tap on a laptop trackpad, was two
 * presses: pick, then un-pick, and the member was left with no tip having
 * plainly pressed the button. On the round page and My Tips the two presses
 * were also two racing requests, which could land in the wrong order and save
 * the opposite of what the screen showed.
 *
 * A second press on the same control within PRESS_GAP is swallowed here, in
 * the capture phase, before htmx or the slip handler sees it. Presses on a
 * DIFFERENT side are never held back: changing your mind is not a double
 * click. The click a <label> forwards to its hidden radio is let through —
 * it is the same press, and stopping it would stop the radio checking. */
(function () {
  'use strict';
  var PRESS_GAP = 450;
  var SEL = '.fxc-team, .pick .team, .tk-opt';
  document.addEventListener('click', function (e) {
    if (!e.target.closest || e.target.tagName === 'INPUT') return;
    var ctl = e.target.closest(SEL);
    if (!ctl) return;
    var now = Date.now();
    var last = +(ctl.getAttribute('data-pressed-at') || 0);
    if (e.detail > 1 || (now - last) < PRESS_GAP) {
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    ctl.setAttribute('data-pressed-at', String(now));
  }, true);
})();

(function () {
  'use strict';

  /* ---- "What does the form say?"---------------------------------------
   * A press, not a hover: on a phone there is no hover, and open-by-default
   * puts three sentences on every card in the round until people stop
   * reading them. Escape and the × both close it, and focus goes back to the
   * button that opened it so a keyboard user is not dropped at the top.
   */
  function setRead(btn, open) {
    var panel = document.getElementById(btn.getAttribute('aria-controls'));
    if (!panel) return;
    panel.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    btn.closest('.fxc-readwrap').classList.toggle('is-open', open);
  }

  document.addEventListener('click', function (e) {
    var toggle = e.target.closest('[data-reader-toggle]');
    if (toggle) {
      setRead(toggle, toggle.getAttribute('aria-expanded') !== 'true');
      return;
    }
    var close = e.target.closest('[data-reader-close]');
    if (close) {
      var wrap = close.closest('.fxc-readwrap');
      var btn = wrap && wrap.querySelector('[data-reader-toggle]');
      if (btn) { setRead(btn, false); btn.focus(); }
    }
  });

  /* ---- last five, with the scores --------------------------------------
   * The rows are already in the page inside a <template> next to the dots,
   * so opening this costs no request and works on a card htmx just swapped
   * in. One dialog is reused for every fixture.
   */
  var dlg = null;
  var opener = null;

  function ensureDialog() {
    if (dlg) return dlg;
    dlg = document.createElement('div');
    dlg.className = 'fxh-modal';
    dlg.hidden = true;
    dlg.innerHTML =
      '<div class="fxh-back" data-hist-dismiss></div>' +
      '<div class="fxh-panel" role="dialog" aria-modal="true" aria-labelledby="fxhTitle">' +
      '  <div class="fxh-head"><h3 id="fxhTitle"></h3>' +
      '    <button type="button" class="fxh-x" data-hist-dismiss aria-label="Close">&times;</button>' +
      '  </div>' +
      '  <div class="fxh-body"></div>' +
      '</div>';
    document.body.appendChild(dlg);
    return dlg;
  }

  function openHistory(btn) {
    var tpl = btn.parentElement.querySelector('[data-hist-body]');
    if (!tpl) return;
    var d = ensureDialog();
    d.querySelector('#fxhTitle').textContent = btn.dataset.team + ' — last five';
    var body = d.querySelector('.fxh-body');
    body.innerHTML = '';
    body.appendChild(tpl.content.cloneNode(true));
    d.hidden = false;
    document.body.classList.add('fxh-open');
    opener = btn;
    var x = d.querySelector('.fxh-x');
    if (x) x.focus();
  }

  function closeHistory() {
    if (!dlg || dlg.hidden) return;
    dlg.hidden = true;
    document.body.classList.remove('fxh-open');
    /* Back to the dots that opened it, not to the top of the document. */
    if (opener && document.contains(opener)) opener.focus();
    opener = null;
  }

  document.addEventListener('click', function (e) {
    var hist = e.target.closest('[data-hist]');
    if (hist) {
      /* Sibling of the pick control, so this never lands on a team. Stopped
       * anyway in case a future layout nests it again. */
      e.preventDefault();
      e.stopPropagation();
      openHistory(hist);
      return;
    }
    if (e.target.closest('[data-hist-dismiss]')) closeHistory();
  });

  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    if (dlg && !dlg.hidden) { closeHistory(); return; }
    var open = document.querySelector('.fxc-readwrap.is-open [data-reader-toggle]');
    if (open) { setRead(open, false); open.focus(); }
  });
})();

/* Pressing a locked fixture (client, 14 Oct 2026: "when you try to tip it,
 * it vibrates and says locked"). The side itself is a plain, non-focusable
 * div — there is no button to be disabled — so the only way to answer a
 * press is to listen for it here and react: a shake on the card, a short
 * pill naming why, and a real haptic buzz on a phone that supports one.
 * Delegated, like everything else in this file, so it survives an htmx swap.
 */
(function () {
  'use strict';

  var tip = null;
  var hideTimer = null;

  function ensureTip() {
    if (tip) return tip;
    tip = document.createElement('span');
    tip.className = 'fxc-locktip';
    tip.innerHTML = '<svg viewBox="0 0 24 24"><use href="#ic-lock"/></svg><span></span>';
    document.body.appendChild(tip);
    return tip;
  }

  document.addEventListener('click', function (e) {
    var side = e.target.closest('.fxc-team.is-locked-pick');
    if (!side) return;
    var card = side.closest('.fxc.is-pending-lock');
    if (!card) return;

    if (navigator.vibrate) { try { navigator.vibrate(60); } catch (err) { /* unsupported */ } }

    card.classList.remove('is-shaking');
    void card.offsetWidth;   /* restart the animation on a second press */
    card.classList.add('is-shaking');

    var t = ensureTip();
    t.querySelector('span').textContent = card.getAttribute('data-locked-msg') || 'Locked.';
    var rect = card.getBoundingClientRect();
    t.style.left = (rect.left + rect.width / 2 + window.scrollX) + 'px';
    t.style.top = (rect.top + window.scrollY) + 'px';
    t.classList.add('is-on');
    if (hideTimer) clearTimeout(hideTimer);
    hideTimer = setTimeout(function () { t.classList.remove('is-on'); }, 1800);
  });
})();

/* Picking a team on the dashboard.
 *
 * Delegated from the document, not bound per row at load. The dashboard used
 * to walk every .fxc and attach a listener to each control, which meant the
 * binding depended on that inline script running after the fixtures and
 * silently covered nothing added later. Delegation has neither problem: it
 * works for cards htmx swapped in, and for a list re-rendered by a filter.
 *
 * My Tips does not come through here — there the control is a <button> that
 * posts itself via htmx and the server returns the card already showing the
 * pick. This is only the dashboard's collect-then-confirm form.
 */
(function () {
  'use strict';

  function refresh(form) {
    /* The dashboard owns its own count (it knows what is confirmed and what
       is only selected); this is the fallback for any other form slate. */
    if (window.gtSlipRefresh) { window.gtSlipRefresh(); return; }
    var cards = form.querySelectorAll('.fxc');
    var picked = 0;
    cards.forEach(function (c) {
      /* :checked alone would count the hidden "no tip" member of the group,
         so a slate where everything had been un-picked reported itself full. */
      if (c.querySelector('input[type="radio"]:checked:not([data-no-tip])')) picked++;
    });
    var count = document.getElementById('slipCount');
    var bar = document.getElementById('slipBar');
    if (count) count.textContent = picked;
    if (bar && cards.length) bar.style.width = Math.round(picked / cards.length * 100) + '%';

    /* THE CONFIRM BUTTON FOLLOWS THE COUNT.
     *
     * "Why am I seeing Confirm my tips when I have not picked anything?" —
     * and the answer was that two different places were deciding. The server
     * renders the button hidden on an untipped slate and dashboard.html's
     * slipRefresh() re-decides on load and after an htmx swap; neither of
     * those runs when you press a team, which is the only moment the answer
     * can actually change. So the first pick left the button hidden until
     * something else happened to re-render, and taking every pick back left
     * it on screen offering to confirm nothing.
     *
     * This function already recounts on every press. It owns the button too
     * now, using the SAME count — the one that excludes the hidden "no tip"
     * radio — so the button cannot disagree with the number beside it. */
    var review = document.getElementById('slipReview');
    if (review) review.hidden = picked === 0;
    /* AND THE DOCK (12 Nov 2026). The dashboard's slip bar is folded away in
       the redesign; the floating "tip sheet" pill is the one place a member
       confirms from, so it has to come up on the first pick and go with the
       last — it was left hidden, and there was no way to confirm at all. */
    var dock = document.getElementById('slipDock');
    if (dock) {
      var num = document.getElementById('slipDockCount');
      if (num) num.textContent = picked;
      dock.hidden = picked === 0;
    }
  }

  /* Draw a card as picked or not. One function for both directions, because
     the two are not symmetrical by accident — every property the pick sets has
     to be the property the un-pick clears, and keeping them apart is how a
     card ends up un-picked but still wearing a "Picked" chip.

     SELECTED, NOT PICKED, UNTIL IT IS CONFIRMED (client, 13 Nov 2026). The
     card carries what is actually saved in data-saved; a side that matches it
     is "Picked" and wears the competition's colour, anything else is
     "Selected" — chosen, waiting on the confirm. */
  function paint(card, team) {
    card.querySelectorAll('.fxc-team').forEach(function (t) { t.classList.remove('sel'); });
    if (team) team.classList.add('sel');
    var input = team && team.querySelector('input[type="radio"]');
    var value = input ? input.value : '';
    var saved = card.getAttribute('data-saved') || '';
    var confirmed = !!team && value === saved;
    card.classList.toggle('is-picked', !!team);
    card.classList.toggle('is-confirmed', confirmed);
    card.classList.toggle('is-draft', !!team && !confirmed);
    var chip = card.querySelector('.fxc-state');
    if (chip) {
      chip.textContent = !team ? 'Open' : (confirmed ? 'Picked' : 'Selected');
      chip.className = 'fxc-state ' + (!team ? 'is-open' : (confirmed ? 'is-tipped' : 'is-selected'));
    }
  }
  window.gtPaintFixture = paint;

  /* Every press is remembered on the server as a draft, so the selection is
     still there after another page, a sign-out or a different device. Fire
     and forget: a lost request costs a draft, never a tip. */
  /* IN ORDER, ONE AT A TIME. Two presses in quick succession were two
     parallel requests, and the server kept whichever happened to land last —
     so "home, then away" could be remembered as home. Chained, the last
     press is always the last write. The confirm waits on the same chain
     (window.gtDraftsSettled) so a draft still in flight cannot land after the
     slate is saved and resurrect itself as an unconfirmed pick. */
  var draftChain = Promise.resolve();
  window.gtDraftsSettled = function () { return draftChain; };

  function remember(form, card, value) {
    var url = form.getAttribute('data-draft-url');
    var token = form.querySelector('input[name="csrfmiddlewaretoken"]');
    if (!url || !token) return;
    var body = new FormData();
    body.append('csrfmiddlewaretoken', token.value);
    body.append('match', card.id.replace('fxc-', ''));
    body.append('selection', value);
    draftChain = draftChain.then(function () {
      return fetch(url, { method: 'POST', body: body, credentials: 'same-origin',
                          headers: { 'X-Requested-With': 'XMLHttpRequest' }, keepalive: true });
    }).catch(function () { /* offline: the pick still stands on the page */ });
  }

  document.addEventListener('click', function (e) {
    /* The click a <label> forwards to its hidden radio is the same press
       arriving a second time; acting on both sent every draft twice. The
       radio is hidden and unfocusable, so it never receives a press of its
       own. */
    if (e.target.tagName === 'INPUT') return;
    var team = e.target.closest('.fxc-team');
    if (!team) return;
    var input = team.querySelector('input[type="radio"]');
    if (!input || input.disabled) return;      /* locked, or the htmx variant */

    var card = team.closest('.fxc');
    var form = team.closest('form');
    if (!card || !form) return;

    /* Read the BEFORE state from our own class, not from input.checked.
       Clicking a label checks its radio as part of the label's activation
       behaviour, which has already run by the time the frame below fires — so
       input.checked cannot tell us whether this press was a change of mind or
       a second press on the same team. The class can: nothing but this handler
       ever sets it. */
    var undo = team.classList.contains('sel');

    /* The label checks its own radio; this only keeps the drawn state in
       step. Done on the next frame so the browser's own handling has already
       run and input.checked is true even when the click landed on the label
       rather than the input. */
    requestAnimationFrame(function () {
      if (undo) {
        /* A radio group has no "uncheck" — the only way back to none is to
           check a different member, which is what the hidden one is for. It
           also carries the take-back to the server on confirm; clearing
           input.checked on its own would look right and post nothing, and the
           tip would still be there next time the page loaded. */
        var none = card.querySelector('input[data-no-tip]');
        if (none) none.checked = true;
        else input.checked = false;
        paint(card, null);
        remember(form, card, 'none');
      } else {
        input.checked = true;
        paint(card, team);
        remember(form, card, input.value);
      }
      refresh(form);
      document.dispatchEvent(new CustomEvent('gt:slip-changed'));
    });
  });
})();

/* Clocks that move (client, 31 Oct 2026: "see the time counting"). Anything
 * carrying data-gt-until counts down to that moment, data-gt-since counts up
 * from it. Read afresh each second, so cards htmx swapped in tick by themselves. */
(function () {
  function two(n) { return (n < 10 ? '0' : '') + n; }
  function span(ms) {
    var s = Math.floor(ms / 1000), d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600),
        m = Math.floor(s % 3600 / 60), sec = s % 60;
    if (d) return d + 'd ' + two(h) + 'h ' + two(m) + 'm ' + two(sec) + 's';
    return (h ? h + ':' + two(m) : m) + ':' + two(sec);
  }
  function tick() {
    var now = Date.now();
    document.querySelectorAll('[data-gt-until]').forEach(function (el) {
      var left = Date.parse(el.getAttribute('data-gt-until')) - now;
      if (!isNaN(left)) el.textContent = left > 0 ? span(left) : (el.getAttribute('data-gt-done') || 'now');
    });
    document.querySelectorAll('[data-gt-since]').forEach(function (el) {
      var gone = now - Date.parse(el.getAttribute('data-gt-since'));
      if (!isNaN(gone) && gone >= 0) el.textContent = span(gone);
    });
  }
  tick();
  setInterval(tick, 1000);
})();

/* Switching organisation or group reloads the page, so say so across the whole
 * screen: the room's name in a ring, until the next page arrives. */
document.addEventListener('submit', function (e) {
  var form = e.target;
  if (!form.matches || !form.matches('[data-switch-to]') || document.querySelector('.gt-switching')) return;
  var box = document.createElement('div');
  box.className = 'gt-switching';
  box.setAttribute('role', 'status');
  /* The organisation's own logo sits still in the middle of the spinning
     ring (client, 14 Dec 2026), its initials where it has no logo. */
  var mark = document.createElement('span');
  mark.className = 'gt-switching-mark';
  var ring = document.createElement('i');
  ring.className = 'gt-switching-ring busy-run';
  mark.appendChild(ring);
  var logo = form.getAttribute('data-switch-logo');
  var face = document.createElement('span');
  face.className = 'gt-switching-face';
  if (logo) {
    var img = document.createElement('img');
    img.src = logo; img.alt = '';
    img.onerror = function () { img.remove(); face.textContent = form.getAttribute('data-switch-initials') || ''; };
    face.appendChild(img);
  } else {
    face.textContent = form.getAttribute('data-switch-initials') || '';
  }
  mark.appendChild(face);
  var text = document.createElement('b');
  text.textContent = 'Switching to ' + form.getAttribute('data-switch-to');
  box.appendChild(mark);
  box.appendChild(text);
  document.body.appendChild(box);
});
window.addEventListener('pageshow', function () {
  document.querySelectorAll('.gt-switching').forEach(function (b) { b.remove(); });
});

/* My Tips: "Change it" opens the ticket's own picker in place (13 Nov 2026).
 * Delegated, so a ticket htmx has just swapped in works the same. */
document.addEventListener('click', function (e) {
  var btn = e.target.closest && e.target.closest('[data-tk-change]');
  if (!btn) return;
  var tk = btn.closest('.tk');
  var picker = tk && tk.querySelector('.tk-picker');
  if (!picker) return;
  var open = picker.hidden;
  picker.hidden = !open;
  tk.classList.toggle('is-changing', open);
  var main = tk.querySelector('.tk-change');
  if (main) main.setAttribute('aria-expanded', String(open));
  if (open) { var first = picker.querySelector('.tk-opt:not([disabled])'); if (first) first.focus(); }
  else if (main) main.focus();
});

/* SIX GAMES, THEN SCROLL (client, 14 Nov 2026: "only show 6 games, then the
 * rest let one scroll ... so when I scroll the phone they can see the blogs
 * down there"). On a phone the fixtures box is exactly as tall as its first
 * six cards, measured from the cards themselves so it fits any phone and any
 * card height; the rest scroll inside it and the page goes on to the news. */
(function () {
  var phone = window.matchMedia('(max-width: 760px)');
  function size() {
    var f = document.getElementById('roundFixtures');
    if (!f) return;
    if (!phone.matches) { f.style.removeProperty('--fx-six'); return; }
    var cards = f.querySelectorAll('.fxc');
    if (cards.length <= 6) { f.style.setProperty('--fx-six', 'none'); return; }
    var top = f.getBoundingClientRect().top - f.scrollTop;
    var h = cards[6].getBoundingClientRect().top - top - 4;
    f.style.setProperty('--fx-six', Math.max(320, Math.round(h)) + 'px');
  }
  window.addEventListener('load', size);
  document.addEventListener('DOMContentLoaded', size);
  window.addEventListener('resize', size);
  document.addEventListener('htmx:afterSettle', function () { setTimeout(size, 50); });
})();
