// 2.11.2 the LMS assistant: a docked, full-height panel in black, ash and white (JetBrains-style), resizable from its left edge.
// Where you are, your numbers and to-dos, page links and email settings; one ask box (the server picks LMS records or your own AI,
// behind a shared cache); 👍/👎/Copy on each answer; and the page "Feedback" tab. CSP: no inline script or style; DOM via textContent.
(function () {
  var root = document.getElementById('guide');
  if (!root) return;
  // 2.11.1: if the stylesheet with the guide's rules is missing (an old cached copy), stay hidden instead of showing a raw panel
  if (getComputedStyle(root).position !== 'fixed') return;
  var csrf = root.getAttribute('data-csrf'), path = root.getAttribute('data-path') || location.pathname;
  var $ = function (id) { return document.getElementById(id); };
  var launch = $('guide-launch'), panel = $('guide-panel'), body = $('guide-body'), form = $('guide-ask'), input = $('guide-q');
  var where = $('guide-where'), sugBox = $('guide-suggest'), pagectx = $('guide-pagectx');
  var lang = localStorage.getItem('guide_lang') || ((document.documentElement.lang || '').indexOf('bn') === 0 ? 'bn' : 'en'),  // 2.15.2: the page language until one is chosen
      data = null, loaded = false, lastFocus = null;
  var T = {
    bn: {title: 'সহায়ক', where: 'আপনি এখন: ', empty: 'কিছু জানতে চান?', overview: 'এখন আপনার জন্য', todo: 'করণীয়', none: 'এখন কোনো করণীয় নেই।',
         go: 'পাতা', more: 'আরও', email: 'Email notification', verified: 'নিশ্চিত', unverified: 'নিশ্চিত নয়', verify: 'Verify link পাঠান',
         save: 'সংরক্ষণ', noemail: 'আপনার Account-এ Email নেই; Admin-কে জানান।', always: 'সবসময়', ask: 'প্রশ্ন লিখুন…', pagectx: 'এই পাতা নিয়ে জিজ্ঞেস করুন',
         lms: 'LMS', ai: 'আপনার AI', cached: 'cache', thinking: 'ভাবছি…', cache: 'Answer cache', served: 'cache থেকে', aicalls: 'AI call',
         paused: 'Graded Quiz চলছে: সহায়ক বিরতিতে।', err: 'এখন উত্তর আনা গেল না। আবার চেষ্টা করুন।', helpful: 'কাজে লেগেছে', notHelpful: 'কাজে লাগেনি',
         copy: 'Copy', copied: 'Copy হয়েছে', why: 'কেন কাজে লাগেনি?', comment: 'মন্তব্য (ঐচ্ছিক)', send: 'পাঠান', thanks: 'ধন্যবাদ!', clear: 'কথোপকথন মুছুন',
         disc: 'AI-এর উত্তর ভুল হতে পারে; LMS-এর তথ্য আপনার records থেকে আসে।', open: 'LMS সহায়ক খুলুন (Ctrl+I)', close: 'বন্ধ করুন', collapse: 'ছোট করুন',
         reasons: {wrong: 'ভুল', unclear: 'অস্পষ্ট', outdated: 'পুরনো তথ্য', not_asked: 'যা জিজ্ঞেস করেছি তা নয়', other: 'অন্য কারণ'}},
    en: {title: 'LMS Assistant', where: 'You are on: ', empty: 'Have a question?', overview: 'For you now', todo: 'To do', none: 'Nothing needs doing right now.',
         go: 'Pages', more: 'More', email: 'Email notifications', verified: 'verified', unverified: 'not verified', verify: 'Send verify link',
         save: 'Save', noemail: 'Your account has no email; ask an administrator.', always: 'always', ask: 'Ask a question…', pagectx: 'Ask about this page',
         lms: 'LMS', ai: 'your AI', cached: 'cache', thinking: 'Thinking…', cache: 'Answer cache', served: 'from cache', aicalls: 'AI calls',
         paused: 'Graded quiz open: the assistant is paused.', err: 'Could not get an answer now. Try again.', helpful: 'Helpful', notHelpful: 'Not helpful',
         copy: 'Copy', copied: 'Copied', why: 'What was wrong?', comment: 'Comment (optional)', send: 'Send', thanks: 'Thank you!', clear: 'Clear conversation',
         disc: 'AI-generated responses may be inaccurate; LMS facts come from your records.', open: 'Open the LMS Assistant (Ctrl+I)', close: 'Close', collapse: 'Collapse',
         reasons: {wrong: 'Wrong', unclear: 'Unclear', outdated: 'Out of date', not_asked: 'Not what I asked', other: 'Other'}}
  };
  function t(k) { return (T[lang] || T.bn)[k]; }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function svg(tag, attrs) { var e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (var k in attrs) e.setAttribute(k, attrs[k]); return e; }
  function icon(d) { var s = svg('svg', {viewBox: '0 0 24 24', width: 15, height: 15, 'aria-hidden': 'true'}); s.appendChild(svg('path', {d: d})); return s; }
  function post(url, fields) {
    var fd = new URLSearchParams(); fd.set('csrf', csrf); for (var k in fields) fd.set(k, fields[k]);
    return fetch(url, {method: 'POST', credentials: 'same-origin', headers: {'X-CSRF-Token': csrf, 'Content-Type': 'application/x-www-form-urlencoded'}, body: fd});
  }
  function link(l, cls) { var a = el('a', cls || '', l.title); a.href = l.url; if (l.bn) a.title = l.bn; return a; }

  // ---------- width: remembered, resizable from the left edge (mouse or keyboard)
  function setWidth(w) { w = Math.max(360, Math.min(640, Math.round(w))); root.style.setProperty('--gw', w + 'px'); document.documentElement.style.setProperty('--gw', w + 'px'); localStorage.setItem('guide_w', w); }
  if (localStorage.getItem('guide_w')) setWidth(+localStorage.getItem('guide_w'));
  var grip = $('guide-resize');
  grip.addEventListener('pointerdown', function (e) {
    grip.setPointerCapture(e.pointerId);
    function move(ev) { setWidth(window.innerWidth - ev.clientX); }
    function up() { grip.removeEventListener('pointermove', move); grip.removeEventListener('pointerup', up); }
    grip.addEventListener('pointermove', move); grip.addEventListener('pointerup', up);
  });
  grip.addEventListener('keydown', function (e) {
    var w = parseInt(getComputedStyle(panel).width, 10);
    if (e.key === 'ArrowLeft') { setWidth(w + 20); e.preventDefault(); } if (e.key === 'ArrowRight') { setWidth(w - 20); e.preventDefault(); }
  });

  function chart(c) {
    if (!c || !c.bars || !c.bars.length) return null;
    var box = el('figure', 'g-chart'), max = 0;
    c.bars.forEach(function (b) { max = Math.max(max, +b.value || 0); });
    box.appendChild(el('figcaption', 'g-chart-t', c.title));
    var h = c.bars.length * 22, s = svg('svg', {viewBox: '0 0 300 ' + h, width: '100%', height: h, role: 'img', 'aria-label': c.title});
    c.bars.forEach(function (b, i) {
      var y = i * 22, w = max ? Math.max(2, Math.round(170 * (+b.value || 0) / max)) : 2;
      var l = svg('text', {x: 0, y: y + 14, 'class': 'gc-l'}); l.textContent = b.label; s.appendChild(l);
      s.appendChild(svg('rect', {x: 90, y: y + 5, width: 170, height: 10, rx: 5, 'class': 'gc-bg'}));
      s.appendChild(svg('rect', {x: 90, y: y + 5, width: w, height: 10, rx: 5, 'class': 'gc-bar'}));
      var v = svg('text', {x: 266, y: y + 14, 'class': 'gc-v'}); v.textContent = b.value; s.appendChild(v);
    });
    box.appendChild(s);
    return box;
  }

  function emailCard() {
    var e = data.email, card = el('div', 'g-email');
    card.appendChild(el('h3', 'g-h', t('email')));
    if (!e.address) { card.appendChild(el('p', 'g-small', t('noemail'))); return card; }
    var line = el('p', 'g-small'); line.appendChild(el('span', '', e.address + ' · '));
    line.appendChild(el('span', e.verified ? 'g-ok' : 'g-warn', e.verified ? t('verified') : t('unverified'))); card.appendChild(line);
    var msg = el('p', 'g-small g-msg');
    if (!e.verified) {
      var vb = el('button', 'g-btn g-btn-ghost', t('verify')); vb.type = 'button';
      vb.addEventListener('click', function () { post('/assistant/widget/verify', {}).then(function (r) { return r.json(); }).then(function (r) { msg.textContent = r.text; }); });
      card.appendChild(vb);
    }
    var f = el('form', 'g-prefs');                              // 2.11.4: Instant / Daily digest / Off per category
    var MODES = lang === 'bn' ? [['instant', 'সাথে সাথে'], ['daily', 'দৈনিক সারসংক্ষেপ'], ['off', 'বন্ধ']] : [['instant', 'Instant'], ['daily', 'Daily digest'], ['off', 'Off']];
    e.prefs.forEach(function (p) {
      var lab = el('label', 'g-pref'), sel = el('select'); sel.name = p.id; sel.setAttribute('aria-label', p.label);
      MODES.forEach(function (m) { var o = el('option', '', m[1]); o.value = m[0]; if (p.mode === m[0]) o.selected = true; sel.appendChild(o); });
      lab.appendChild(el('span', '', lang === 'bn' ? p.bn : p.label)); lab.appendChild(sel); f.appendChild(lab);
    });
    var sb = el('button', 'g-btn', t('save')); sb.type = 'submit'; f.appendChild(sb);
    f.addEventListener('submit', function (ev) {
      ev.preventDefault(); var fields = {};
      e.prefs.forEach(function (p) { fields[p.id] = f.elements[p.id].value; });
      post('/assistant/widget/prefs', fields).then(function (r) { return r.json(); }).then(function (r) { msg.textContent = r.text; });
    });
    card.appendChild(f); card.appendChild(msg);
    return card;
  }

  function actions(m, holder) {
    var row = el('div', 'g-acts'), up, down, why = null;
    function btn(label, d) { var b = el('button', 'gh-btn'); b.type = 'button'; b.setAttribute('aria-label', label); b.title = label; b.appendChild(icon(d)); return b; }
    up = btn(t('helpful'), 'M2 21h4V9H2zm20-11a2 2 0 0 0-2-2h-6.3l1-4.6V3a1.5 1.5 0 0 0-.4-1L13.2 1 7.6 6.6A2 2 0 0 0 7 8v11a2 2 0 0 0 2 2h9a2 2 0 0 0 1.8-1.2l3-7.1c.1-.2.2-.5.2-.7z');
    down = btn(t('notHelpful'), 'M22 3h-4v12h4zM2 14a2 2 0 0 0 2 2h6.3l-1 4.6V21a1.5 1.5 0 0 0 .4 1l1.1 1 5.6-5.6A2 2 0 0 0 17 16V5a2 2 0 0 0-2-2H6a2 2 0 0 0-1.8 1.2l-3 7.1c-.1.2-.2.5-.2.7z');
    var cp = btn(t('copy'), 'M16 1H4a2 2 0 0 0-2 2v14h2V3h12zm3 4H8a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2zm0 16H8V7h11z');
    function mark(v) { up.setAttribute('aria-pressed', v > 0 ? 'true' : 'false'); down.setAttribute('aria-pressed', v < 0 ? 'true' : 'false'); }
    mark(m.vote || 0);
    function send(v, extra) {
      var f = {mid: m.mid || m.id, value: v, source: m.cached ? 'cache' : (m.source || 'builtin'), model: m.model || '', scope: m.scope || ''};
      for (var k in (extra || {})) f[k] = extra[k];
      return post('/assistant/widget/vote', f).then(function (r) { return r.json(); }).then(function () { m.vote = v; mark(v); });
    }
    up.addEventListener('click', function () { send(m.vote === 1 ? 0 : 1); if (why) { why.remove(); why = null; } });
    down.addEventListener('click', function () {
      if (m.vote === -1) { send(0); return; }
      if (why) { why.remove(); why = null; return; }
      why = el('form', 'g-why'); why.appendChild(el('p', 'g-small', t('why')));
      var rs = t('reasons');
      Object.keys(rs).forEach(function (k, i) {
        var l = el('label'), r = el('input'); r.type = 'radio'; r.name = 'reason'; r.value = k; if (!i) r.checked = true; l.appendChild(r); l.appendChild(el('span', '', rs[k])); why.appendChild(l);
      });
      var c = el('textarea'); c.rows = 2; c.maxLength = 1000; c.setAttribute('aria-label', t('comment')); c.placeholder = t('comment'); why.appendChild(c);
      var sb = el('button', 'g-btn', t('send')); sb.type = 'submit'; why.appendChild(sb);
      why.addEventListener('submit', function (ev) {
        ev.preventDefault();
        send(-1, {reason: why.elements.reason.value, comment: c.value}).then(function () { why.replaceWith(el('p', 'g-small', t('thanks'))); why = null; });
      });
      holder.appendChild(why); why.querySelector('input').focus();
    });
    cp.addEventListener('click', function () {
      (navigator.clipboard ? navigator.clipboard.writeText(m.text) : Promise.reject()).then(function () { cp.title = t('copied'); cp.setAttribute('aria-label', t('copied')); });
    });
    row.appendChild(up); row.appendChild(down); row.appendChild(cp);
    return row;
  }

  function message(m) {
    if (m.role === 'user') return el('div', 'g-me', m.text);
    var b = el('div', 'g-bot');
    b.appendChild(el('span', 'g-src', m.cached ? t('cached') : (m.source === 'ai' ? t('ai') : t('lms'))));
    b.appendChild(el('div', 'g-text', m.text));
    var c = chart(m.chart); if (c) b.appendChild(c);
    if (m.links && m.links.length) { var ls = el('div', 'g-links'); m.links.forEach(function (l) { ls.appendChild(link(l, 'g-chip')); }); b.appendChild(ls); }
    if (m.card === 'email') b.appendChild(emailCard());
    if (m.mid || m.id) b.appendChild(actions(m, b));
    return b;
  }

  function overview(open) {
    var d = el('details', 'g-over'); d.open = !!open;
    d.appendChild(el('summary', '', t('overview')));
    var w = el('div', 'g-over-in');
    var tip = el('div', 'callout co-tip'); tip.setAttribute('role', 'note');            // 2.11.3: the LMS summary as a dark tip
    var ts = svg('svg', {viewBox: '0 0 24 24', 'aria-hidden': 'true', focusable: 'false'});
    ts.appendChild(svg('path', {d: 'M21 5c-1.1-.35-2.3-.5-3.5-.5-1.95 0-4.05.4-5.5 1.5-1.45-1.1-3.55-1.5-5.5-1.5S2.45 4.9 1 6v14.65c0 .25.25.5.5.5.1 0 .15-.05.25-.05C3.1 20.45 5.05 20 6.5 20c1.95 0 4.05.4 5.5 1.5 1.35-.85 3.8-1.5 5.5-1.5 1.65 0 3.35.3 4.75 1.05.1.05.15.05.25.05.25 0 .5-.25.5-.5V6c-.6-.45-1.25-.75-2-1zm0 13.5c-1.1-.35-2.3-.5-3.5-.5-1.7 0-4.15.65-5.5 1.5V8c1.35-.85 3.8-1.5 5.5-1.5 1.2 0 2.4.15 3.5.5z'}));
    var tb = el('div', 'co-body'); tb.appendChild(el('span', 'sr-only', 'Tip: ')); tb.appendChild(el('span', '', data.headline));
    tip.appendChild(ts); tip.appendChild(tb); w.appendChild(tip);
    var tiles = el('div', 'g-tiles');
    (data.stats || []).forEach(function (s) {
      var tl = el('div', 'g-tile' + (s.warn ? ' g-tile-warn' : '')); tl.appendChild(el('b', '', String(s.value)));
      tl.appendChild(el('span', '', lang === 'bn' ? s.bn : s.label)); tiles.appendChild(tl);
    });
    w.appendChild(tiles); var c = chart(data.chart); if (c) w.appendChild(c);
    w.appendChild(el('h3', 'g-h', t('todo')));
    if (!data.todos.length) w.appendChild(el('p', 'g-small', t('none')));
    var ul = el('ul', 'g-todos');
    data.todos.forEach(function (x) {
      var li = el('li', 'g-todo g-lv-' + (x.level || 'LOW').toLowerCase()), a = el('a', '', x.text); a.href = x.url;
      li.appendChild(a); li.appendChild(el('span', 'g-meta', x.meta)); ul.appendChild(li);
    });
    w.appendChild(ul);
    w.appendChild(el('h3', 'g-h', t('go')));
    var chips = el('div', 'g-links'); data.nav.slice(0, 8).forEach(function (l) { chips.appendChild(link(l, 'g-chip')); });
    if (data.nav.length > 8) {
      var more = el('button', 'g-chip', t('more')); more.type = 'button';
      more.addEventListener('click', function () { more.remove(); data.nav.slice(8).forEach(function (l) { chips.appendChild(link(l, 'g-chip')); }); });
      chips.appendChild(more);
    }
    w.appendChild(chips); w.appendChild(emailCard());
    if (data.cache) w.appendChild(el('p', 'g-small', t('cache') + ': ' + data.cache.rate + '% ' + t('served') + ' · ' + data.cache.ai_calls + ' ' + t('aicalls')));
    d.appendChild(w);
    return d;
  }

  function render() {
    body.textContent = ''; sugBox.textContent = '';
    $('guide-title').textContent = t('title');
    where.textContent = t('where') + data.page + (data.course ? ' · ' + data.course.code : '');
    input.placeholder = t('ask'); $('guide-pagectx-l').textContent = t('pagectx'); $('guide-disc').textContent = t('disc');
    if (data.quiz_active) { body.appendChild(el('p', 'g-paused', t('paused'))); input.disabled = true; $('guide-send').disabled = true; return; }
    var hist = data.history || [];
    if (!hist.length) {
      var empty = el('div', 'g-empty');
      var s = svg('svg', {viewBox: '0 0 24 24', width: 28, height: 28, 'aria-hidden': 'true'}); s.appendChild(svg('path', {d: 'M12 2l2.4 5.6L20 10l-5.6 2.4L12 18l-2.4-5.6L4 10l5.6-2.4z'}));
      empty.appendChild(s); empty.appendChild(el('p', '', t('empty'))); body.appendChild(empty);
    }
    body.appendChild(overview(!hist.length));
    var conv = el('div', 'g-conv'); conv.id = 'guide-conv';
    hist.forEach(function (m) { conv.appendChild(message(m)); });
    body.appendChild(conv);
    if (!hist.length) {
      (data.suggestions || []).forEach(function (q) {
        var b = el('button', 'g-sug'); b.type = 'button'; b.appendChild(el('span', '', q)); b.appendChild(el('span', '', '→'));
        b.addEventListener('click', function () { ask(q); }); sugBox.appendChild(b);
      });
    }
    body.scrollTop = hist.length ? body.scrollHeight : 0;          // the empty state starts at the top
  }

  function load() {
    return fetch('/assistant/widget?path=' + encodeURIComponent(path), {credentials: 'same-origin'}).then(function (r) { return r.json(); })
      .then(function (d) { data = d; loaded = true; render(); var dot = $('guide-dot'); if (dot) dot.hidden = true; });
  }
  function ask(q) {
    q = (q || '').trim(); if (!q || !data) return;
    sugBox.textContent = '';
    var empty = body.querySelector('.g-empty'); if (empty) empty.remove();
    var ov = body.querySelector('.g-over'); if (ov) ov.open = false;
    var conv = $('guide-conv');
    conv.appendChild(message({role: 'user', text: q}));
    var wait = el('div', 'g-bot g-thinking', t('thinking')); conv.appendChild(wait); body.scrollTop = body.scrollHeight;
    post('/assistant/widget/ask', {q: q, path: pagectx.checked ? path : '/', lang: lang}).then(function (r) { return r.json(); }).then(function (r) {
      wait.remove(); data.history = (data.history || []).concat([{role: 'user', text: q}, r]);
      conv.appendChild(message(r)); body.scrollTop = body.scrollHeight;
    }).catch(function () { wait.remove(); conv.appendChild(message({role: 'assistant', text: t('err')})); });
  }

  function focusables() { return Array.prototype.filter.call(panel.querySelectorAll('button,a[href],textarea,input,select,summary,[tabindex="0"]'), function (x) { return !x.disabled && x.offsetParent !== null; }); }
  function setOpen(o) {
    if (o) lastFocus = document.activeElement;
    panel.hidden = !o; launch.setAttribute('aria-expanded', o ? 'true' : 'false'); root.classList.toggle('g-open', o); document.documentElement.classList.toggle('g-docked', o);   // 2.12.10: wide screens make room for it
    sessionStorage.setItem('guide_open', o ? '1' : '0');
    if (o) { (loaded ? Promise.resolve() : load()).then(function () { input.focus(); }); } else if (lastFocus && lastFocus.focus) { lastFocus.focus(); }
  }
  function setLang(l) {   // 2.15.2: the launch button's word follows the language too
    lang = l; localStorage.setItem('guide_lang', l); document.cookie = 'guide_lang=' + l + ';path=/;SameSite=Lax';
    root.querySelectorAll('[data-lang]').forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-lang') === l ? 'true' : 'false'); });
    launch.setAttribute('aria-label', t('open')); $('guide-launch-text').textContent = l === 'bn' ? T.bn.title : 'Assistant'; $('guide-close').setAttribute('aria-label', t('close')); $('guide-collapse').setAttribute('aria-label', t('collapse'));
    $('guide-clear').setAttribute('aria-label', t('clear')); $('guide-clear').title = t('clear');
    if (data) render();
  }
  launch.addEventListener('click', function () { setOpen(true); });
  $('guide-close').addEventListener('click', function () { setOpen(false); });
  $('guide-collapse').addEventListener('click', function () { setOpen(false); });
  $('guide-clear').addEventListener('click', function () {
    post('/assistant/clear', {}).then(function () { if (data) { data.history = []; render(); } });
  });
  document.querySelectorAll('[data-guide-open]').forEach(function (b) { b.hidden = false; b.addEventListener('click', function () { setOpen(panel.hidden); }); });
  root.querySelectorAll('[data-lang]').forEach(function (b) { b.addEventListener('click', function () { setLang(b.getAttribute('data-lang')); }); });
  form.addEventListener('submit', function (ev) { ev.preventDefault(); var q = input.value; input.value = ''; input.rows = 1; ask(q); });
  input.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); form.requestSubmit(); } });
  input.addEventListener('input', function () { input.rows = Math.min(6, Math.max(1, input.value.split('\n').length)); });
  document.addEventListener('keydown', function (ev) {
    if ((ev.ctrlKey || ev.metaKey) && (ev.key === 'i' || ev.key === 'I') && !ev.altKey) { ev.preventDefault(); setOpen(panel.hidden); return; }
    if (panel.hidden) return;
    if (ev.key === 'Escape') { setOpen(false); return; }
    if (ev.key === 'Tab') {                                   // focus stays inside the open panel
      var f = focusables(); if (!f.length) return;
      if (ev.shiftKey && document.activeElement === f[0]) { f[f.length - 1].focus(); ev.preventDefault(); }
      else if (!ev.shiftKey && document.activeElement === f[f.length - 1]) { f[0].focus(); ev.preventDefault(); }
    }
  });
  root.hidden = false;
  setLang(lang);
  if (!localStorage.getItem('guide_seen')) { var dot = $('guide-dot'); if (dot) dot.hidden = false; localStorage.setItem('guide_seen', '1'); }
  if (sessionStorage.getItem('guide_open') === '1') setOpen(true);

  // ---------- the page "Feedback" tab
  var tab = $('fbtab'), card = $('fbcard'), choice = '';
  if (tab && card) {
    tab.hidden = false;
    function cardOpen(o) { card.hidden = !o; tab.setAttribute('aria-expanded', o ? 'true' : 'false'); if (o) card.querySelector('.fb-yes').focus(); else tab.focus(); }
    tab.addEventListener('click', function () { cardOpen(card.hidden); });
    card.querySelectorAll('[data-helpful]').forEach(function (b) {
      b.addEventListener('click', function () { choice = b.getAttribute('data-helpful'); card.querySelectorAll('[data-helpful]').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); }); });
    });
    $('fb-cancel').addEventListener('click', function () { cardOpen(false); });
    card.addEventListener('keydown', function (e) { if (e.key === 'Escape') cardOpen(false); });
    $('fb-send').addEventListener('click', function () {
      var msg = $('fb-msg');
      if (!choice) { msg.textContent = 'Choose Yes or No.'; return; }
      post('/feedback/page', {helpful: choice, comment: $('fb-c').value, path: location.pathname, include_url: $('fb-url').checked ? '1' : '0'})
        .then(function (r) { return r.json(); }).then(function (r) { msg.textContent = r.text; if (r.ok) { $('fb-c').value = ''; setTimeout(function () { cardOpen(false); }, 1200); } });
    });
  }
})();
