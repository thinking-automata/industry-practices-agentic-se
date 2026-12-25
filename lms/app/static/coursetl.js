/* 2.15.0: the interactive course timeline (students: To do; teachers: Teacher › Timeline).
   Data comes from <script type="application/json" id="ctl-data"> (built and translated on the server; see app/coursetl.py), so this
   file holds no words of its own. Positions are days from the first teaching day. Everything is written with textContent.
   The bar: one segment per week (click jumps there); striped bands for holidays and the exam period; a dot button per dated item;
   week ticks; span brackets; a draggable needle (role=slider: ←/→ half a week, Home/End the ends) that starts at today; and a card
   for the week under the needle. Without this script the grouped list under it is the whole page. */
(function () {
  'use strict';
  var src = document.getElementById('ctl-data'), root = document.getElementById('ctl');
  if (!src || !root) return;
  var D = JSON.parse(src.textContent), X = D.text || {};
  var TOTAL = D.total, STEP = 3.5;
  if (!TOTAL || !D.phases.length) return;
  var START = new Date(D.start + 'T00:00:00');
  var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  function el(tag, cls, text, parent) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; if (parent) parent.appendChild(e); return e; }
  function pct(a) { return (a / TOTAL * 100) + '%'; }
  function colour(c) { return 'var(' + c + ')'; }

  root.hidden = false;
  var legend = root.querySelector('.ctl-legend'), scroller = root.querySelector('.ctl-scroller'), track = root.querySelector('.ctl-track'),
      bar = root.querySelector('.ctl-bar'), ticks = root.querySelector('.ctl-ticks'), needle = root.querySelector('.ctl-needle'),
      flag = root.querySelector('.ctl-flag'), card = root.querySelector('.ctl-card'), pointer = root.querySelector('.ctl-pointer');

  // legend: the weeks, the exam period, the striped bands, the dots
  function key(swatch, text) { var s = el('span', null, null, legend); var i = el('i', swatch, null, s); s.appendChild(document.createTextNode(text)); return i; }
  key('ctl-key-weeks', X.legend_weeks);
  if (D.phases.some(function (p) { return !p.week; })) key('ctl-key-exam', X.legend_exam);
  if (D.bands.length) key('ctl-key-band', X.legend_holiday);
  if (D.milestones.length) key('ctl-key-dot', X.legend_ms);

  D.bands.forEach(function (b) {
    var d = el('div', 'ctl-band'); d.style.left = pct(b.from); d.style.width = pct(Math.max(0.6, b.to - b.from));
    el('b', null, b.label, d); d.title = b.label; track.insertBefore(d, bar);
  });
  D.phases.forEach(function (p) {
    var s = el('div', 'ctl-seg', null, bar); s.style.width = pct(p.to - p.from); s.style.background = colour(p.colour); s.title = p.title;
    if (p.week) el('span', null, String(p.week), s);
    s.addEventListener('click', function (e) { e.stopPropagation(); setPos((p.from + p.to) / 2); });
  });
  if (D.today > 0 && D.today < TOTAL) {
    var td = el('div', 'ctl-today', null, track); td.style.left = pct(D.today); el('span', null, X.today, td);
  }
  // 2.15.1: dots closer than 24 px (WCAG 2.5.8) share one dot; its name lists every item and its label shows the first with "+N"
  var marks = [];
  function buildMarks() {
    marks.forEach(function (k) { k.line.remove(); k.dot.remove(); k.lb.remove(); });
    marks = [];
    var tw = track.getBoundingClientRect().width, groups = [];
    D.milestones.forEach(function (m) {
      var x = tw * m.at / TOTAL, g = groups[groups.length - 1];
      if (g && x - g.x < 24) g.items.push(m); else groups.push({ x: x, items: [m] });
    });
    groups.forEach(function (g) {
      var m = g.items[0], n = g.items.length;
      var line = el('div', 'ctl-ms', null, track); line.style.left = pct(m.at);
      var st = g.items.some(function (i) { return i.state === 'overdue' || i.state === 'revise'; }) ? 'overdue' : m.state;
      var dot = el('button', 'ctl-msdot ctl-st-' + st, null, track); dot.type = 'button'; dot.style.left = pct(m.at);
      var name = g.items.map(function (i) { return i.name + ', ' + i.date; }).join('; ');
      dot.setAttribute('aria-label', name); dot.title = name;
      dot.addEventListener('click', function () { setPos(Math.min(TOTAL - 0.01, m.at)); });
      var lb = el('div', 'ctl-mslabel', null, track); lb.style.left = pct(m.at);
      el('strong', null, m.name + (n > 1 ? ' +' + (n - 1) : ''), lb); lb.appendChild(document.createTextNode(m.date));
      marks.push({ m: m, line: line, dot: dot, lb: lb });
    });
  }
  buildMarks();
  // 2.15.1: labels on three staggered levels, placed from their real rendered boxes (name and date together, at the real font
  // size; Bangla is taller). The level spacing follows the tallest label, and everything under the labels (ticks, brackets, the
  // track height) moves down with it. A label takes the first level with room; when none has room it is left out (its dot keeps
  // the name for screen readers and as a tooltip, and the card lists it). Run again once the fonts have loaded and on resize.
  var BASE = 120, LINE_TOP = 52;
  function layoutLabels() {
    var tw = track.getBoundingClientRect().width, ends = [-1e9, -1e9, -1e9], hmax = 0;
    marks.forEach(function (k) { k.lb.hidden = false; k.lb.style.top = BASE + 'px'; hmax = Math.max(hmax, k.lb.getBoundingClientRect().height); });
    var gap = Math.ceil(hmax) + 8;
    marks.forEach(function (k) {
      var r = k.lb.getBoundingClientRect(), x = tw * k.m.at / TOTAL, left = x - r.width / 2, lv = -1;
      for (var i = 0; i < 3; i++) if (ends[i] + 10 <= left) { lv = i; break; }
      if (lv < 0) { k.lb.hidden = true; k.line.style.height = (BASE - LINE_TOP - 4) + 'px'; return; }
      ends[lv] = left + r.width;
      var top = BASE + lv * gap;
      k.lb.style.top = top + 'px'; k.line.style.height = (top - LINE_TOP - 2) + 'px';
    });
    var tickTop = BASE + 3 * gap + 6, spanTop = tickTop + 56;
    ticks.style.top = tickTop + 'px';
    track.querySelectorAll('.ctl-span').forEach(function (sp) { sp.style.top = spanTop + 'px'; });
    track.style.height = (spanTop + 32) + 'px';
  }
  D.ticks.forEach(function (t) {
    var d = el('div', 'ctl-tick', null, ticks); d.style.left = pct(t.at);
    el('span', null, t.top, d); el('span', 'ctl-tickw', t.bottom, d);
  });
  D.spans.forEach(function (sp) {
    var d = el('div', 'ctl-span ctl-span-' + sp.kind, sp.label, track); d.style.left = pct(sp.from); d.style.width = pct(sp.to - sp.from);
  });
  needle.setAttribute('aria-label', X.slider); needle.setAttribute('aria-valuemin', '0'); needle.setAttribute('aria-valuemax', String(TOTAL));

  var pos = D.today, current = -1;
  function phaseAt(a) { for (var i = 0; i < D.phases.length; i++) if (a >= D.phases[i].from && a < D.phases[i].to) return i; return a < D.phases[0].from ? 0 : D.phases.length - 1; }
  function dayLabel(a) {
    var d = new Date(START.getFullYear(), START.getMonth(), START.getDate() + Math.floor(a));   // local calendar days, no DST drift
    return ('0' + d.getDate()).slice(-2) + ' ' + D.months[d.getMonth()];
  }
  function fill(p) {
    card.style.setProperty('--phase', colour(p.colour));
    card.querySelector('.ctl-title').textContent = p.title;
    card.querySelector('.ctl-when').textContent = p.when;
    card.querySelector('.ctl-chip').textContent = p.chip;
    var ol = card.querySelector('.ctl-points'); ol.textContent = '';
    p.points.forEach(function (x) {
      var li = el('li', 'ctl-pt-' + x.state, null, ol), body = el('span', null, null, li);
      var a = el('a', null, x.text, body); a.href = x.url;
      if (x.when) el('span', 'ctl-ptwhen', x.when, body);
      el('span', 'ctl-state ctl-state-' + x.state, x.label, body);
    });
    var empty = card.querySelector('.ctl-empty'); empty.textContent = X.empty; empty.hidden = p.points.length > 0;
    var tags = card.querySelector('.ctl-tags'); tags.textContent = '';
    p.tags.forEach(function (t) { el('span', 'ctl-tag', t, tags); });
    if (D.questions && D.role === 'teacher') { var q = el('a', 'ctl-tag ctl-q', D.questions.text, tags); q.href = D.questions.url; }
    var more = card.querySelector('.ctl-more'); more.textContent = '';
    if (p.link) { var l = el('a', null, p.link.text + ' →', more); l.href = p.link.url; }
    if (!still) { card.classList.remove('ctl-fade'); void card.offsetWidth; card.classList.add('ctl-fade'); }
  }
  function render() {
    needle.style.left = pct(pos);
    var i = phaseAt(pos), p = D.phases[i];
    flag.textContent = p.flag + ' · ' + dayLabel(pos);
    needle.setAttribute('aria-valuenow', pos.toFixed(1)); needle.setAttribute('aria-valuetext', flag.textContent);
    var tr = track.getBoundingClientRect(), cr = card.getBoundingClientRect();
    var x = tr.left + tr.width * pos / TOTAL - cr.left; pointer.style.left = Math.max(22, Math.min(cr.width - 22, x)) + 'px';
    if (i !== current) { current = i; fill(p); }
  }
  function setPos(a) { pos = Math.max(0, Math.min(TOTAL - 0.01, a)); render(); }
  function fromEvent(e) { var r = track.getBoundingClientRect(); return (e.clientX - r.left) / r.width * TOTAL; }
  var dragging = false;
  needle.addEventListener('pointerdown', function (e) { dragging = true; needle.setPointerCapture(e.pointerId); e.preventDefault(); });
  needle.addEventListener('pointermove', function (e) { if (dragging) setPos(fromEvent(e)); });
  needle.addEventListener('pointerup', function () { dragging = false; });
  needle.addEventListener('pointercancel', function () { dragging = false; });
  bar.addEventListener('pointerdown', function (e) { setPos(fromEvent(e)); });
  needle.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowRight' || e.key === 'ArrowUp') { setPos(pos + STEP); e.preventDefault(); }
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') { setPos(pos - STEP); e.preventDefault(); }
    else if (e.key === 'Home') { setPos(0); e.preventDefault(); }
    else if (e.key === 'End') { setPos(TOTAL - 0.01); e.preventDefault(); }
    else if (e.key === 'PageUp') { setPos(pos + 7); e.preventDefault(); }
    else if (e.key === 'PageDown') { setPos(pos - 7); e.preventDefault(); }
  });
  window.addEventListener('resize', function () { buildMarks(); layoutLabels(); render(); });
  layoutLabels();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { layoutLabels(); render(); });
  scroller.addEventListener('scroll', render);
  render();
  // start with today in view (phones and narrow windows scroll sideways)
  var tw = track.getBoundingClientRect().width, sw = scroller.clientWidth;
  if (tw > sw) scroller.scrollLeft = Math.max(0, tw * pos / TOTAL - sw / 2);
  render();
})();
