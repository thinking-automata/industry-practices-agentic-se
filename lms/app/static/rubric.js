// 2.12.4 (Q-2): click-to-score. Choosing a level per criterion adds the points and fills the grade (scaled to the assignment).
(function () {
  var box = document.querySelector('.rubscore');
  if (!box) return;
  var form = box.closest('form'), grade = form && form.querySelector('input[name=grade]'), out = box.querySelector('[data-rubtotal]');
  var max = parseFloat(box.dataset.max) || 0, rawMax = parseFloat(box.dataset.rawMax) || 0;
  function update(fill) {
    var sets = box.querySelectorAll('fieldset.rubcrit'), raw = 0, done = 0;
    sets.forEach(function (fs) {
      var c = fs.querySelector('input[type=radio]:checked');
      fs.classList.toggle('picked', !!c);
      if (c) { raw += parseFloat(c.dataset.points) || 0; done += 1; }
    });
    var mark = rawMax ? Math.round(raw / rawMax * max * 100) / 100 : 0;
    if (done === sets.length && sets.length) {
      out.textContent = 'Total ' + raw + ' / ' + rawMax + ' = ' + mark + ' of ' + max + ' marks.';
      if (fill && grade) grade.value = mark;
    } else {
      out.textContent = done + ' of ' + sets.length + ' criteria scored (' + raw + ' points so far).';
    }
  }
  box.addEventListener('change', function () { update(true); });
  update(false);
})();
