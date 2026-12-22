// 2.9 the floating LMS guide: where you are, what needs doing, small stats, links to any page, email notifications, and one
// ask box (the server decides between the LMS's own records and your own AI, behind a shared answer cache).
// CSP: no inline script or style; every element is built with textContent, charts are SVG with attributes only.
(function () {
  var root = document.getElementById('guide');
  if (!root) return;
  // 2.11.1: if the stylesheet with the guide's rules is missing (an old cached copy), stay hidden instead of showing a raw panel
  if (getComputedStyle(root).position !== 'fixed') return;
  var csrf = root.getAttribute('data-csrf'), path = root.getAttribute('data-path') || location.pathname;
  var launch = document.getElementById('guide-launch'), panel = document.getElementById('guide-panel'), body = document.getElementById('guide-body');
  var form = document.getElementById('guide-ask'), input = document.getElementById('guide-q'), where = document.getElementById('guide-where');
  var lang = localStorage.getItem('guide_lang') || 'bn', data = null, loaded = false;
  var T = {
    bn: {where: 'আপনি এখন: ', hello: 'শুভেচ্ছা', todo: 'আপনার করণীয়', none: 'এখন কোনো করণীয় নেই।', go: 'কোথায় যাবেন?', more: 'আরও',
         email: 'Email notification', verified: 'নিশ্চিত', unverified: 'নিশ্চিত নয়', verify: 'Verify link পাঠান', save: 'সংরক্ষণ',
         noemail: 'আপনার Account-এ কোনো Email নেই; Admin-কে জানান।', always: 'সবসময়', ask: 'যেকোনো প্রশ্ন লিখুন… (যেমন: আমার Deadline কবে?)',
         you: 'আপনি', lms: 'LMS থেকে', ai: '✨ আপনার AI', cached: 'Cache থেকে', thinking: 'ভাবছি…', chat: 'কথোপকথন', tryit: 'জিজ্ঞেস করে দেখুন',
         cache: 'Answer cache', served: 'উত্তর cache থেকে', aicalls: 'AI call', close: 'বন্ধ করুন', open: 'LMS সহায়ক খুলুন', paused: 'Graded Quiz চলছে: সহায়ক বিরতিতে।',
         err: 'এখন উত্তর আনা গেল না। আবার চেষ্টা করুন।'},
    en: {where: 'You are on: ', hello: 'Hello', todo: 'What needs doing', none: 'Nothing needs doing right now.', go: 'Go to a page', more: 'More',
         email: 'Email notifications', verified: 'verified', unverified: 'not verified', verify: 'Send verify link', save: 'Save',
         noemail: 'Your account has no email; ask an administrator.', always: 'always', ask: 'Ask anything… (e.g. when is my deadline?)',
         you: 'You', lms: 'From the LMS', ai: '✨ Your AI', cached: 'From cache', thinking: 'Thinking…', chat: 'Conversation', tryit: 'Try asking',
         cache: 'Answer cache', served: 'answers from cache', aicalls: 'AI calls', close: 'Close', open: 'Open the LMS guide', paused: 'Graded quiz open: the guide is paused.',
         err: 'Could not get an answer now. Try again.'}
  };
  function t(k) { return (T[lang] || T.bn)[k]; }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function svg(tag, attrs) { var e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (var k in attrs) e.setAttribute(k, attrs[k]); return e; }
  function post(url, fields) {
    var fd = new URLSearchParams(); fd.set('csrf', csrf); for (var k in fields) fd.set(k, fields[k]);
    return fetch(url, {method: 'POST', credentials: 'same-origin', headers: {'X-CSRF-Token': csrf, 'Content-Type': 'application/x-www-form-urlencoded'}, body: fd})
      .then(function (r) { return r.json(); });
  }
  function link(l, cls) { var a = el('a', cls || 'g-link', l.bn ? l.title : l.title); a.href = l.url; if (l.bn) a.title = l.bn; return a; }

  function chart(c) {
    if (!c || !c.bars || !c.bars.length) return null;
    var box = el('figure', 'g-chart'), max = 0;
    c.bars.forEach(function (b) { max = Math.max(max, +b.value || 0); });
    box.appendChild(el('figcaption', 'g-chart-t', c.title));
    var h = c.bars.length * 26, s = svg('svg', {viewBox: '0 0 300 ' + h, width: '100%', height: h, role: 'img', 'aria-label': c.title});
    c.bars.forEach(function (b, i) {
      var y = i * 26, w = max ? Math.max(3, Math.round(170 * (+b.value || 0) / max)) : 3;
      var lab = svg('text', {x: 0, y: y + 15, 'class': 'gc-l'}); lab.textContent = b.label; s.appendChild(lab);
      s.appendChild(svg('rect', {x: 92, y: y + 4, width: 170, height: 14, rx: 7, 'class': 'gc-bg'}));
      s.appendChild(svg('rect', {x: 92, y: y + 4, width: w, height: 14, rx: 7, 'class': 'gc-bar'}));
      var v = svg('text', {x: 268, y: y + 15, 'class': 'gc-v'}); v.textContent = b.value; s.appendChild(v);
    });
    box.appendChild(s);
    return box;
  }

  function emailCard() {
    var e = data.email, card = el('section', 'g-card g-email');
    card.appendChild(el('h3', 'g-h', t('email')));
    if (!e.address) { card.appendChild(el('p', 'g-small', t('noemail'))); return card; }
    var line = el('p', 'g-small'); line.appendChild(el('span', '', e.address + ' · '));
    line.appendChild(el('span', e.verified ? 'g-ok' : 'g-warn', e.verified ? t('verified') : t('unverified'))); card.appendChild(line);
    var msg = el('p', 'g-small g-msg');
    if (!e.verified) {
      var vb = el('button', 'g-btn g-btn-ghost', t('verify')); vb.type = 'button';
      vb.addEventListener('click', function () { post('/assistant/widget/verify', {}).then(function (r) { msg.textContent = r.text; }); });
      card.appendChild(vb);
    }
    var f = el('form', 'g-prefs');
    e.prefs.forEach(function (p) {
      var lab = el('label', 'g-pref'), cb = el('input'); cb.type = 'checkbox'; cb.name = p.id; cb.checked = p.on || p.locked; cb.disabled = p.locked;
      lab.appendChild(cb); lab.appendChild(el('span', '', ' ' + p.label + (p.locked ? ' (' + t('always') + ')' : ''))); f.appendChild(lab);
    });
    var sb = el('button', 'g-btn', t('save')); sb.type = 'submit'; f.appendChild(sb);
    f.addEventListener('submit', function (ev) {
      ev.preventDefault(); var fields = {};
      e.prefs.forEach(function (p) { if (!p.locked) fields[p.id] = f.elements[p.id].checked ? '1' : '0'; });
      post('/assistant/widget/prefs', fields).then(function (r) { msg.textContent = r.text; });
    });
    card.appendChild(f); card.appendChild(msg);
    return card;
  }

  function bubble(m) {
    var b = el('div', 'g-msg-row ' + (m.role === 'user' ? 'g-me' : 'g-bot'));
    var inner = el('div', 'g-bubble');
    if (m.role !== 'user') {
      var src = m.cached ? t('cached') : (m.source === 'ai' ? t('ai') : t('lms'));
      inner.appendChild(el('span', 'g-src ' + (m.cached ? 'g-src-cache' : m.source === 'ai' ? 'g-src-ai' : ''), src));
    }
    inner.appendChild(el('div', 'g-text', m.text));
    var c = chart(m.chart); if (c) inner.appendChild(c);
    if (m.links && m.links.length) { var ls = el('div', 'g-links'); m.links.forEach(function (l) { ls.appendChild(link(l, 'g-chip')); }); inner.appendChild(ls); }
    if (m.card === 'email') inner.appendChild(emailCard());
    b.appendChild(inner);
    return b;
  }

  function render() {
    body.textContent = '';
    where.textContent = t('where') + data.page + (data.course ? ' · ' + data.course.code : '');
    if (data.quiz_active) { body.appendChild(el('p', 'g-card g-paused', t('paused'))); input.disabled = true; return; }
    var hero = el('section', 'g-hero');
    hero.appendChild(el('p', 'g-hello', t('hello') + ', ' + data.name + '!'));
    hero.appendChild(el('p', 'g-headline', data.headline));
    var tiles = el('div', 'g-tiles');
    (data.stats || []).forEach(function (s) {
      var tl = el('div', 'g-tile' + (s.warn ? ' g-tile-warn' : '')); tl.appendChild(el('b', '', String(s.value)));
      tl.appendChild(el('span', '', lang === 'bn' ? s.bn : s.label)); tiles.appendChild(tl);
    });
    hero.appendChild(tiles); var c = chart(data.chart); if (c) hero.appendChild(c);
    body.appendChild(hero);
    var td = el('section', 'g-card'); td.appendChild(el('h3', 'g-h', t('todo')));
    if (!data.todos.length) td.appendChild(el('p', 'g-small', t('none')));
    var ul = el('ul', 'g-todos');
    data.todos.forEach(function (x) {
      var li = el('li', 'g-todo g-lv-' + (x.level || 'LOW').toLowerCase()), a = el('a', '', x.text); a.href = x.url;
      li.appendChild(a); li.appendChild(el('span', 'g-meta', x.meta)); ul.appendChild(li);
    });
    td.appendChild(ul); body.appendChild(td);
    var nv = el('section', 'g-card'); nv.appendChild(el('h3', 'g-h', t('go')));
    var chips = el('div', 'g-links'); data.nav.slice(0, 7).forEach(function (l) { chips.appendChild(link(l, 'g-chip')); });
    if (data.nav.length > 7) {
      var more = el('button', 'g-chip g-chip-more', t('more')); more.type = 'button';
      more.addEventListener('click', function () { more.remove(); data.nav.slice(7).forEach(function (l) { chips.appendChild(link(l, 'g-chip')); }); });
      chips.appendChild(more);
    }
    nv.appendChild(chips); body.appendChild(nv);
    body.appendChild(emailCard());
    if (data.cache) {
      var cc = el('p', 'g-small g-cachestat', t('cache') + ': ' + data.cache.rate + '% ' + t('served') + ' · ' + data.cache.ai_calls + ' ' + t('aicalls'));
      body.appendChild(cc);
    }
    var conv = el('section', 'g-conv'); conv.id = 'guide-conv';
    conv.appendChild(el('h3', 'g-h', t('chat')));
    (data.history || []).forEach(function (m) { conv.appendChild(bubble(m)); });
    body.appendChild(conv);
    var sg = el('div', 'g-suggest'); sg.appendChild(el('p', 'g-small', t('tryit')));
    (data.suggestions || []).forEach(function (q) {
      var b = el('button', 'g-chip g-chip-q', q); b.type = 'button'; b.addEventListener('click', function () { ask(q); }); sg.appendChild(b);
    });
    body.appendChild(sg);
    input.placeholder = t('ask');
  }

  function load() {
    return fetch('/assistant/widget?path=' + encodeURIComponent(path), {credentials: 'same-origin'}).then(function (r) { return r.json(); })
      .then(function (d) { data = d; loaded = true; render(); var dot = document.getElementById('guide-dot'); if (dot) dot.hidden = true; });
  }
  function ask(q) {
    q = (q || '').trim(); if (!q) return;
    var conv = document.getElementById('guide-conv'); if (!conv) return;
    conv.appendChild(bubble({role: 'user', text: q}));
    var wait = el('div', 'g-msg-row g-bot'); wait.appendChild(el('div', 'g-bubble g-thinking', t('thinking'))); conv.appendChild(wait);
    wait.scrollIntoView({block: 'end'});
    post('/assistant/widget/ask', {q: q, path: path, lang: lang}).then(function (r) {
      wait.remove(); var b = bubble(r); conv.appendChild(b); b.scrollIntoView({block: 'nearest'});
    }).catch(function () { wait.remove(); conv.appendChild(bubble({role: 'assistant', text: t('err')})); });
  }
  function setOpen(o) {
    panel.hidden = !o; launch.setAttribute('aria-expanded', o ? 'true' : 'false'); root.classList.toggle('g-open', o);
    sessionStorage.setItem('guide_open', o ? '1' : '0');
    if (o) { (loaded ? Promise.resolve() : load()).then(function () { input.focus(); }); } else { launch.focus(); }
  }
  function setLang(l) {
    lang = l; localStorage.setItem('guide_lang', l); document.cookie = 'guide_lang=' + l + ';path=/;SameSite=Lax';
    root.querySelectorAll('[data-lang]').forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-lang') === l ? 'true' : 'false'); });
    launch.setAttribute('aria-label', t('open')); document.getElementById('guide-close').setAttribute('aria-label', t('close'));
    if (data) render();
  }
  launch.addEventListener('click', function () { setOpen(panel.hidden); });
  document.getElementById('guide-close').addEventListener('click', function () { setOpen(false); });
  root.querySelectorAll('[data-lang]').forEach(function (b) { b.addEventListener('click', function () { setLang(b.getAttribute('data-lang')); }); });
  form.addEventListener('submit', function (ev) { ev.preventDefault(); var q = input.value; input.value = ''; ask(q); });
  document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape' && !panel.hidden) setOpen(false); });
  root.hidden = false;
  setLang(lang);
  if (!localStorage.getItem('guide_seen')) { var dot = document.getElementById('guide-dot'); if (dot) dot.hidden = false; localStorage.setItem('guide_seen', '1'); }
  if (sessionStorage.getItem('guide_open') === '1') setOpen(true);
})();
