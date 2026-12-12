/* Countdowns, tonight's dinner, timers, the drawing board and memory verses on the frame.
   Plain ES2017 for the frame's Chrome 106 WebView; no emoji (Android 6 shows boxes), only drawn icons.
   app.js hands in its helpers (H) and asks this file for: the Today panels it adds, the dinner line,
   the timer button in the nav, its pop-ups, and its taps. Each piece shows only when its module is on
   (Settings > Modules), which the server also enforces. */
window.FamilyExtras = function (H) {
  'use strict';
  var esc = H.esc, I = H.I, S = H.S;
  var overlay = H.overlay;
  function D() { return H.data(); }
  function now() { return Date.now() + S.skew; }

  // ---------------- Today panels: Coming up · Verse · Notes ----------------
  function tabs() {
    var d = D(), out = [];
    if (H.on('countdowns') && d.countdowns && d.countdowns.length) out.push(['countdowns', 'Coming up']);
    if (H.on('verses') && d.verses) out.push(['verses', 'Verse']);
    if (H.on('drawing') && d.notes) out.push(['notes', 'Notes']);
    return out;
  }
  function panel(tab) {
    if (tab === 'countdowns') return countdownsPanel();
    if (tab === 'verses') return versePanel();
    if (tab === 'notes') return notesPanel();
    return null;
  }

  function countdownsPanel() {
    var list = D().countdowns || [], max = S.tall ? 5 : 4;
    var rows = list.slice(0, max).map(function (c) {
      var num = c.days === 0 ? '<span class="cd-n today">Today</span>' : c.days === 1 ? '<span class="cd-n tmw">Tomorrow</span>'
        : '<span class="cd-n"><b>' + c.days + '</b><small>days</small></span>';
      return '<div class="cd-row' + (c.days <= 1 ? ' soon' : '') + '">' + num +
        '<span class="cd-t"><b>' + I(c.kind === 'birthday' ? 'cake' : c.icon === 'cross' ? 'star' : 'star', 16, 2) + esc(c.title) + '</b>' +
        '<small>' + esc(c.when) + '</small></span></div>';
    }).join('');
    var first = list[0];
    return '<div class="hp-head"><h3>' + (first && first.days > 1 ? esc(first.days + ' days to ' + first.title) : 'Coming up') + '</h3></div>' +
      '<div class="hp-body cd-list">' + rows + '</div>';
  }

  function versePanel() {
    var v = D().verses, c = v.verse;
    var who = v.people.map(function (p) {
      var badge = p.done_today ? '<span class="vb done">' + I('check', 12, 3) + '</span>' : p.due ? '<span class="vb due">' + p.due + '</span>' : '';
      return '<button class="vp-who" data-act="verse-open" data-who="' + esc(p.slug) + '">' + H.av(p, 's') + badge +
        '<span>' + esc(p.name) + '</span></button>';
    }).join('');
    var body = c.kind === 'qa'
      ? '<p class="vq">' + esc(c.question) + '</p><p class="vt">' + esc(c.text) + '</p>'
      : '<p class="vt">' + esc(c.text) + '</p>';
    return '<div class="hp-head"><h3>Memory verse</h3><span class="hp-sync vr">' + esc(c.kind === 'qa' ? 'Catechism' : c.ref) + '</span></div>' +
      '<div class="hp-body vbody">' + body + '</div>' +
      '<div class="vp-row"><span class="vp-lbl">Practice</span>' + who + '</div>';
  }

  function notesPanel() {
    var n = D().notes, p = n.pinned;
    var pic = p ? '<button class="nt-pic" data-act="note-view" data-id="' + esc(p.id) + '"><img src="' + esc(p.url) + '" alt="The pinned drawing"></button>'
      : '<div class="nt-empty">' + I('pencil', 40, 1.4) + '<span>Leave a note or a drawing for the family.</span></div>';
    var cap = p ? esc((p.who ? p.who + ' · ' : '') + p.when) : '';
    return '<div class="hp-head"><h3>' + (p && p.who ? esc(p.who) + '’s note' : 'Notes') + '</h3><span class="hp-sync">' + cap + '</span></div>' +
      '<div class="hp-body nt-body">' + pic + '</div>' +
      '<div class="hp-btns"><button class="btn-primary" data-act="draw-open">' + I('pencil', 20, 2.2) + 'Draw a note</button>' +
      (n.count > 1 ? '<button class="btn-outline" data-act="notes-all">Earlier ' + I('chevron-right', 18, 2.2) + '</button>' : '') + '</div>';
  }

  // ---------------- Tonight's dinner (the line at the bottom of Today) ----------------
  function dinnerLine() {
    var d = D().dinner;
    if (!H.on('dinner') || !d) return '';
    return '<button class="dn-line' + (d.tonight ? '' : ' empty') + '" data-act="dinner-open">' + I('dinner', 18, 2) +
      '<b>Dinner</b>' + (d.tonight ? ' · <i>' + esc(d.tonight) + '</i>' : ' · <i>Tap to add</i>') + '</button>';
  }
  var KEYROWS = ['1234567890', 'QWERTYUIOP', 'ASDFGHJKL', 'ZXCVBNM'];
  function keyboard(okAct, okLabel, can) {
    return '<div class="kb" role="group" aria-label="Keyboard">' + KEYROWS.map(function (row, r) {
      return '<div class="kb-row">' + row.split('').map(function (k) {
        return '<button data-act="lk" data-k="' + k + '">' + k + '</button>';
      }).join('') + (r === 3 ? '<button class="wide" data-act="lk" data-k="del" aria-label="Delete">' + I('delete-key', 24, 1.8) + '</button>' : '') + '</div>';
    }).join('') + '<div class="kb-row"><button class="wide" data-act="lk" data-k="&amp;">&amp;</button><button class="space" data-act="lk" data-k=" ">space</button>' +
      '<button class="wide ok" data-act="' + okAct + '"' + (can ? '' : ' disabled') + '>' + okLabel + '</button></div></div>';
  }
  function renderDinner() {
    var d = D().dinner || { recent: [] }, day = S.dnDay || 'tonight', text = S.addText;
    var have = day === 'tonight' ? d.tonight : d.tomorrow;
    var sugg = (d.recent || []).filter(function (r) { return !text || r.toLowerCase().indexOf(text.trim().toLowerCase()) === 0; }).slice(0, 8);
    overlay.innerHTML = '<div class="sheet ladd dn" role="document"><div class="la-top"><div class="la-input' + (text ? '' : ' empty') + '">' +
      (text ? esc(text) : (have ? esc(have) : 'Type what’s for dinner')) + '<span class="caret"></span></div><button class="btn-ghost" data-act="close">Done</button></div>' +
      '<div class="la-to"><span>Dinner for</span>' + [['tonight', 'Tonight'], ['tomorrow', 'Tomorrow']].map(function (x) {
        return '<button class="chip2 r' + (x[0] === day ? ' sel' : '') + '" data-act="dn-day" data-day="' + x[0] + '">' + x[1] + '</button>';
      }).join('') + (have ? '<button class="chip2 r dn-clear" data-act="dn-clear">Clear ' + esc(have) + '</button>' : '') + '</div>' +
      (sugg.length ? '<div class="la-sugg"><span class="lbl">We’ve had</span>' + sugg.map(function (b) {
        return '<button class="chip2 r" data-act="dn-pick" data-t="' + esc(b) + '">' + esc(b) + '</button>';
      }).join('') + '</div>' : '') +
      '<div class="msg' + (S.addMsg.indexOf('Saved') === 0 ? ' good' : '') + '" role="status">' + esc(S.addMsg) + '</div>' +
      keyboard('dn-go', 'Save', !!text.trim()) + '</div>';
  }
  function dinnerSave(title) {
    var d = D(), day = S.dnDay === 'tomorrow' ? addDay(d.now.slice(0, 10), 1) : d.now.slice(0, 10);
    H.api('POST', 'api/dinner', { title: title, day: day }).then(function (r) {
      if (r._status >= 400) { S.addMsg = r.detail || 'That didn’t work.'; H.renderOverlay(); return; }
      if (d.dinner) d.dinner[S.dnDay === 'tomorrow' ? 'tomorrow' : 'tonight'] = r.title;
      H.closeOverlay(); H.render(); H.toast(r.title ? 'Dinner ' + (S.dnDay === 'tomorrow' ? 'tomorrow' : 'tonight') + ': ' + r.title : 'Dinner cleared');
      H.refresh();
    }).catch(function () { S.addMsg = 'Can’t reach the server.'; H.renderOverlay(); });
  }
  function addDay(iso, n) {
    var t = new Date(iso + 'T12:00:00Z'); t.setUTCDate(t.getUTCDate() + n);
    return t.toISOString().slice(0, 10);
  }

  // ---------------- Timers (kept on this frame; they survive a reload) ----------------
  var PRESETS = [1, 3, 5, 10, 15, 20, 30, 45, 60];
  var NAMES = ['Oven', 'Pasta', 'Eggs', 'Tidy-up', 'Reading', 'Teeth', 'Break', 'Bedtime'];
  function readTimers() { try { return JSON.parse(localStorage.getItem('ff.timers') || '[]') || []; } catch (e) { return []; } }
  function saveTimers() { try { localStorage.setItem('ff.timers', JSON.stringify(S.timers)); } catch (e) { /* not remembered */ } }
  S.timers = readTimers();
  S.tm = { min: 5, name: '' };
  function mmss(ms) {
    var sec = Math.max(0, Math.ceil(ms / 1000)), h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s2 = sec % 60;
    return (h ? h + ':' + (m < 10 ? '0' : '') : '') + m + ':' + (s2 < 10 ? '0' : '') + s2;
  }
  function navButton() {
    if (!H.on('timers')) return '';
    var run = S.timers.filter(function (t) { return !t.rang; }).sort(function (a, b) { return a.ends - b.ends; });
    if (!run.length) return '<button class="tm-nav" data-act="timer-open" aria-label="Timers">' + I('timer', 26, 2) + '</button>';
    var t = run[0];   // the soonest; its name is in the pop-up (the nav has no room for it next to the house line)
    return '<button class="tm-nav on" data-act="timer-open" aria-label="' + esc((t.name || 'Timer') + ' timer') + '">' + I('timer', 22, 2) +
      '<b data-tm-ends="' + t.ends + '">' + mmss(t.ends - now()) + '</b>' +
      (run.length > 1 ? '<small>+' + (run.length - 1) + '</small>' : '') + '</button>';
  }
  function renderTimers() {
    var run = S.timers.slice().sort(function (a, b) { return a.ends - b.ends; });
    var list = run.length ? run.map(function (t) {
      return '<div class="tm-run' + (t.rang ? ' rang' : '') + '"><span class="tm-rn">' + esc(t.name || 'Timer') + '</span>' +
        '<b data-tm-ends="' + t.ends + '">' + (t.rang ? 'Done' : mmss(t.ends - now())) + '</b>' +
        '<button class="chip2" data-act="tm-add" data-id="' + t.id + '">+1 min</button>' +
        '<button class="chip2" data-act="tm-stop" data-id="' + t.id + '">' + (t.rang ? 'Clear' : 'Stop') + '</button></div>';
    }).join('') : '<p class="aside">No timers running.</p>';
    overlay.innerHTML = '<div class="sheet tm-sheet" role="document"><div class="tm-col"><h1>' + I('timer', 34, 1.8) + 'Timers</h1>' +
      '<div class="tm-list">' + list + '</div></div>' +
      '<div class="tm-col"><div class="tm-big">' + (S.tm.min >= 60 ? Math.floor(S.tm.min / 60) + ' hr' + (S.tm.min % 60 ? ' ' + S.tm.min % 60 : '') : S.tm.min + ' min') + '</div>' +
      '<div class="tm-grid">' + PRESETS.map(function (m) {
        return '<button class="chip2' + (m === S.tm.min ? ' sel' : '') + '" data-act="tm-min" data-min="' + m + '">' + (m === 60 ? '1 hr' : m) + '</button>';
      }).join('') + '</div>' +
      '<div class="tm-adj"><button class="chip2" data-act="tm-nudge" data-d="-1">−1</button><button class="chip2" data-act="tm-nudge" data-d="1">+1</button>' +
      '<button class="chip2" data-act="tm-nudge" data-d="5">+5</button></div>' +
      '<div class="lbl">For (optional)</div><div class="tm-names">' + NAMES.map(function (n) {
        return '<button class="chip2 r' + (n === S.tm.name ? ' sel' : '') + '" data-act="tm-name" data-n="' + esc(n) + '">' + esc(n) + '</button>';
      }).join('') + '</div>' +
      '<div class="sheet-actions"><button class="btn-ghost" data-act="close">Close</button><button class="btn-primary" data-act="tm-start">' + I('timer', 20, 2.2) + 'Start ' +
      esc(S.tm.name || 'timer') + '</button></div></div></div>';
  }
  function timerStart() {
    S.timers.push({ id: String(Date.now()), name: S.tm.name, ends: now() + S.tm.min * 60000, total: S.tm.min });
    S.timers = S.timers.slice(-6);
    saveTimers();
    H.toast((S.tm.name || 'Timer') + ': ' + S.tm.min + ' min');
    S.tm = { min: 5, name: '' };
    H.closeOverlay(); H.render();
  }
  // The chime: three soft bells, again every few seconds until someone taps (a frame without a speaker just flashes).
  var AC = null, RING = null;
  function bell() {
    try {
      AC = AC || new (window.AudioContext || window.webkitAudioContext)();
      [0, 0.35, 0.7].forEach(function (at, i) {
        var o = AC.createOscillator(), g = AC.createGain(), t0 = AC.currentTime + at;
        o.type = 'sine'; o.frequency.value = [880, 1175, 1568][i];
        g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(0.35, t0 + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t0 + 1.2);
        o.connect(g); g.connect(AC.destination); o.start(t0); o.stop(t0 + 1.3);
      });
    } catch (e) { /* no sound on this frame */ }
  }
  function ring(t) {
    t.rang = true; saveTimers();
    S.ringing = t.id;
    H.wake();
    S.overlay = 'timerdone'; H.renderOverlay();
    bell(); clearInterval(RING);
    var n = 0;
    RING = setInterval(function () { if (S.overlay !== 'timerdone' || ++n > 20) { clearInterval(RING); return; } bell(); }, 4000);
  }
  function renderTimerDone() {
    var t = S.timers.filter(function (x) { return x.id === S.ringing; })[0] || { name: 'Timer' };
    overlay.innerHTML = '<div class="sheet tm-done" role="alertdialog">' + I('timer', 96, 1.4) +
      '<h1>' + esc(t.name ? t.name + ' is done!' : 'Time’s up!') + '</h1>' +
      '<p class="sub">' + esc((t.total || '') + (t.total ? ' minute' + (t.total === 1 ? '' : 's') : '')) + '</p>' +
      '<div class="sheet-actions"><button class="btn-ghost" data-act="tm-snooze">+1 minute</button><button class="btn-primary" data-act="tm-ok">OK</button></div></div>';
  }
  function tick() {
    var t = now();
    Array.prototype.forEach.call(document.querySelectorAll('[data-tm-ends]'), function (el) {
      var v = mmss(+el.getAttribute('data-tm-ends') - t);
      if (el.textContent !== v && !el.closest('.rang')) el.textContent = v;
    });
    var due = S.timers.filter(function (x) { return !x.rang && x.ends <= t; })[0];
    if (due && S.overlay !== 'timerdone') ring(due);
  }

  // ---------------- The drawing board ----------------
  var INKS = [['#16324F', 'Navy'], ['#C9A55A', 'Gold'], ['#C8102E', 'Red'], ['#2F5E36', 'Green'], ['#1565C0', 'Blue'], ['#7B3F98', 'Purple'], ['#E07A1F', 'Orange'], ['#1F1B16', 'Black']];
  var SIZES = [[4, 'Thin'], [10, 'Medium'], [22, 'Thick']];
  var CW = 1040, CH = 600;    // the drawing itself, in its own pixels
  function drawState() { return S.draw || (S.draw = { ink: INKS[0][0], size: 10, erase: false, strokes: [], cur: null, who: '' }); }
  function people() {
    var v = D().verses, kids = D().kids || [];
    var list = v ? v.people.map(function (p) { return p.name; }) : [];
    kids.forEach(function (k) { if (list.indexOf(k.name) < 0) list.push(k.name); });
    return list;
  }
  function drawTools() {
    var st = drawState();
    return '<div class="dr-inks">' + INKS.map(function (c) {
      return '<button class="dr-ink' + (!st.erase && st.ink === c[0] ? ' sel' : '') + '" data-act="dr-ink" data-c="' + c[0] + '" style="background:' + c[0] + '" aria-label="' + c[1] + '"></button>';
    }).join('') + '</div><div class="dr-sizes">' + SIZES.map(function (z) {
      return '<button class="dr-size' + (st.size === z[0] ? ' sel' : '') + '" data-act="dr-size" data-z="' + z[0] + '" aria-label="' + z[1] + '"><i style="width:' + Math.max(6, z[0]) + 'px;height:' + Math.max(6, z[0]) + 'px"></i></button>';
    }).join('') + '</div>' +
      '<button class="dr-tool' + (st.erase ? ' sel' : '') + '" data-act="dr-erase">' + I('eraser', 22, 1.8) + '<span>Eraser</span></button>' +
      '<button class="dr-tool" data-act="dr-undo"' + (st.strokes.length ? '' : ' disabled') + '>' + I('undo', 22, 1.8) + '<span>Undo</span></button>' +
      '<button class="dr-tool" data-act="dr-clear"' + (st.strokes.length ? '' : ' disabled') + '>' + I('trash', 22, 1.8) + '<span>Start over</span></button>';
  }
  function drawWho() {
    var st = drawState();
    return '<span class="lbl">From</span>' + people().map(function (n) {
      return '<button class="chip2 r' + (st.who === n ? ' sel' : '') + '" data-act="dr-who" data-n="' + esc(n) + '">' + esc(n) + '</button>';
    }).join('');
  }
  function renderDraw() {
    var st = drawState(), have = overlay.querySelector('#drawcv');
    if (have) {   // the board is up: only redraw the buttons, never the drawing
      overlay.querySelector('.dr-side').innerHTML = drawTools();
      overlay.querySelector('.dr-who').innerHTML = drawWho();
      var ok = overlay.querySelector('[data-act=dr-save]');
      if (ok) ok.disabled = !st.strokes.length;
      return;
    }
    overlay.innerHTML = '<div class="sheet dr-sheet" role="document"><div class="dr-top"><h1>' + I('pencil', 30, 1.8) + 'Drawing board</h1>' +
      '<div class="dr-who">' + drawWho() + '</div>' +
      '<button class="btn-ghost" data-act="dr-cancel">Cancel</button><button class="btn-primary" data-act="dr-save"' + (st.strokes.length ? '' : ' disabled') + '>' +
      I('pin', 20, 2.2) + 'Pin to Today</button></div>' +
      '<div class="dr-main"><div class="dr-side">' + drawTools() + '</div>' +
      '<canvas id="drawcv" width="' + CW + '" height="' + CH + '" aria-label="Draw here with a finger"></canvas></div></div>';
    var cv = overlay.querySelector('#drawcv');
    paint(cv);
    wireCanvas(cv);
  }
  function paint(cv) {
    var g = cv.getContext('2d'), st = drawState();
    g.fillStyle = '#FFFDF8'; g.fillRect(0, 0, CW, CH);
    st.strokes.forEach(function (s) { stroke(g, s, 0); });
  }
  function stroke(g, s, from) {
    g.lineCap = 'round'; g.lineJoin = 'round';
    g.strokeStyle = s.erase ? '#FFFDF8' : s.ink; g.lineWidth = s.erase ? s.size * 2.5 : s.size;
    var p = s.pts;
    if (p.length === 1 || (from === 0 && p.length < 3)) {
      g.beginPath(); g.fillStyle = g.strokeStyle; g.arc(p[0][0], p[0][1], g.lineWidth / 2, 0, Math.PI * 2); g.fill();
      if (p.length === 1) return;
    }
    g.beginPath();
    var i = Math.max(1, from);
    g.moveTo(p[i - 1][0], p[i - 1][1]);
    for (; i < p.length; i++) g.lineTo(p[i][0], p[i][1]);
    g.stroke();
  }
  function wireCanvas(cv) {
    var g = cv.getContext('2d');
    function at(ev) {
      var r = cv.getBoundingClientRect();
      return [Math.round((ev.clientX - r.left) * CW / r.width), Math.round((ev.clientY - r.top) * CH / r.height)];
    }
    cv.addEventListener('pointerdown', function (ev) {
      var st = drawState();
      ev.preventDefault();
      try { cv.setPointerCapture(ev.pointerId); } catch (e) { /* older WebView */ }
      st.cur = { ink: st.ink, size: st.size, erase: st.erase, pts: [at(ev)] };
      st.strokes.push(st.cur);
      stroke(g, st.cur, 0);
    });
    cv.addEventListener('pointermove', function (ev) {
      var st = drawState();
      if (!st.cur) return;
      ev.preventDefault();
      S.lastTouch = Date.now();
      var n = st.cur.pts.length;
      st.cur.pts.push(at(ev));
      stroke(g, st.cur, n);
    });
    function end() {
      var st = drawState();
      if (!st.cur) return;
      st.cur = null;
      renderDraw();   // Undo and Pin wake up after the first line
    }
    cv.addEventListener('pointerup', end);
    cv.addEventListener('pointercancel', end);
    cv.addEventListener('pointerleave', end);
  }
  function drawSave() {
    var st = drawState(), cv = overlay.querySelector('#drawcv');
    if (!cv || !st.strokes.length || S.busy) return;
    S.busy = true;
    H.api('POST', 'api/notes', { png: cv.toDataURL('image/png'), who: st.who }).then(function (r) {
      S.busy = false;
      if (r._status >= 400) { H.toast(r.detail || 'That didn’t save.'); return; }
      S.draw = null;
      S.home.tab = 'notes'; S.home.day = D().now.slice(0, 10); H.saveHome();
      H.closeOverlay(); H.toast('Pinned to Today');
      H.refresh();
    }).catch(function () { S.busy = false; H.toast('Can’t reach the server. Your drawing is still here.'); });
  }
  function renderNotes() {
    var n = D().notes;
    overlay.innerHTML = '<div class="sheet nt-all" role="document"><div class="dr-top"><h1>' + I('pencil', 30, 1.8) + 'Notes and drawings</h1>' +
      '<button class="btn-ghost" data-act="close">Close</button><button class="btn-primary" data-act="draw-open">' + I('pencil', 20, 2.2) + 'Draw a new one</button></div>' +
      '<div class="nt-grid">' + n.recent.map(function (x) {
        var on = n.pinned && n.pinned.id === x.id;
        return '<button class="nt-th' + (on ? ' on' : '') + '" data-act="note-pin" data-id="' + esc(x.id) + '"><img src="' + esc(x.url) + '" alt="">' +
          '<span>' + esc((x.who ? x.who + ' · ' : '') + x.when) + (on ? ' · <b>pinned</b>' : '') + '</span></button>';
      }).join('') + '</div><p class="aside">Tap one to pin it to Today. A parent can remove drawings in Settings › Drawing board.</p></div>';
  }
  function renderNoteView() {
    var n = D().notes, x = (n.recent || []).filter(function (r) { return r.id === S.noteId; })[0] || n.pinned;
    if (!x) { H.closeOverlay(); return; }
    overlay.innerHTML = '<div class="sheet nt-view" role="document"><img src="' + esc(x.url) + '" alt="">' +
      '<div class="sheet-actions"><span class="aside">' + esc((x.who ? 'From ' + x.who + ' · ' : '') + x.when) + '</span>' +
      '<button class="btn-ghost" data-act="close">Close</button><button class="btn-primary" data-act="draw-open">' + I('pencil', 20, 2.2) + 'Draw back</button></div></div>';
  }

  // ---------------- Memory verse practice ----------------
  var STEPS = [['read', 'Read it'], ['some', 'Some words'], ['first', 'First letters'], ['say', 'Say it']];
  function hideWords(text, step) {
    if (step === 0) return esc(text);
    var i = 0;
    return text.split(/(\s+)/).map(function (w) {
      if (/^\s+$/.test(w) || !w) return w;
      var m = /^([“"‘'(]*)(.*?)([.,;:!?”"’')]*)$/.exec(w), pre = m[1], core = m[2], post = m[3];
      if (!core) return esc(w);
      var hide = step === 3 || step === 2 || (step === 1 && i++ % 2 === 1);
      if (!hide) return esc(w);
      if (step === 2) return esc(pre) + '<span class="vw f">' + esc(core.charAt(0)) + '</span>' + esc(post);
      return esc(pre) + '<span class="vw" style="width:' + (0.55 * core.length + 0.4) + 'em"></span>' + esc(post);
    }).join('');
  }
  function openVerse(slug) {
    var p = (D().verses.people || []).filter(function (x) { return x.slug === slug; })[0];
    if (!p) return;
    S.vp = { who: p, cards: null, i: 0, step: 0, got: 0, done: false };
    S.overlay = 'verse'; H.renderOverlay();
    H.api('GET', 'api/verses/' + encodeURIComponent(slug)).then(function (r) {
      if (!S.vp || S.vp.who.slug !== slug) return;
      S.vp.cards = r.cards || [];
      S.vp.done = !S.vp.cards.length;
      H.renderOverlay();
    }).catch(function () { if (S.vp) { S.vp.cards = []; S.vp.err = 'Can’t reach the server.'; H.renderOverlay(); } });
  }
  function renderVerse() {
    var vp = S.vp;
    if (!vp) return;
    var head = '<div class="vx-top">' + H.av(vp.who, 'm') + '<h1>' + esc(vp.who.name) + '’s verses</h1>' +
      '<button class="btn-ghost" data-act="close">Close</button></div>';
    if (!vp.cards) { overlay.innerHTML = '<div class="sheet vx" role="document">' + head + '<p class="aside">One moment…</p></div>'; return; }
    if (vp.done || vp.i >= vp.cards.length) {
      overlay.innerHTML = '<div class="sheet vx" role="document">' + head + '<div class="vx-done">' + I('star', 88, 1.4) +
        '<h2>' + (vp.got ? 'Well done, ' + esc(vp.who.name) + '!' : 'All caught up!') + '</h2>' +
        '<p class="sub">' + (vp.err ? esc(vp.err) : vp.got ? 'That’s all for today. Come back tomorrow for the next one.' : 'Nothing to practice today. Come back tomorrow.') + '</p>' +
        '<p class="vx-dt">“Fix these words of mine in your hearts and minds.” Deuteronomy 11:18</p></div></div>';
      return;
    }
    var c = vp.cards[vp.i], step = vp.step;
    var label = c.new ? 'New' + (c.kind === 'qa' ? '' : ' verse') : 'Review';
    var stepper = '<div class="vx-steps">' + STEPS.map(function (s, i) {
      return '<button class="' + (i === step ? 'on' : '') + '" data-act="vx-step" data-s="' + i + '">' + s[1] + '</button>';
    }).join('') + '</div>';
    var text = c.kind === 'qa' ? '<p class="vx-q">' + esc(c.question) + '</p><p class="vx-t">' + hideWords(c.text, step) + '</p>'
      : '<p class="vx-t">' + hideWords(c.text, step) + '</p>';
    overlay.innerHTML = '<div class="sheet vx" role="document">' + head +
      '<div class="vx-card"><div class="vx-meta"><span class="vx-tag' + (c.new ? ' new' : '') + '">' + label + '</span>' +
      '<span>' + (vp.i + 1) + ' of ' + vp.cards.length + '</span></div>' +
      (c.ref ? '<div class="vx-ref">' + esc(c.ref) + '</div>' : '') + text + '</div>' + stepper +
      '<div class="sheet-actions vx-grade">' +
      (step < 3 ? '<button class="btn-outline" data-act="vx-step" data-s="' + (step + 1) + '">Hide more ' + I('chevron-right', 18, 2.2) + '</button>' :
        '<button class="btn-outline" data-act="vx-step" data-s="0">Show the words</button>') +
      '<button class="btn-ghost" data-act="vx-grade" data-got="0">Not yet</button>' +
      '<button class="btn-primary" data-act="vx-grade" data-got="1">' + I('check', 20, 2.6) + 'I said it!</button></div></div>';
  }
  function verseGrade(got) {
    var vp = S.vp, c = vp && vp.cards && vp.cards[vp.i];
    if (!c || S.busy) return;
    S.busy = true;
    H.api('POST', 'api/verses/' + encodeURIComponent(vp.who.slug) + '/' + encodeURIComponent(c.id), { got: got }).then(function (r) {
      S.busy = false;
      if (r._status >= 400) { vp.err = r.detail || 'That didn’t save.'; vp.done = true; H.renderOverlay(); return; }
      if (got) vp.got++;
      vp.cards = r.cards || []; vp.i = 0; vp.step = 0;
      vp.done = !vp.cards.length;
      H.renderOverlay(); H.refresh();
    }).catch(function () { S.busy = false; vp.err = 'Can’t reach the server.'; vp.done = true; H.renderOverlay(); });
  }

  // ---------------- pop-ups and taps ----------------
  function renderOverlay(name) {
    if (name === 'dinner') renderDinner();
    else if (name === 'timers') renderTimers();
    else if (name === 'timerdone') renderTimerDone();
    else if (name === 'draw') renderDraw();
    else if (name === 'notes') renderNotes();
    else if (name === 'noteview') renderNoteView();
    else if (name === 'verse') renderVerse();
    else return false;
    return true;
  }
  function act(a, el) {
    if (a === 'dinner-open') { S.addText = ''; S.addMsg = ''; S.dnDay = 'tonight'; S.overlay = 'dinner'; H.renderOverlay(); }
    else if (a === 'dn-day') { S.dnDay = el.getAttribute('data-day'); S.addText = ''; H.renderOverlay(); }
    else if (a === 'dn-pick') dinnerSave(el.getAttribute('data-t'));
    else if (a === 'dn-go') { if (S.addText.trim()) dinnerSave(S.addText); }
    else if (a === 'dn-clear') dinnerSave('');
    else if (a === 'timer-open') { S.overlay = 'timers'; H.renderOverlay(); }
    else if (a === 'tm-min') { S.tm.min = +el.getAttribute('data-min'); H.renderOverlay(); }
    else if (a === 'tm-nudge') { S.tm.min = Math.max(1, Math.min(180, S.tm.min + +el.getAttribute('data-d'))); H.renderOverlay(); }
    else if (a === 'tm-name') { var n = el.getAttribute('data-n'); S.tm.name = S.tm.name === n ? '' : n; H.renderOverlay(); }
    else if (a === 'tm-start') timerStart();
    else if (a === 'tm-add' || a === 'tm-stop') {
      var id = el.getAttribute('data-id');
      S.timers = S.timers.filter(function (t) {
        if (t.id !== id) return true;
        if (a === 'tm-stop') return false;
        t.ends = Math.max(t.ends, now()) + 60000; t.rang = false; return true;
      });
      saveTimers(); H.renderOverlay(); H.render();
    }
    else if (a === 'tm-ok') { S.timers = S.timers.filter(function (t) { return t.id !== S.ringing; }); saveTimers(); S.ringing = null; clearInterval(RING); H.closeOverlay(); H.render(); }
    else if (a === 'tm-snooze') {
      S.timers.forEach(function (t) { if (t.id === S.ringing) { t.ends = now() + 60000; t.rang = false; } });
      saveTimers(); S.ringing = null; clearInterval(RING); H.closeOverlay(); H.render();
    }
    else if (a === 'draw-open') { S.draw = null; S.overlay = 'draw'; overlay.innerHTML = ''; H.renderOverlay(); }
    else if (a === 'dr-ink') { drawState().ink = el.getAttribute('data-c'); drawState().erase = false; renderDraw(); }
    else if (a === 'dr-size') { drawState().size = +el.getAttribute('data-z'); renderDraw(); }
    else if (a === 'dr-erase') { drawState().erase = !drawState().erase; renderDraw(); }
    else if (a === 'dr-who') { var w = el.getAttribute('data-n'); drawState().who = drawState().who === w ? '' : w; renderDraw(); }
    else if (a === 'dr-undo' || a === 'dr-clear') {
      var st = drawState();
      if (a === 'dr-undo') st.strokes.pop(); else st.strokes = [];
      var cv = overlay.querySelector('#drawcv');
      if (cv) paint(cv);
      renderDraw();
    }
    else if (a === 'dr-cancel') { S.draw = null; H.closeOverlay(); H.render(); }
    else if (a === 'dr-save') drawSave();
    else if (a === 'notes-all') { S.overlay = 'notes'; H.renderOverlay(); }
    else if (a === 'note-view') { S.noteId = el.getAttribute('data-id'); S.overlay = 'noteview'; H.renderOverlay(); }
    else if (a === 'note-pin') {
      var nid = el.getAttribute('data-id'), d = D();
      d.notes.recent.forEach(function (x) { if (x.id === nid) d.notes.pinned = x; });
      H.renderOverlay(); H.render();
      H.api('POST', 'api/notes/' + encodeURIComponent(nid) + '/pin').then(H.refresh, H.refresh);
    }
    else if (a === 'verse-open') openVerse(el.getAttribute('data-who'));
    else if (a === 'vx-step') { S.vp.step = +el.getAttribute('data-s'); H.renderOverlay(); }
    else if (a === 'vx-grade') verseGrade(el.getAttribute('data-got') === '1');
    else return false;
    return true;
  }
  // Pop-ups that close with a tap outside them (not the drawing board: a stray tap would lose a drawing).
  function tapOutside(name) { return name === 'dinner' || name === 'timers' || name === 'notes' || name === 'noteview' || name === 'verse'; }
  // A pop-up that the 2-minute idle rule leaves alone: a timer going off, or a drawing in progress.
  function keepOpen(name) { return name === 'timerdone' || (name === 'draw' && S.draw && S.draw.strokes.length); }

  return { tabs: tabs, panel: panel, dinnerLine: dinnerLine, navButton: navButton, renderOverlay: renderOverlay, act: act, tick: tick,
    tapOutside: tapOutside, keepOpen: keepOpen, usesKeyboard: function (name) { return name === 'dinner'; } };
};
