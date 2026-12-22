// 2.10 Course setup: the structure table follows "divided into" and "how many" as you change them (CSP: no inline script).
(function () {
  var unit = document.getElementById('un'), count = document.getElementById('nn'), table = document.getElementById('unit-table');
  if (!unit || !count || !table) return;
  var head = document.getElementById('unit-head');
  function rows() { return Array.prototype.slice.call(table.querySelectorAll('tr[data-n]')); }
  function make(n) {
    var tr = document.createElement('tr'); tr.setAttribute('data-n', n);
    var td = document.createElement('td'); td.textContent = n; tr.appendChild(td);
    function cell(input) { var c = document.createElement('td'); c.appendChild(input); tr.appendChild(c); }
    var t = document.createElement('input'); t.type = 'text'; t.name = 'title_' + n; t.maxLength = 120; t.setAttribute('aria-label', 'Title of ' + n); cell(t);
    var v = document.createElement('input'); v.type = 'checkbox'; v.name = 'visible_' + n; v.value = '1'; v.checked = true; v.setAttribute('aria-label', 'Visible ' + n); cell(v);
    var r = document.createElement('input'); r.type = 'date'; r.name = 'release_' + n; r.setAttribute('aria-label', 'Release ' + n); cell(r);
    return tr;
  }
  function sync() {
    var n = Math.max(1, Math.min(52, parseInt(count.value, 10) || 0)), have = rows();
    if (!parseInt(count.value, 10)) return;
    for (var i = have.length + 1; i <= n; i++) { table.querySelector('tbody') ? table.querySelector('tbody').appendChild(make(i)) : table.appendChild(make(i)); }
    rows().forEach(function (r) { r.hidden = +r.getAttribute('data-n') > n; r.querySelectorAll('input').forEach(function (x) { x.disabled = r.hidden; }); });
  }
  function relabel() { head.textContent = unit.value; table.setAttribute('data-unit', unit.value); }
  count.addEventListener('input', sync); count.addEventListener('change', sync); unit.addEventListener('change', relabel);
})();
