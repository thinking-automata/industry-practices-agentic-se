// 2.11.3 the top bar: one menu open at a time (they are <details>, so they work without this file), close on outside click or Esc,
// keyboard reach for wide tables, and fields that pick their radio.
(function () {
  var menus = Array.prototype.slice.call(document.querySelectorAll('details.tb-dd'));
  menus.forEach(function (d) {
    d.addEventListener('toggle', function () { if (d.open) menus.forEach(function (o) { if (o !== d) o.open = false; }); });
  });
  document.addEventListener('click', function (e) { menus.forEach(function (d) { if (d.open && !d.contains(e.target)) d.open = false; }); });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    menus.forEach(function (d) { if (d.open) { d.open = false; var s = d.querySelector('summary'); if (s) s.focus(); } });
  });
  // 2.13.0 (F3): the অ/EN button is a plain form now (it switches the interface language); the assistant keeps its own language choice.

  // 2.13.2 (F14): a link to #new (the Create menu) opens the collapsed create form
  function openHash() { var d = location.hash && document.getElementById(location.hash.slice(1)); if (d && d.tagName === 'DETAILS') d.open = true; }
  openHash(); window.addEventListener('hashchange', openHash);
  // 2.13.2 (F18): "Copy link" next to a read-only field
  document.querySelectorAll('[data-copy]').forEach(function (b) {
    var f = document.getElementById(b.getAttribute('data-copy'));
    if (!f || !navigator.clipboard) return;
    b.hidden = false;
    b.addEventListener('click', function () { navigator.clipboard.writeText(f.value).then(function () { var t = b.textContent; b.textContent = b.getAttribute('data-done'); setTimeout(function () { b.textContent = t; }, 2000); }); });
  });
  // 2.13.2 (F9): on a phone the Feedback tab lives in the bottom bar's More menu instead of on top of the page
  var fbtab = document.getElementById('fbtab');
  document.querySelectorAll('[data-fb-open]').forEach(function (b) {
    if (!fbtab) return;
    b.hidden = false;
    b.addEventListener('click', function () { menus.forEach(function (d) { d.open = false; }); fbtab.click(); });
  });
  // 2.13.2 (F16): a form with unsaved changes says so before you leave the page (course setup and other long forms)
  document.querySelectorAll('form[data-unsaved]').forEach(function (f) {
    var dirty = false, note = f.querySelector('.unsaved');
    f.addEventListener('input', function () { dirty = true; if (note) note.hidden = false; });
    f.addEventListener('submit', function () { dirty = false; });
    window.addEventListener('beforeunload', function (e) { if (dirty) { e.preventDefault(); e.returnValue = ''; } });
  });
  // 2.13.2 (F8): a destructive button asks once before it acts (data-confirm holds the question)
  document.querySelectorAll('[data-confirm]').forEach(function (b) {
    b.addEventListener('click', function (e) { if (!window.confirm(b.getAttribute('data-confirm'))) e.preventDefault(); });
  });
  // 2.14.0: Light / Dark / System in the account menu. theme.js applied the stored choice before the page painted; a click stores
  // it in this browser (System removes it, so prefers-color-scheme decides) and tells the page (charts, the sign-in map) to repaint.
  var themeForm = document.querySelector('.tb-themeform'), themeHead = document.getElementById('tb-theme-h');
  function storedTheme() { try { return localStorage.getItem('lms-theme') || 'system'; } catch (e) { return 'system'; } }
  function markTheme(t) {
    if (!themeForm) return;
    themeForm.querySelectorAll('[data-theme-set]').forEach(function (b) { b.setAttribute('aria-checked', b.getAttribute('data-theme-set') === t ? 'true' : 'false'); });
  }
  if (themeForm) {
    themeForm.hidden = false; if (themeHead) themeHead.hidden = false;
    markTheme(storedTheme());
    themeForm.addEventListener('click', function (e) {
      var b = e.target.closest('[data-theme-set]'); if (!b) return;
      var t = b.getAttribute('data-theme-set');
      try { if (t === 'system') localStorage.removeItem('lms-theme'); else localStorage.setItem('lms-theme', t); } catch (err) { /* not stored */ }
      if (t === 'system') document.documentElement.removeAttribute('data-theme'); else document.documentElement.setAttribute('data-theme', t);
      markTheme(t);
      window.dispatchEvent(new Event('lms-theme'));
    });
  }
  if (window.matchMedia) {
    var mq = matchMedia('(prefers-color-scheme: dark)');
    var onSys = function () { if (storedTheme() === 'system') window.dispatchEvent(new Event('lms-theme')); };
    if (mq.addEventListener) mq.addEventListener('change', onSys);
  }

  // 2.12.9 (Q-8, WCAG 2.1.1): a table that scrolls sideways (phones) can be reached and scrolled with the keyboard
  function scrollables() {
    document.querySelectorAll('main table, main .an-scroll, main .matrix').forEach(function (t) {
      if (t.scrollWidth > t.clientWidth + 1) {
        if (!t.hasAttribute('tabindex')) t.setAttribute('tabindex', '0');
        if (!t.getAttribute('aria-label') && !t.getAttribute('aria-labelledby')) {
          var cap = t.querySelector('caption'), h = cap ? cap.textContent : '';
          t.setAttribute('aria-label', (h || 'Table').trim() + ' (scrolls sideways)');
        }
      }
    });
  }
  scrollables();
  window.addEventListener('resize', scrollables);
  // 2.12.12: filling a field selects its radio (Materials: typing a link selects "A link", choosing a file selects "A file")
  document.querySelectorAll('[data-picks]').forEach(function (el) {
    el.addEventListener(el.type === 'file' ? 'change' : 'input', function () {
      var r = document.getElementById(el.getAttribute('data-picks'));
      if (r && ((el.files && el.files.length) || (el.value && el.value.trim()))) r.checked = true;
    });
  });
})();
