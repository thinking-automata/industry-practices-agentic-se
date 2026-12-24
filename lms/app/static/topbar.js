// 2.11.3 the top bar: one menu open at a time (they are <details>, so they work without this file), close on outside click or Esc,
// and the language toggle (Bangla first; it sets the assistant's and the emails' language).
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
  var lang = document.getElementById('tb-lang');
  if (lang) {
    function show() { var l = localStorage.getItem('guide_lang') || 'bn'; lang.setAttribute('aria-pressed', l === 'en' ? 'true' : 'false'); lang.title = l === 'bn' ? 'ভাষা: বাংলা (switch to English)' : 'Language: English (বাংলায় দেখুন)'; }
    lang.addEventListener('click', function () {
      var l = (localStorage.getItem('guide_lang') || 'bn') === 'bn' ? 'en' : 'bn';
      localStorage.setItem('guide_lang', l); document.cookie = 'guide_lang=' + l + ';path=/;SameSite=Lax'; show();
      var b = document.querySelector('.gh-lang [data-lang="' + l + '"]'); if (b) b.click();
    });
    show();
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
