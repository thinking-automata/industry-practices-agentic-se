// 2.14.0: the chosen theme (Light / Dark / System) is applied before the page paints, so there is no flash of the wrong theme.
// Loaded in <head> without defer (the CSP allows only same-origin scripts, so this cannot be inline). "System" stores nothing and
// leaves the choice to prefers-color-scheme in style.css.
(function () {
  try {
    var t = localStorage.getItem('lms-theme');
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
  } catch (e) { /* storage blocked: the system setting applies */ }
})();
