/* Guided tours (2.3). Data comes from <script id="tour-data"> (role, steps, where to start). A step points at the first element
   matching its selector and is skipped when nothing matches. Keyboard: Enter/→ next, ← back, Esc closes (the tour keeps its place).
   Progress is saved on the server; nothing in the course is changed. Reduced motion: no scrolling animation or fades. */
(function () {
  var el = document.getElementById('tour-data');
  if (!el) return;
  var T = JSON.parse(el.textContent);
  var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var steps = T.steps.filter(function (s) { return document.querySelector(s.target); });
  if (!steps.length) return;
  var i = Math.min(T.step || 0, steps.length - 1), box = null, lit = null, back = null, lastFocus = null;
  // 2.14.2: every word comes from the page (translated on the server); {n}, {total} and {title} are filled in here
  var U = T.ui || {};
  function w(key, vals) { return String(U[key] || key).replace(/\{(\w+)\}/g, function (m, k) { return vals && k in vals ? vals[k] : m; }); }

  function save(action, step) {
    var tok = document.querySelector('input[name=csrf]'); var b = new URLSearchParams(); b.set('csrf', tok ? tok.value : ''); b.set('action', action); b.set('step', String(step == null ? i : step));
    return fetch('/tours/' + T.tour, { method: 'POST', body: b, credentials: 'same-origin', headers: { 'Accept': 'application/json' } }).catch(function () {});
  }
  function clear() {
    if (lit) { lit.classList.remove('tour-lit'); lit.removeAttribute('data-tour-lit'); lit = null; }
    if (box) { box.remove(); box = null; }
  }
  function close(action) {
    clear();
    if (back) { back.remove(); back = null; }
    document.removeEventListener('keydown', keys, true);
    save(action);
    var to = (lastFocus && lastFocus !== document.body) ? lastFocus : document.querySelector('[data-tour=help]') || document.querySelector('main h1');
    if (to) { if (!to.hasAttribute('tabindex') && to.tagName === 'H1') to.setAttribute('tabindex', '-1'); to.focus(); }
  }
  function keys(e) {
    if (!box) return;
    if (e.key === 'Escape') { e.preventDefault(); close('later'); }
    else if (e.key === 'ArrowRight' && box.querySelector('.tnext')) { e.preventDefault(); go(i + 1); }
    else if (e.key === 'ArrowLeft' && i > 0) { e.preventDefault(); go(i - 1); }
    else if (e.key === 'Tab') {                                 // keep focus inside the tour box
      var f = box.querySelectorAll('button'), a = f[0], z = f[f.length - 1];
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); }
      else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
    }
  }
  function btn(text, cls, fn) { var b = document.createElement('button'); b.type = 'button'; b.className = 'btn small ' + cls; b.textContent = text; b.addEventListener('click', fn); return b; }
  function place(target) {
    var r = target.getBoundingClientRect(), bw = box.offsetWidth, bh = box.offsetHeight, m = 12;
    var top = r.bottom + m, left = Math.min(Math.max(m, r.left), window.innerWidth - bw - m);
    if (top + bh > window.innerHeight - m) top = Math.max(m, r.top - bh - m);
    if (r.height > window.innerHeight * 0.6) top = Math.max(m, Math.min(window.innerHeight - bh - m, r.top + m));
    box.style.top = (top + window.scrollY) + 'px'; box.style.left = (left + window.scrollX) + 'px';
  }
  function go(n) {
    clear();
    if (n >= steps.length) { close('complete'); return; }
    i = Math.max(0, n);
    var s = steps[i], target = document.querySelector(s.target);
    if (!target) { go(i + 1); return; }
    lit = target; lit.classList.add('tour-lit'); lit.setAttribute('data-tour-lit', '1');
    target.scrollIntoView({ block: 'center', behavior: still ? 'auto' : 'smooth' });
    box = document.createElement('div');
    box.className = 'tourbox'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'false');
    box.setAttribute('aria-labelledby', 'tour-h'); box.setAttribute('aria-describedby', 'tour-p');
    box.innerHTML = '<p class="small muted tourcount"></p><h2 id="tour-h" tabindex="-1"></h2><p id="tour-p"></p><div class="row tourbtns"></div>';
    box.querySelector('.tourcount').textContent = w('step', {n: i + 1, total: steps.length});
    box.querySelector('h2').textContent = s.title;
    box.querySelector('#tour-p').textContent = s.text;
    var row = box.querySelector('.tourbtns');
    if (i > 0) row.appendChild(btn(w('previous'), 'secondary', function () { go(i - 1); }));
    if (i < steps.length - 1) row.appendChild(btn(w('next'), 'tnext', function () { go(i + 1); }));
    else row.appendChild(btn(w('finish'), 'tnext', function () { close('complete'); }));
    row.appendChild(btn(w('skip'), 'secondary', function () { close('skip'); }));
    row.appendChild(btn(w('later'), 'linkbtn', function () { close('later'); }));
    document.body.appendChild(box);
    setTimeout(function () { place(target); box.querySelector('h2').focus(); }, still ? 0 : 260);
    save('step', i);
  }
  function welcome() {
    lastFocus = document.activeElement;
    back = document.createElement('div'); back.className = 'tourback';
    var d = document.createElement('div'); d.className = 'tourbox tourwelcome'; d.setAttribute('role', 'dialog'); d.setAttribute('aria-modal', 'true');
    d.setAttribute('aria-labelledby', 'tour-w');
    var resume = T.offer === 'resume';
    d.innerHTML = '<h2 id="tour-w" tabindex="-1"></h2><p></p><div class="row tourbtns"></div>';
    d.querySelector('h2').textContent = resume ? w('resume_q') : w('welcome', {title: T.title});
    d.querySelector('p').textContent = resume ? w('paused', {n: i + 1}) : T.welcome;
    var row = d.querySelector('.tourbtns');
    function begin(at) { back.remove(); back = null; d.remove(); box = null; document.addEventListener('keydown', keys, true); go(at); }
    row.appendChild(btn(resume ? w('continue') : w('start'), '', function () { begin(resume ? i : 0); }));
    if (resume) row.appendChild(btn(w('again'), 'secondary', function () { begin(0); }));
    row.appendChild(btn(w('explore'), 'secondary', function () { back.remove(); back = null; d.remove(); save('skip', 0); if (lastFocus && lastFocus.focus) lastFocus.focus(); }));
    document.body.appendChild(back); document.body.appendChild(d);
    d.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { e.preventDefault(); back.remove(); back = null; d.remove(); save('later', i); }
      if (e.key === 'Tab') { var f = d.querySelectorAll('button'); if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); } else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); } }
    });
    d.querySelector('button').focus();
  }
  function startNow() { lastFocus = document.activeElement; document.addEventListener('keydown', keys, true); go(0); }
  window.addEventListener('resize', function () { if (box && lit) place(lit); });
  if (T.offer === 'start') startNow(); else welcome();
})();
