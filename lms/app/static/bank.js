/* 2.11.8 (QW-8): the teacher's comment bank on every feedback box marked data-bank. "Comment bank" lists your saved
   comments (search, insert, delete); typing "#" then a word searches them; "Save to bank" keeps the selected text (or the
   whole box). Inserted text is plain text in the box: you can still change it before saving the feedback. */
(function () {
  'use strict';
  var boxes = document.querySelectorAll('textarea[data-bank]');
  if (!boxes.length) return;

  function csrfOf(ta) {
    var f = ta.form && ta.form.querySelector('input[name=csrf]');
    return f ? f.value : '';
  }
  function post(ta, url, fields) {
    var fd = new URLSearchParams(); fd.set('csrf', csrfOf(ta));
    for (var k in fields) fd.set(k, fields[k]);
    return fetch(url, {method: 'POST', credentials: 'same-origin',
      headers: {'X-CSRF-Token': csrfOf(ta), 'Content-Type': 'application/x-www-form-urlencoded'}, body: fd});
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e;
  }

  Array.prototype.forEach.call(boxes, function (ta, n) {
    var bar = el('div', 'bankbar');
    var open = el('button', 'btn small secondary', 'Comment bank ▾'); open.type = 'button';
    open.setAttribute('aria-expanded', 'false'); open.setAttribute('aria-controls', 'bankpanel' + n);
    var save = el('button', 'btn small secondary', 'Save to bank'); save.type = 'button';
    var hint = el('span', 'small muted', 'Tip: type # and a word to search your comments.');
    var status = el('span', 'small bankstatus'); status.setAttribute('role', 'status');
    bar.appendChild(open); bar.appendChild(save); bar.appendChild(hint); bar.appendChild(status);
    var panel = el('div', 'bankpanel'); panel.id = 'bankpanel' + n; panel.hidden = true;
    var search = el('input', 'banksearch'); search.type = 'search'; search.placeholder = 'Search my comments';
    search.setAttribute('aria-label', 'Search my comments');
    var list = el('ul', 'banklist');
    panel.appendChild(search); panel.appendChild(list);
    ta.insertAdjacentElement('afterend', bar);
    bar.insertAdjacentElement('afterend', panel);

    var hashStart = -1;            // where a "#word" being typed starts, or -1

    function say(t) { status.textContent = t; setTimeout(function () { if (status.textContent === t) status.textContent = ''; }, 4000); }

    function load(q) {
      fetch('/bank/comments?q=' + encodeURIComponent(q || ''), {credentials: 'same-origin'})
        .then(function (r) { return r.json(); })
        .then(function (d) { render(d.comments || [], q); })
        .catch(function () { list.textContent = ''; list.appendChild(el('li', 'muted small', 'Could not load your comments.')); });
    }

    function render(items, q) {
      list.textContent = '';
      if (!items.length) {
        list.appendChild(el('li', 'muted small', q ? 'No saved comment matches "' + q + '".' : 'Your bank is empty. Write a comment, then press "Save to bank".'));
        return;
      }
      items.forEach(function (c) {
        var li = el('li');
        var use = el('button', 'bankuse', c.text); use.type = 'button'; use.title = 'Insert this comment';
        use.addEventListener('click', function () { insert(c); });
        var del = el('button', 'bankdel', '×'); del.type = 'button'; del.setAttribute('aria-label', 'Delete this comment from my bank');
        del.addEventListener('click', function () {
          post(ta, '/bank/comments/' + c.id + '/delete', {}).then(function () { li.remove(); say('Deleted from your bank.'); });
        });
        li.appendChild(use); li.appendChild(del); list.appendChild(li);
      });
    }

    function insert(c) {
      var s = ta.selectionStart, e = ta.selectionEnd;
      if (hashStart >= 0 && hashStart <= s) { s = hashStart; }          // replace the "#word" being typed
      var before = ta.value.slice(0, s), sep = before && !/\s$/.test(before) ? ' ' : '';
      ta.setRangeText(sep + c.text, s, e, 'end');
      hashStart = -1;
      toggle(false);
      ta.focus();
      ta.dispatchEvent(new Event('input', {bubbles: true}));
      post(ta, '/bank/comments/' + c.id + '/used', {});
      say('Inserted. You can still edit it.');
    }

    function toggle(show, q) {
      panel.hidden = !show; open.setAttribute('aria-expanded', show ? 'true' : 'false');
      if (show) { search.value = q || ''; load(q || ''); }
    }

    open.addEventListener('click', function () { hashStart = -1; toggle(panel.hidden); if (!panel.hidden) search.focus(); });
    search.addEventListener('input', function () { load(search.value); });
    save.addEventListener('click', function () {
      var t = ta.value.slice(ta.selectionStart, ta.selectionEnd).trim() || ta.value.trim();
      post(ta, '/bank/comments', {text: t}).then(function (r) { return r.json(); }).then(function (d) {
        say(d.error ? d.error : (d.existed ? 'Already in your bank.' : 'Saved to your bank.'));
        if (!panel.hidden) load(search.value);
      });
    });
    ta.addEventListener('input', function () {
      var pos = ta.selectionStart, upto = ta.value.slice(0, pos), m = /(^|\s)#([^\s#]*)$/.exec(upto);
      if (m) { hashStart = pos - m[2].length - 1; toggle(true, m[2]); }
      else if (hashStart >= 0) { hashStart = -1; toggle(false); }
    });
    ta.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && !panel.hidden) { hashStart = -1; toggle(false); }
      if (ev.key === 'Enter' && hashStart >= 0 && !panel.hidden) {
        var first = list.querySelector('.bankuse');
        if (first) { ev.preventDefault(); first.click(); }
      }
    });
  });
})();
