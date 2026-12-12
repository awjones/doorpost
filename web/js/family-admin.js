/* Settings > Countdowns, Dinner, Drawing board and Memory verses (app/countdowns.py, dinner.py, notes.py, verses.py).
   Each page draws itself and keeps its own data; admin.js only asks for html(page) and wire(page). */
(function () {
  'use strict';
  var V = {}, LOADING = {};
  var API = { countdowns: 'api/admin/countdowns', dinner: 'api/admin/dinner', drawing: 'api/admin/notes', verses: 'api/admin/verses' };

  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function api(method, url, body) {
    var opts = { method: method, credentials: 'same-origin', headers: {} };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw new Error(j.detail || ('Error ' + r.status)); return j; });
    });
  }
  function toast(msg, bad) {
    var el = document.getElementById('toast');
    if (!el) return;
    el.textContent = msg; el.className = bad ? 'bad' : ''; el.style.display = 'block';
    clearTimeout(toast.t);
    toast.t = setTimeout(function () { el.style.display = 'none'; }, bad ? 7000 : 2800);
  }
  function f(label, html) { return '<label class="f">' + label + html + '</label>'; }
  function root() { return document.getElementById('fa-root'); }
  function card(title, help, body) { return '<section class="card"><h2>' + title + '</h2>' + (help ? '<p class="help">' + help + '</p>' : '') + body + '</section>'; }
  function loading(title) { return card(title, '<span class="spin" aria-hidden="true"></span> Loading…', ''); }

  // ---------------- Countdowns ----------------
  function countdownsPage() {
    var v = V.countdowns;
    if (!v) return loading('Countdowns');
    var rows = v.items.map(function (it, i) {
      var past = it.date < v.today;
      return '<div class="row fa-row' + (past ? ' fa-past' : '') + '">' + f('Countdown to', '<input type="text" data-cd="title" data-i="' + i + '" value="' + esc(it.title) + '" maxlength="60" placeholder="Beach trip">') +
        f('Date', '<input type="date" data-cd="date" data-i="' + i + '" value="' + esc(it.date) + '">') +
        '<button class="btn quiet" data-fa="cd-del" data-i="' + i + '">Remove</button>' + (past ? '<span class="help">Past</span>' : '') + '</div>';
    }).join('');
    var prev = v.preview.length ? '<ul class="fa-list">' + v.preview.map(function (c) {
      return '<li><b>' + esc(c.label) + '</b> ' + esc(c.title) + ' <span class="help">' + esc(c.when) + (c.kind === 'custom' ? ' · yours' : c.kind === 'birthday' ? ' · birthday' : '') + '</span></li>';
    }).join('') + '</ul>' : '<p class="help">Nothing in the next ' + v.days_ahead + ' days yet.</p>';
    return card('Countdowns', 'The Today screen’s <b>Coming up</b> panel counts down to the next few days that matter: family birthdays (Settings › Family), ' +
      'the holidays you picked and your starred events (Settings › Special days), and your own dates below.',
      '<div class="row">' + f('How far ahead to look (days)', '<input type="number" data-cd-days min="7" max="366" value="' + v.days_ahead + '">') + '</div>' +
      '<h3 class="fa-h3">Your own countdowns</h3>' + (rows || '<p class="help">None yet. Add a trip, a visit or a first day of school.</p>') +
      '<div class="actions"><button class="btn quiet" data-fa="cd-add">Add a countdown</button><button class="btn primary" data-fa="cd-save">Save countdowns</button></div>') +
      card('What the frame shows now', '', prev);
  }
  function countdownsRead() {
    var r = root(), v = V.countdowns;
    Array.prototype.forEach.call(r.querySelectorAll('[data-cd]'), function (el) { v.items[+el.getAttribute('data-i')][el.getAttribute('data-cd')] = el.value; });
    var d = r.querySelector('[data-cd-days]');
    if (d) v.days_ahead = +d.value || 60;
  }

  // ---------------- Dinner ----------------
  function dinnerPage() {
    var v = V.dinner;
    if (!v) return loading('Dinner');
    var rows = v.days.map(function (d, i) {
      return '<div class="row fa-row">' + f(esc(d.label), '<input type="text" data-dn="' + i + '" value="' + esc(d.title) + '" maxlength="60" placeholder="' +
        esc(d.calendar ? 'From the calendar: ' + d.calendar : 'Not planned') + '"' + (i < 7 ? '' : ' class="fa-later"') + '>') +
        (d.by === 'frame' && d.title ? '<span class="help">set on the frame</span>' : '') + '</div>';
    }).join('');
    return card('Tonight’s dinner', 'The Today screen shows tonight’s dinner next to tomorrow’s first event. Anyone at the frame can tap it to set it. ' +
      'Plan ahead here, or put an event called <b>Dinner: Tacos</b> on a family calendar and it shows by itself. Leave a day empty to use the calendar.',
      rows + '<div class="actions"><button class="btn primary" data-fa="dn-save">Save the plan</button></div>') +
      (v.recent.length ? card('Your usual meals', 'One tap away on the frame’s dinner keyboard.', '<p>' + v.recent.map(esc).join(' · ') + '</p>') : '');
  }

  // ---------------- Drawing board ----------------
  function drawingPage() {
    var v = V.drawing;
    if (!v) return loading('Drawing board');
    var grid = v.notes.length ? '<div class="fa-notes">' + v.notes.map(function (n) {
      var on = n.id === v.pinned;
      return '<figure class="fa-note' + (on ? ' on' : '') + '"><img src="' + esc(n.url) + '" alt="" loading="lazy"><figcaption>' + esc((n.who ? n.who + ' · ' : '') + n.when) +
        (on ? ' · <b>pinned</b>' : '') + '</figcaption><div class="row">' +
        (on ? '' : '<button class="btn quiet" data-fa="nt-pin" data-id="' + esc(n.id) + '">Pin</button>') +
        '<a class="btn quiet" href="' + esc(n.url) + '" download="drawing-' + esc(n.id) + '.png">Download</a>' +
        '<button class="btn danger" data-fa="nt-del" data-id="' + esc(n.id) + '">Remove</button></div></figure>';
    }).join('') + '</div>' : '<p class="help">No drawings yet. Tap <b>Notes</b> on the frame’s Today screen, then <b>Draw a note</b>.</p>';
    return card('Drawing board', 'Notes and drawings made on the frame with a finger. The newest is pinned to the Today screen’s <b>Notes</b> panel until someone pins another. ' +
      'The frame keeps the newest ' + v.keep + '; older ones go by themselves (download any you want to keep).', grid);
  }

  // ---------------- Memory verses ----------------
  function versesPage() {
    var v = V.verses;
    if (!v) return loading('Memory verses');
    var who = v.everyone.map(function (p) {
      return '<label class="f check"><input type="checkbox" data-vp="' + esc(p.slug) + '"' + (p.on ? ' checked' : '') + '> ' + esc(p.name) + '</label>';
    }).join('');
    var items = v.items.map(function (it, i) {
      var qa = it.kind === 'qa';
      return '<div class="fa-item"><div class="row">' +
        f('Kind', '<select data-vi="kind" data-i="' + i + '"><option value="verse"' + (qa ? '' : ' selected') + '>Bible verse</option><option value="qa"' + (qa ? ' selected' : '') + '>Catechism question</option></select>') +
        (qa ? f('Question', '<input type="text" data-vi="question" data-i="' + i + '" value="' + esc(it.question) + '" maxlength="200">')
          : f('Reference', '<input type="text" data-vi="ref" data-i="' + i + '" value="' + esc(it.ref) + '" maxlength="60" placeholder="John 3:16">')) +
        (qa ? f('Reference (optional)', '<input type="text" data-vi="ref" data-i="' + i + '" value="' + esc(it.ref) + '" maxlength="60">') :
          '<button class="btn quiet" data-fa="vi-look" data-i="' + i + '">Fill in the BSB</button>') +
        '<span class="fa-move"><button class="btn quiet" data-fa="vi-up" data-i="' + i + '"' + (i ? '' : ' disabled') + ' aria-label="Move up">▲</button>' +
        '<button class="btn quiet" data-fa="vi-down" data-i="' + i + '"' + (i < v.items.length - 1 ? '' : ' disabled') + ' aria-label="Move down">▼</button>' +
        '<button class="btn danger" data-fa="vi-del" data-i="' + i + '">Remove</button></span></div>' +
        f(qa ? 'Answer' : 'Words', '<textarea data-vi="text" data-i="' + i + '" rows="2" maxlength="600">' + esc(it.text) + '</textarea>') + '</div>';
    }).join('');
    var prog = '<table class="fa-table"><tr><th>Who</th><th>Known</th><th>Started</th><th>Up today</th><th></th></tr>' + v.everyone.filter(function (p) { return p.on; }).map(function (p) {
      return '<tr><td>' + esc(p.name) + '</td><td>' + p.known + '</td><td>' + p.started + '</td><td>' + p.due + '</td>' +
        '<td><button class="btn quiet" data-fa="vp-reset" data-slug="' + esc(p.slug) + '" data-name="' + esc(p.name) + '"' + (p.started ? '' : ' disabled') + '>Start over</button></td></tr>';
    }).join('') + '</table>';
    return card('Memory verses', 'One list for the whole family, learned in order. Each person gets one new item at a time; after that, each one they say right comes back ' +
      'a little later (1, 2, 4, 8, 16, 32, then every 60 days), and <b>Not yet</b> brings it back tomorrow. On the frame: <b>Verse</b> on the Today screen, then tap a name. ' +
      (v.starter ? 'This is the starter list of 16 verses from the Berean Standard Bible. Change it any way you like.' : ''),
      '<h3 class="fa-h3">Who practices</h3><div class="row">' + who + '</div>' +
      '<h3 class="fa-h3">The list (' + v.items.length + ')</h3>' + items +
      '<div class="actions"><button class="btn quiet" data-fa="vi-add" data-kind="verse">Add a verse</button><button class="btn quiet" data-fa="vi-add" data-kind="qa">Add a catechism question</button>' +
      '<button class="btn primary" data-fa="vi-save">Save the list</button></div>' +
      '<p class="help">“Fill in the BSB” works for the verses Doorpost has built in. For others, paste the words from your Bible. ' +
      'Editing a verse keeps everyone’s progress on it; removing one drops it from everyone’s reviews.</p>') +
      card('How everyone is doing', 'Known means said right four times in a row, spaced out.', prog);
  }
  function versesRead() {
    var r = root(), v = V.verses;
    Array.prototype.forEach.call(r.querySelectorAll('[data-vi]'), function (el) { v.items[+el.getAttribute('data-i')][el.getAttribute('data-vi')] = el.value; });
    v.everyone.forEach(function (p) { var cb = r.querySelector('[data-vp="' + p.slug + '"]'); if (cb) p.on = cb.checked; });
  }

  // ---------------- shared ----------------
  var PAGES = { countdowns: countdownsPage, dinner: dinnerPage, drawing: drawingPage, verses: versesPage };
  function paint(page) {
    var r = root();
    if (!r) return;
    var keep = window.scrollY;
    r.innerHTML = PAGES[page]();
    window.scrollTo(0, keep);
  }
  function load(page) {
    if (LOADING[page]) return;
    LOADING[page] = true;
    api('GET', API[page]).then(function (v) { LOADING[page] = false; V[page] = v; paint(page); })
      .catch(function (e) { LOADING[page] = false; var r = root(); if (r) r.innerHTML = card('Something went wrong', '', '<p class="result bad">' + esc(e.message) + '</p>'); });
  }
  function saved(page, msg) { return function (v) { V[page] = v; paint(page); toast(msg); }; }
  function failed(e) { toast(e.message, true); }

  function onClick(page, e) {
    var t = e.target.closest('[data-fa]');
    if (!t) return;
    e.preventDefault();
    var a = t.getAttribute('data-fa'), i = +t.getAttribute('data-i');
    if (page === 'countdowns') {
      countdownsRead();
      var c = V.countdowns;
      if (a === 'cd-add') { c.items.push({ title: '', date: c.today }); paint(page); }
      else if (a === 'cd-del') { c.items.splice(i, 1); paint(page); }
      else if (a === 'cd-save') api('PUT', API.countdowns, { days_ahead: c.days_ahead, items: c.items }).then(saved(page, 'Countdowns saved'), failed);
    } else if (page === 'dinner' && a === 'dn-save') {
      var days = V.dinner.days.map(function (d, k) { var el = root().querySelector('[data-dn="' + k + '"]'); return { date: d.date, title: el ? el.value : d.title }; });
      api('PUT', API.dinner, { days: days }).then(saved(page, 'Dinner plan saved'), failed);
    } else if (page === 'drawing') {
      var id = t.getAttribute('data-id');
      if (a === 'nt-pin') api('POST', API.drawing + '/' + encodeURIComponent(id) + '/pin').then(function () { load(page); toast('Pinned to Today'); }, failed);
      else if (a === 'nt-del' && confirm('Remove this drawing? It’s gone for good (download it first to keep a copy).')) {
        api('DELETE', API.drawing + '/' + encodeURIComponent(id)).then(saved(page, 'Drawing removed'), failed);
      }
    } else if (page === 'verses') {
      versesRead();
      var v = V.verses, it;
      if (a === 'vi-add') { v.items.push({ id: '', kind: t.getAttribute('data-kind'), ref: '', text: '', question: '' }); paint(page); }
      else if (a === 'vi-del') { v.items.splice(i, 1); paint(page); }
      else if (a === 'vi-up' || a === 'vi-down') {
        var j = a === 'vi-up' ? i - 1 : i + 1;
        it = v.items[i]; v.items[i] = v.items[j]; v.items[j] = it; paint(page);
      }
      else if (a === 'vi-look') {
        it = v.items[i];
        if (!it.ref.trim()) { toast('Type the reference first, like John 3:16', true); return; }
        api('GET', API.verses + '/lookup?ref=' + encodeURIComponent(it.ref)).then(function (r) { it.text = r.text; paint(page); toast('Filled in from the BSB'); }, failed);
      }
      else if (a === 'vi-save') {
        api('PUT', API.verses, { items: v.items, people: v.everyone.filter(function (p) { return p.on; }).map(function (p) { return p.slug; }) })
          .then(saved(page, 'Memory verses saved'), failed);
      }
      else if (a === 'vp-reset' && confirm('Start ' + t.getAttribute('data-name') + ' over from the first verse? Their progress is cleared.')) {
        api('POST', API.verses + '/start-over/' + encodeURIComponent(t.getAttribute('data-slug'))).then(saved(page, 'Started over'), failed);
      }
    }
  }

  window.FamilyAdmin = {
    pages: ['countdowns', 'dinner', 'drawing', 'verses'],
    html: function (page) { return '<div id="fa-root">' + (V[page] ? PAGES[page]() : loading({ countdowns: 'Countdowns', dinner: 'Dinner', drawing: 'Drawing board', verses: 'Memory verses' }[page])) + '</div>'; },
    wire: function (page) {
      var r = root();
      if (!r) return;
      if (!V[page]) load(page);
      if (r.getAttribute('data-wired')) return;
      r.setAttribute('data-wired', '1');
      r.addEventListener('click', function (e) { onClick(page, e); });
    }
  };
})();
