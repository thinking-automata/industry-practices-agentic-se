/* Small self-hosted chart library for the course LMS (no CDN, no dependencies).
   <div class="chart" data-chart="bar|line" data-title="..."><script type="application/json">{"labels": [...], "series": [{"name": "...", "values": [...]}], "notes": [...]}</script></div>
   Draws an SVG with axes, hover tooltips, a legend that hides/shows series, and a data table for screen readers. */
(function () {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg';
  var NCOL = 5;   // 2.14.0: series colours come from style.css (.c-f0…4 fill, .c-k0…4 line, .c-t0…4 text), so they follow the theme
  function el(tag, attrs, parent) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function niceMax(v) {
    if (v <= 0) return 1;
    var p = Math.pow(10, Math.floor(Math.log10(v))), n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
  }
  function draw(box) {
    var src = box.querySelector('script[type="application/json"]');
    if (!src) return;
    var data = JSON.parse(src.textContent), kind = box.getAttribute('data-chart') || 'bar';
    var title = box.getAttribute('data-title') || '';
    var hidden = {};
    var W = 640, H = 260, L = 48, R = 12, T = 16, B = 46;
    var wrap = document.createElement('div');
    var legend = document.createElement('div');
    legend.className = 'legend';
    var tip = document.createElement('div');
    tip.className = 'tip';
    box.appendChild(legend); box.appendChild(wrap); box.appendChild(tip);
    function render() {
      wrap.innerHTML = '';
      var svg = el('svg', {viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': title}, wrap);
      var series = data.series.filter(function (s) { return !hidden[s.name]; });
      var all = [0].concat.apply([], series.map(function (s) { return s.values; }));
      var max = data.max || niceMax(Math.max.apply(null, all));
      if (all.every(function (v) { return v === Math.round(v); }) && max < 4) max = 4;   // whole counts: whole ticks
      var n = data.labels.length, pw = W - L - R, ph = H - T - B;
      for (var g = 0; g <= 4; g++) {
        var y = T + ph - ph * g / 4;
        el('line', {x1: L, x2: W - R, y1: y, y2: y, class: 'c-grid'}, svg);
        var t = el('text', {x: L - 6, y: y + 4, 'text-anchor': 'end', 'font-size': 12, class: 'c-tick'}, svg);
        t.textContent = +(max * g / 4).toFixed(1);
      }
      el('line', {x1: L, x2: W - R, y1: T + ph, y2: T + ph, class: 'c-axis'}, svg);
      var step = pw / Math.max(1, n);
      data.labels.forEach(function (lab, i) {
        if (n > 16 && i % Math.ceil(n / 16)) return;
        var t = el('text', {x: L + step * (i + 0.5), y: H - B + 16, 'text-anchor': 'middle', 'font-size': 12, class: 'c-tick'}, svg);
        t.textContent = lab;
      });
      function show(ev, text) {
        tip.textContent = text; tip.style.display = 'block';
        var r = box.getBoundingClientRect();
        tip.style.left = (ev.clientX - r.left + 10) + 'px'; tip.style.top = (ev.clientY - r.top - 28) + 'px';
      }
      function hide() { tip.style.display = 'none'; }
      series.forEach(function (s, si) {
        var ci = data.series.indexOf(s) % NCOL;
        if (kind === 'line') {
          var pts = s.values.map(function (v, i) { return [L + step * (i + 0.5), T + ph - ph * v / max]; });
          el('polyline', {points: pts.map(function (p) { return p.join(','); }).join(' '), fill: 'none', class: 'c-k' + ci, 'stroke-width': 2}, svg);
          pts.forEach(function (p, i) {
            var c = el('circle', {cx: p[0], cy: p[1], r: 5, class: 'c-f' + ci, tabindex: 0}, svg);
            var text = s.name + ' · ' + data.labels[i] + ': ' + s.values[i];
            c.addEventListener('mousemove', function (ev) { show(ev, text); });
            c.addEventListener('mouseleave', hide);
            el('title', {}, c).textContent = text;
          });
        } else {
          var bw = step * 0.8 / series.length;
          s.values.forEach(function (v, i) {
            var x = L + step * i + step * 0.1 + bw * si, h = ph * v / max;
            var r = el('rect', {x: x, y: T + ph - h, width: Math.max(1, bw - 2), height: h, class: 'c-f' + ci, tabindex: 0}, svg);
            var text = s.name + ' · ' + data.labels[i] + ': ' + v + (data.notes && data.notes[i] ? ' — ' + data.notes[i] : '');
            r.addEventListener('mousemove', function (ev) { show(ev, text); });
            r.addEventListener('mouseleave', hide);
            el('title', {}, r).textContent = text;
          });
        }
      });
    }
    legend.innerHTML = '';
    data.series.forEach(function (s, i) {
      var b = document.createElement('button');
      b.type = 'button';
      var sq = document.createElement('span');   // the coloured square carries the series colour; the name stays in the text colour (AA)
      sq.className = 'c-t' + (i % NCOL); sq.setAttribute('aria-hidden', 'true'); sq.textContent = '■ ';
      b.appendChild(sq); b.appendChild(document.createTextNode(s.name));
      b.setAttribute('aria-pressed', 'true');
      b.addEventListener('click', function () {
        hidden[s.name] = !hidden[s.name];
        b.classList.toggle('off', !!hidden[s.name]);
        b.setAttribute('aria-pressed', hidden[s.name] ? 'false' : 'true');
        render();
      });
      legend.appendChild(b);
    });
    render();
    var det = document.createElement('details');
    det.innerHTML = '<summary class="small muted">Data table</summary>';
    var table = document.createElement('table'), head = document.createElement('tr');
    head.innerHTML = '<th></th>';
    data.series.forEach(function (s) { var th = document.createElement('th'); th.textContent = s.name; head.appendChild(th); });
    table.appendChild(head);
    data.labels.forEach(function (lab, i) {
      var tr = document.createElement('tr'), td = document.createElement('td');
      td.textContent = lab; tr.appendChild(td);
      data.series.forEach(function (s) { var c = document.createElement('td'); c.textContent = s.values[i]; tr.appendChild(c); });
      table.appendChild(tr);
    });
    det.appendChild(table);
    box.appendChild(det);
  }
  document.querySelectorAll('.chart[data-chart]').forEach(draw);
})();
