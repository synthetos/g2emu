// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Riley Porter
//
// Draws a view pack: a speed graph over a stack of lanes that share one time axis.
// Two pack forms are read. A single file (a JSON array: meta, then lanes) holds every pulse. An index
// (kind "viewpack-index") holds the small lanes, and names an overview and two-second detail slices per
// pulse lane by hash; the overview is fetched at once and detail only for what is on screen.
(function () {
  // ?pack=<address of a view pack or index> shows that run; without it the bundled samples are offered.
  var PROGRAMS = [['sample/feed-change.json', 'Feed change, before and after'], ['sample/homing.json', 'Homing against a switch'], ['sample/spindle.json', 'Spindle and coolant']];
  var query = new URLSearchParams(location.search), linked = query.get('pack'), opened = false, linkTimer = 0;
  if (linked) PROGRAMS.unshift([linked, 'Linked trace']);
  var pendingWindow = null, asked = 0, STALE = {};
  var cv = document.getElementById('c'), ctx = cv.getContext('2d'), readout = document.getElementById('readout');
  var meta = null, lanes = [], curves = [], HZ = 400000, T0 = 0, T1 = 1, a = 0, b = 1, cursor = null, W = 0, H = 0, dpr = 1;
  var PAD = { l: 52, r: 12, t: 12, b: 26 }, SPEED_H = 230, vmax = 700, rows = [], objectBase = '', generation = 0;
  var LANE_H = { pulses: 26, digital: 20, value: 30, events: 16, spans: 18 }, MAX_SLICES = 6;

  function css(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
  function lower(t, x) { var lo = 0, hi = t.length; while (lo < hi) { var m = (lo + hi) >> 1; if (t[m] < x) lo = m + 1; else hi = m; } return lo; }
  function fmtT(s) { var w = b - a; return w > 2 ? s.toFixed(2) + ' s' : w > 0.02 ? (s * 1000).toFixed(1) + ' ms' : (s * 1000).toFixed(3) + ' ms'; }
  function fmtSpan(w) { return w >= 1 ? w.toFixed(2) + ' s across' : w >= 0.001 ? (w * 1000).toFixed(1) + ' ms across' : (w * 1e6).toFixed(0) + ' µs across'; }
  function X(t) { return PAD.l + (t - a) / (b - a) * (W - PAD.l - PAD.r); }
  function tAt(x) { return a + (x - PAD.l) / (W - PAD.l - PAD.r) * (b - a); }
  function valueAt(L, t) { var i = lower(L.pt, t + 1e-12) - 1; return i < 0 ? null : L.pv[i]; }
  // The visible window is kept in the address as #t=<from>-<to> in seconds, so a copied link opens at the same spot.
  function link() { clearTimeout(linkTimer); linkTimer = setTimeout(function () { try {
    var keep = location.hash.slice(1).split('&').filter(function (kv) { return kv && kv.slice(0, 2) !== 't='; });
    history.replaceState(null, '', location.pathname + location.search + '#' + keep.concat('t=' + a.toFixed(6) + '-' + b.toFixed(6)).join('&'));
  } catch (e) {} }, 250); }

  // Stored objects are gzip. A server may send them already decoded or as raw gzip bytes; accept both.
  // An object fetched by its name (an address ending in sha256/<64 hex>) is checked: the SHA-256 of its
  // uncompressed bytes must be that name, or it is refused. So a trace cannot be given pieces it did not name.
  function fetchJSON(url) {
    var named = /\/sha256\/([0-9a-f]{64})$/.exec(String(url).split(/[?#]/)[0]);
    return fetch(url).then(function (r) { if (!r.ok) throw new Error(url + ': ' + r.status); return r.arrayBuffer(); }).then(function (buf) { return decode(buf, named && named[1]); });
  }
  function inflate(buf) {
    var u = new Uint8Array(buf);
    if (u.length > 2 && u[0] === 0x1f && u[1] === 0x8b) return new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    return Promise.resolve(buf);
  }
  function decode(buf, name) {
    return inflate(buf).then(function (plain) {
      var parse = function () { return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(new Uint8Array(plain))); };
      if (!name) return parse();
      if (!(window.crypto && crypto.subtle)) throw new Error('this page cannot check a file against its name here (it needs a secure address)');
      return crypto.subtle.digest('SHA-256', plain).then(function (d) {
        var hex = Array.prototype.map.call(new Uint8Array(d), function (x) { return (x < 16 ? '0' : '') + x.toString(16); }).join('');
        if (hex !== name) throw new Error('a piece of the trace is not the file its name says it is');
        return parse();
      });
    });
  }

  // A pack is data from outside. Every value is checked for its type before it is used: a number must be a
  // finite number, a label becomes a bounded string, and a unit is one of the two the tools produce.
  function num(x, what) { if (typeof x !== 'number' || !isFinite(x)) throw new Error('the pack has a ' + (what || 'value') + ' that is not a number'); return x; }
  function label(x) { if (x === undefined || x === null) return ''; if (typeof x !== 'string') throw new Error('the pack has a label that is not text'); return x.slice(0, 300); }
  function list(x, what) { if (!Array.isArray(x)) throw new Error('the pack has no list of ' + what); return x; }

  // A chunk is a run of pulses of one lane: times in seconds, the time of the pulse before it (or null), and directions.
  function makeChunk(hz, start, end, d, flips, predecessor) {
    list(d, 'pulse intervals'); num(start, 'start'); num(end, 'end');
    var t = new Float64Array(d.length), k = start;
    for (var i = 0; i < d.length; i++) { var step = d[i]; if (typeof step !== 'number' || !isFinite(step) || step < 0) throw new Error('the pack has a pulse interval that is not a number'); k += step; t[i] = k / hz; }
    var f = flips ? list(flips, 'direction changes').map(function (x) { return num(x, 'direction change'); }) : [];
    if (predecessor) { list(predecessor, 'predecessor'); num(predecessor[0], 'predecessor'); }
    // Directions are self-contained: a list of pulses starts forward and each flip toggles, whether it is a whole
    // lane or one slice. The predecessor gives only the time of the pulse before, for the first interval.
    return { start: start / hz, end: end / hz, t: t, prev: predecessor ? predecessor[0] / hz : null, dir0: 0, flips: f };
  }
  function reverse(C, i) { return ((lower(C.flips, i + 1) + C.dir0) & 1) === 1; }
  function interval(C, i) { return i > 0 ? C.t[i] - C.t[i - 1] : C.prev === null ? null : C.t[0] - C.prev; }
  function speed(L, dt) { return dt ? 60 / (dt * L.spu) : 0; }
  function niceStep(x) { var p = Math.pow(10, Math.floor(Math.log10(x))), m = x / p; return (m > 5 ? 10 : m > 2 ? 5 : m > 1 ? 2 : 1) * p; }
  // The graph's top is set from the 99th percentile of the speeds, not the largest: one short interval (two
  // pulses close together at a reversal, say) would otherwise flatten everything else. Such a spike is drawn
  // clipped at the top edge, so it stays visible.
  function topSpeed(v) { if (!v.length) return 300; v.sort(function (x, y) { return x - y; }); var s = niceStep(v[Math.floor((v.length - 1) * 0.99)] * 1.2 / 5); return Math.max(300, Math.ceil(v[Math.floor((v.length - 1) * 0.99)] * 1.2 / s) * s); }

  // The chunks of a lane that overlap the window, or null when the window is too wide for detail.
  function detailFor(L) {
    if (L.single) return [L.single];
    var want = L.slices.filter(function (s) { return s.end / HZ > a && s.start / HZ < b; });
    if (want.length > MAX_SLICES) return null;
    var ready = true, gen = generation;
    want.forEach(function (s) {
      if (s.chunk) return; ready = false;
      if (s.loading) return; s.loading = true;
      fetchJSON(objectBase + s.sha256).then(function (o) { s.chunk = makeChunk(HZ, o.start, o.end, o.d, o.flips, o.predecessor); if (gen === generation) draw(); }).catch(function () { s.loading = false; });
    });
    return ready ? want.map(function (s) { return s.chunk; }) : null;
  }
  // Pulses in the window, from the overview.
  function countIn(L) { if (!L.ov) return 0; var n = 0; for (var i = lower(L.ovStart, a * HZ - L.bucket); i < L.ov.length && L.ov[i][0] < b * HZ; i++) n += L.ov[i][3]; return n; }

  function layout() {
    var y = PAD.t + SPEED_H + 14; rows = [];
    lanes.forEach(function (L) { rows.push({ L: L, label: y, top: y + 13, h: LANE_H[L.kind] }); y += 13 + LANE_H[L.kind] + 7; });
    cv.style.height = (y + PAD.b) + 'px';
  }
  function resize() { dpr = window.devicePixelRatio || 1; W = cv.clientWidth; H = cv.clientHeight; cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); draw(); }

  function draw() {
    if (!W || !meta) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    var fg = css('--fg'), muted = css('--muted'), grid = css('--grid'), sig = css('--signal'), spanFill = css('--span');
    var top = PAD.t, bottom = PAD.t + SPEED_H, px = W - PAD.l - PAD.r;
    var Y = function (v) { return bottom - Math.min(v, vmax) / vmax * (bottom - top); };
    ctx.font = '12px "IBM Plex Mono", ui-monospace, monospace';
    var gstep = niceStep(vmax / 5);
    for (var v = 0; v <= vmax; v += gstep) {
      ctx.strokeStyle = grid; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(PAD.l, Y(v) + 0.5); ctx.lineTo(W - PAD.r, Y(v) + 0.5); ctx.stroke();
      ctx.fillStyle = muted; ctx.textAlign = 'right'; ctx.textBaseline = 'middle'; ctx.fillText(String(v), PAD.l - 8, Y(v));
    }
    ctx.save(); ctx.translate(12, (top + bottom) / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = 'center'; ctx.fillStyle = muted; ctx.fillText(meta.speedUnit, 0, 0); ctx.restore();
    var w = b - a, step = Math.pow(10, Math.floor(Math.log10(w / 5))); if (w / step > 12) step *= 2; if (w / step > 12) step *= 2.5;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    for (var t = Math.ceil(a / step) * step; t <= b + 1e-12; t += step) {
      var x = X(t); ctx.strokeStyle = grid; ctx.beginPath(); ctx.moveTo(x + 0.5, top); ctx.lineTo(x + 0.5, H - PAD.b); ctx.stroke();
      ctx.fillStyle = muted; ctx.fillText(fmtT(t), Math.min(Math.max(x, PAD.l + 24), W - PAD.r - 30), H - PAD.b + 6);
    }
    ctx.save(); ctx.beginPath(); ctx.rect(PAD.l, 0, px, H); ctx.clip();
    curves.forEach(function (L) {
      var col = css('--c' + L.color), chunks = detailFor(L); L.shown = chunks;
      ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1.6;
      if (!chunks) {                                  // overview: the range of speeds in each bucket
        ctx.globalAlpha = 0.85;
        for (var i = lower(L.ovStart, a * HZ - L.bucket); i < L.ov.length && L.ov[i][0] < b * HZ; i++) {
          var o = L.ov[i]; if (o[1] === null) continue;
          var x0 = X(o[0] / HZ), x1 = X((o[0] + L.bucket) / HZ), yHi = Y(speed(L, o[1] / HZ)), yLo = Y(speed(L, o[2] / HZ));
          ctx.fillRect(x0, yHi, Math.max(1, x1 - x0), Math.max(1.6, yLo - yHi));
        }
        ctx.globalAlpha = 1; return;
      }
      var lo = null, hi = null, count = 0;
      chunks.forEach(function (C) { count += Math.max(0, lower(C.t, b) - lower(C.t, a)); });
      if (count > px * 2) { lo = new Float32Array(px + 1).fill(1e9); hi = new Float32Array(px + 1).fill(-1); }
      ctx.beginPath(); var started = false;
      chunks.forEach(function (C) {
        var i0 = Math.max(0, lower(C.t, a) - 1), i1 = Math.min(C.t.length - 1, lower(C.t, b) + 1);
        for (var i = i0; i <= i1; i++) {
          var dt = interval(C, i); if (dt === null) continue; var s = speed(L, dt);
          if (lo) { var c = Math.round(X(C.t[i]) - PAD.l); if (c < 0 || c > px) continue; if (s < lo[c]) lo[c] = s; if (s > hi[c]) hi[c] = s; }
          else { var xx = X(C.t[i]), yy = Y(s); if (!started) { ctx.moveTo(xx, yy); started = true; } else ctx.lineTo(xx, yy); }
        }
      });
      if (lo) { for (var c2 = 0; c2 <= px; c2++) if (hi[c2] >= 0) { ctx.moveTo(PAD.l + c2 + 0.5, Y(hi[c2])); ctx.lineTo(PAD.l + c2 + 0.5, Y(lo[c2]) + 1); } }
      ctx.stroke();
      if (!lo && count < px / 6) chunks.forEach(function (C) { for (var k = Math.max(0, lower(C.t, a) - 1); k < C.t.length && C.t[k] <= b; k++) { var d2 = interval(C, k); if (d2 === null) continue; ctx.beginPath(); ctx.arc(X(C.t[k]), Y(speed(L, d2)), 2.4, 0, 6.3); ctx.fill(); } });
      L.count = count;
    });
    rows.forEach(function (r) {
      var L = r.L, y0 = r.top, h = r.h;
      if (L.kind === 'pulses') {
        var col = css('--c' + L.color), chunks = L.shown, n = chunks ? L.count : countIn(L);
        ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1;
        if (chunks && n < px * 1.5) {
          ctx.beginPath(); chunks.forEach(function (C) { for (var m = Math.max(0, lower(C.t, a) - 1); m < C.t.length && C.t[m] <= b; m++) { var xp = Math.round(X(C.t[m])) + 0.5, rev = reverse(C, m); ctx.moveTo(xp, rev ? y0 + h / 2 : y0); ctx.lineTo(xp, rev ? y0 + h : y0 + h / 2); } }); ctx.stroke();
          r.dense = false;
        } else {
          ctx.globalAlpha = 0.28;
          if (L.single) { var xs0 = Math.max(PAD.l, X(L.single.t[0])), xs1 = Math.min(W - PAD.r, X(L.single.t[L.single.t.length - 1])); if (xs1 > xs0) ctx.fillRect(xs0, y0, xs1 - xs0, h); }
          else for (var q = lower(L.ovStart, a * HZ - L.bucket); q < L.ov.length && L.ov[q][0] < b * HZ; q++) if (L.ov[q][3]) ctx.fillRect(X(L.ov[q][0] / HZ), y0, Math.max(1, X((L.ov[q][0] + L.bucket) / HZ) - X(L.ov[q][0] / HZ)), h);
          ctx.globalAlpha = 1; r.dense = true;
        }
      } else if (L.kind === 'digital' || L.kind === 'value') {
        var lo2 = L.kind === 'digital' ? 0 : L.min, hi2 = L.kind === 'digital' ? 1 : L.max, span = hi2 - lo2 || 1;
        var yv = function (val) { return y0 + h - 2 - (val - lo2) / span * (h - 4); };
        ctx.strokeStyle = sig; ctx.lineWidth = 1.5; ctx.beginPath();
        // Before a lane's first point its level is unknown, so nothing is drawn there: the line begins at the
        // first point. (The readout shows no value there either.)
        var n0 = lower(L.pt, a) - 1, known = n0 >= 0, cur = known ? L.pv[n0] : null;
        if (known) ctx.moveTo(PAD.l, yv(cur));
        for (var g = Math.max(0, n0 + 1); g < L.pt.length && L.pt[g] <= b; g++) {
          var xq = X(L.pt[g]);
          if (known) ctx.lineTo(xq, yv(cur)); else { ctx.moveTo(xq, yv(L.pv[g])); known = true; }
          cur = L.pv[g]; ctx.lineTo(xq, yv(cur));
        }
        if (known) ctx.lineTo(W - PAD.r, yv(cur));
        ctx.stroke();
      } else if (L.kind === 'events') {
        ctx.fillStyle = sig; var last = -9;
        for (var e = lower(L.et, a); e < L.et.length && L.et[e] <= b; e++) { var xe = Math.round(X(L.et[e])); if (xe - last < 2) continue; last = xe; ctx.fillRect(xe - 1, y0 + 2, 2, h - 4); ctx.beginPath(); ctx.arc(xe, y0 + 3, 3, 0, 6.3); ctx.fill(); }
      } else if (L.kind === 'spans') {
        for (var s2 = Math.max(0, lower(L.sEnd, a)); s2 < L.items.length && L.items[s2][0] / HZ < b; s2++) {
          var it = L.items[s2], xs = X(it[0] / HZ), xe2 = X(it[1] / HZ);
          ctx.fillStyle = spanFill; ctx.globalAlpha = s2 % 2 ? 0.6 : 1; ctx.fillRect(xs, y0, Math.max(1, xe2 - xs - 1), h); ctx.globalAlpha = 1;
          if (xe2 - xs > 46) { ctx.fillStyle = muted; ctx.font = '11px "IBM Plex Mono", ui-monospace, monospace'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(it[2], Math.max(xs, PAD.l) + 5, y0 + h / 2); }
        }
      }
    });
    ctx.restore();
    ctx.font = '11px "IBM Plex Mono", ui-monospace, monospace'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillStyle = muted;
    rows.forEach(function (r) {
      var extra = r.L.kind === 'pulses' && r.dense ? '  (zoom in to see each pulse)' : r.L.kind === 'value' ? '  ' + r.L.min + ' to ' + r.L.max : '';
      ctx.fillText(r.L.name + extra, PAD.l + 2, r.label);
    });
    if (cursor !== null) { var cx = X(cursor); ctx.strokeStyle = fg; ctx.globalAlpha = 0.45; ctx.beginPath(); ctx.moveTo(cx + 0.5, top); ctx.lineTo(cx + 0.5, H - PAD.b); ctx.stroke(); ctx.globalAlpha = 1; }
    document.getElementById('span').textContent = fmtSpan(b - a);
  }

  // The readout is built from text nodes. Nothing from a pack is ever given to the page as markup.
  function say(t) {
    if (!meta) return;
    var parts = [[[true, (t * 1000).toFixed(3) + ' ms'], [false, ' (tick ' + Math.round(t * HZ).toLocaleString() + ')']]];
    curves.forEach(function (L) {
      var unit = ' ' + L.unit + '/min';
      if (L.shown) {
        for (var n = 0; n < L.shown.length; n++) { var C = L.shown[n]; if (!C.t.length || t < C.start - 0.05 || t > C.end + 0.05) continue;
          var i = Math.min(C.t.length - 1, lower(C.t, t)), dt = interval(C, i); if (dt === null) continue;
          parts.push([[false, L.name + ': ' + speed(L, dt).toFixed(1) + unit + (reverse(C, i) ? ', reverse' : '') + ', spacing ' + (dt * 1e6).toFixed(1) + ' µs']]); break; }
      } else if (L.ov) {
        var q = lower(L.ovStart, t * HZ + 1) - 1, o = q >= 0 ? L.ov[q] : null;
        if (o && o[1] !== null && t * HZ < o[0] + L.bucket) parts.push([[false, L.name + ': ' + speed(L, o[2] / HZ).toFixed(0) + ' to ' + speed(L, o[1] / HZ).toFixed(0) + unit + ', ' + o[3] + ' pulses in this ' + (L.bucket / HZ * 1000) + ' ms']]);
      }
    });
    lanes.forEach(function (L) {
      if (L.kind === 'digital' || L.kind === 'value') { var v = valueAt(L, t); if (v !== null) parts.push([[false, L.name + ': ' + v]]); }
      if (L.kind === 'events') { var tol = (b - a) / (W - PAD.l - PAD.r) * 6, i = lower(L.et, t - tol); if (i < L.et.length && L.et[i] <= t + tol) parts.push([[true, L.name + ' at ' + (L.et[i] * 1000).toFixed(3) + ' ms:'], [false, ' ' + L.items[i][1]]]); }
      if (L.kind === 'spans') { var s = lower(L.sEnd, t); if (s < L.items.length && t * HZ >= L.items[s][0]) parts.push([[false, L.name + ': ' + L.items[s][2]]]); }
    });
    readout.textContent = '';
    parts.forEach(function (part, n) {
      if (n) readout.appendChild(document.createTextNode('  ·  '));
      part.forEach(function (seg) { var node = document.createTextNode(seg[1]); if (seg[0]) { var bold = document.createElement('b'); bold.appendChild(node); node = bold; } readout.appendChild(node); });
    });
  }
  function view(x0, x1) { var w = Math.max(x1 - x0, 20 / HZ), m = (x0 + x1) / 2; a = m - w / 2; b = m + w / 2; if (b - a > T1 - T0) { a = T0; b = T1; } if (a < T0) { b += T0 - a; a = T0; } if (b > T1) { a -= b - T1; b = T1; } draw(); if (opened) link(); }
  function zoom(f, at) { var c = at === undefined ? (a + b) / 2 : at; view(c - (c - a) * f, c + (b - c) * f); }
  function pan(frac) { var d = (b - a) * frac; view(a + d, b + d); }

  // Turn either pack form into lanes. Returns a promise, since an index needs its overviews.
  // Nothing here touches what is on screen: the result is a self-contained state that show() puts in place in
  // one step, and only for the request that is still current. A load that is overtaken leaves no trace.
  function build(pack, url, current) {
    var index = !Array.isArray(pack);
    if (index && (!pack || pack.kind !== 'viewpack-index' || pack.schema !== 1)) throw new Error('this viewer does not read that pack version');
    if (index && url === 'local:') throw new Error('that file is an index whose pieces are in the store; open a single-file pack');
    // A pack addressed by its hash keeps its pieces beside it; a named index keeps them under objects/sha256/.
    var base = query.get('objects') || (/\/sha256\/[0-9a-f]{64}$/.test(url) ? url.replace(/[^/]*$/, '') : (url === 'local:' ? '' : new URL('objects/sha256/', new URL(url, location.href)).href));
    if (!index) return assemble(pack, pack[0], pack.slice(1), base);
    // A large lane is stored as its own object; the index then carries only its name, kind and hash.
    return Promise.all(pack.lanes.map(function (r) {
      if (r && r.object !== undefined && !/^[0-9a-f]{64}$/.test(r.object)) throw new Error('the pack names a lane that is not a hash');
      if (!r || !r.object) return r;
      // A kind this reader does not draw is skipped without fetching anything, so an unknown lane can never
      // stop the rest of the trace from opening.
      if (['digital', 'value', 'events', 'spans'].indexOf(r.kind) < 0) return { kind: r.kind === 'pulses' ? 'unreadable' : r.kind };
      return fetchJSON(base + r.object).then(function (o) {
        if (!o || typeof o !== 'object' || o.kind !== r.kind) throw new Error('a lane stored on its own is not the kind the trace says it is');
        o.lane = r.lane; o.name = r.name === undefined ? o.name : r.name; o.run = r.run === undefined ? o.run : r.run; return o;
      });
    })).then(function (records) { if (current && !current()) throw STALE; return assemble(pack, pack.meta, records, base); });
  }
  function assemble(pack, head, records, base) {
    var index = !Array.isArray(pack), waits = [], colour = 0, seen = [], units = {}, lanes = [], curves = [];
    if (!head || typeof head !== 'object') throw new Error('the pack has no description');
    var hz = num(head.hz, 'tick rate'); if (!(hz > 0)) throw new Error('the pack has no tick rate'); num(head.end, 'end');
    head = { hz: hz, end: head.end, title: label(head.title), note: label(head.note),
      bookmarks: (Array.isArray(head.bookmarks) ? head.bookmarks : []).slice(0, 20).map(function (m) { return [label(m[0]), num(m[1], 'bookmark'), num(m[2], 'bookmark')]; }) };
    records.forEach(function (r, n) {
      if (!r || typeof r !== 'object') throw new Error('the pack has a lane that is not a record');
      var L = { kind: r.kind, name: label(r.name) };
      if (r.kind === 'pulses') {
        L.spu = num(r.steps_per_unit === undefined ? r.spm : r.steps_per_unit, 'scale'); if (!(L.spu > 0)) throw new Error('a pulse lane has no scale');
        L.unit = r.unit === undefined ? 'mm' : r.unit; if (L.unit !== 'mm' && L.unit !== 'deg') throw new Error('a pulse lane has an unknown unit');
        L.color = colour++ % 5; units[L.unit] = 1; curves.push(L);
        if (index) {
          var id = r.lane === undefined ? n : r.lane, ov = list(pack.overview, 'overviews').filter(function (o) { return o.lane === id; })[0];
          if (ov && !/^[0-9a-f]{64}$/.test(ov.sha256)) throw new Error('the pack names an overview that is not a hash');
          L.slices = list(pack.detail, 'detail slices').filter(function (d) { return d.lane === id; }).map(function (d) { if (!/^[0-9a-f]{64}$/.test(d.sha256)) throw new Error('the pack names a slice that is not a hash'); return { start: num(d.start, 'slice'), end: num(d.end, 'slice'), sha256: d.sha256 }; }).sort(function (p, q) { return p.start - q.start; });
          L.ov = []; L.ovStart = []; L.bucket = ov ? ov.bucket_ticks : 1;
          if (ov) waits.push(fetchJSON(base + ov.sha256).then(function (o) {
            L.bucket = num(o.bucket_ticks, 'bucket length');
            L.ov = list(o.buckets, 'overview buckets').map(function (x) { return [num(x[0], 'bucket'), x[1] === null ? null : num(x[1], 'bucket'), x[2] === null ? null : num(x[2], 'bucket'), num(x[3], 'bucket')]; });
            L.ovStart = L.ov.map(function (x) { return x[0]; });
            L.ov.forEach(function (x) { if (x[1]) seen.push(speed(L, x[1] / hz)); }); }));
        } else {
          L.single = makeChunk(hz, 0, head.end, r.d, r.flips, null);
          for (var j = 1; j < L.single.t.length; j += 7) seen.push(speed(L, L.single.t[j] - L.single.t[j - 1]));
        }
      } else if (r.kind === 'digital' || r.kind === 'value') { list(r.points, 'points'); L.pt = r.points.map(function (p) { return num(p[0], 'time') / hz; }); L.pv = r.points.map(function (p) { return num(p[1], 'level'); }); L.min = Math.min.apply(null, L.pv); L.max = Math.max.apply(null, L.pv); }
      else if (r.kind === 'events') { L.items = list(r.items, 'events').map(function (p) { return [num(p[0], 'time'), label(p[1])]; }); L.et = L.items.map(function (p) { return p[0] / hz; }); }
      else if (r.kind === 'spans') { L.items = list(r.items, 'spans').map(function (p) { return [num(p[0], 'time'), num(p[1], 'time'), label(p[2])]; }); L.sEnd = L.items.map(function (p) { return p[1] / hz; }); }
      else return;                                   // an unknown lane kind is left out, not guessed at
      lanes.push(L);
    });
    var names = Object.keys(units);
    head.speedUnit = names.length === 1 ? names[0] + '/min' : 'per min';
    return Promise.all(waits).then(function () { return { head: head, hz: hz, lanes: lanes, curves: curves, vmax: topSpeed(seen), base: base }; });
  }
  function show(state) {
    // The one place a loaded trace replaces the one on screen. Slices still arriving for the old trace see a
    // new generation and are ignored.
    generation++; HZ = state.hz; lanes = state.lanes; curves = state.curves; vmax = state.vmax; objectBase = state.base;
    meta = state.head; T0 = 0; T1 = meta.end / HZ + 0.02;
    document.getElementById('title').textContent = meta.title || 'Untitled run'; document.getElementById('note').textContent = meta.note || '';
    var legend = document.getElementById('legend'); legend.textContent = '';
    curves.forEach(function (L) { var key = document.createElement('span'), dot = document.createElement('i'); key.className = 'key'; dot.className = 'k' + L.color; key.appendChild(dot); key.appendChild(document.createTextNode(L.name)); legend.appendChild(key); });
    var views = document.getElementById('views'); views.textContent = '';
    [['Whole program', 0, meta.end + 0.02 * HZ]].concat(meta.bookmarks || []).forEach(function (bm) {
      var btn = document.createElement('button'); btn.type = 'button'; btn.textContent = bm[0]; btn.onclick = function () { view(bm[1] / HZ, bm[2] / HZ); }; views.appendChild(btn); });
    readout.textContent = 'Move over the trace to read values. Drag to pan, scroll or pinch to zoom.';
    layout(); resize();
    var first = (meta.bookmarks || [])[0], want = !opened && /t=([0-9.]+)-([0-9.]+)/.exec(location.hash);
    if (pendingWindow) { view(pendingWindow[0], pendingWindow[1]); pendingWindow = null; }
    else if (want) view(+want[1], +want[2]); else if (first) view(first[1] / HZ, first[2] / HZ); else view(T0, T1);
    opened = true;
  }
  function load(file, btn, win, failed) {
    pendingWindow = win || null; blank();
    Array.prototype.forEach.call(document.querySelectorAll('#picker button'), function (x) { x.setAttribute('aria-pressed', x === btn ? 'true' : 'false'); });
    readout.textContent = 'Loading.'; reveal();
    // Only the most recent request may be shown: an earlier one that finishes late is dropped.
    var mine = ++asked, current = function () { return mine === asked; };
    fetchJSON(file).then(function (pack) { if (!current()) throw STALE; return build(pack, file, current); }).then(function (state) { if (!current()) throw STALE; show(state); }).catch(function (e) { if (e === STALE || !current()) return; blank(); if (failed) failed(); readout.textContent = 'That recording could not be shown: ' + (e && e.message ? e.message : 'it could not be loaded') + '.'; });
  }
  // Asking for another trace removes the one on screen at once: its drawing, title, note, legend and views.
  // Nothing of it remains under a new heading while the new one loads, or if the new one fails.
  function blank() {
    meta = null; lanes = []; curves = []; generation++;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, cv.width, cv.height);
    document.getElementById('title').textContent = 'Loading'; document.getElementById('note').textContent = '';
    document.getElementById('legend').textContent = ''; document.getElementById('views').textContent = ''; document.getElementById('span').textContent = '';
  }
  function reveal() { document.getElementById('scope').hidden = false; var e = document.getElementById('empty'); if (e) e.hidden = true; }
  // Choosing an example or a file leaves any run that was open.
  function leaveRun() { if (/(^|[#&])run=/.test(location.hash)) { history.replaceState(null, '', location.pathname + location.search); window.dispatchEvent(new Event('hashchange')); } }
  var runOpen = /(^|[#&])run=/.test(location.hash);
  PROGRAMS.forEach(function (p) { var btn = document.createElement('button'); btn.type = 'button'; btn.textContent = p[1]; btn.setAttribute('aria-pressed', 'false'); btn.onclick = function () { leaveRun(); load(p[0], btn); }; document.getElementById('picker').appendChild(btn); if (linked && p[0] === linked && !runOpen) load(p[0], btn); });
  // A file from this computer is read here in the browser; it goes nowhere. Only a single-file pack can be
  // opened this way, because an indexed pack names pieces that live in the store.
  document.getElementById('file').addEventListener('change', function (e) {
    var f = e.target.files && e.target.files[0]; if (!f) return;
    leaveRun(); Array.prototype.forEach.call(document.querySelectorAll('#picker button'), function (x) { x.setAttribute('aria-pressed', 'false'); });
    readout.textContent = 'Loading.'; reveal();
    var mine = ++asked, current = function () { return mine === asked; }; pendingWindow = null; blank();
    f.arrayBuffer().then(decode).then(function (pack) { if (!current()) throw STALE; return build(pack, 'local:', current); }).then(function (state) { if (!current()) throw STALE; show(state); }).catch(function (err) { if (err === STALE || !current()) return; blank(); readout.textContent = 'That file could not be shown: ' + (err && err.message ? err.message : 'it is not a view pack') + '.'; });
  });

  // For the run page: show the pack at this address, optionally at a window [from, to] in seconds.
  window.g2view = { fetchJSON: fetchJSON, load: function (url, win, failed) { load(url, null, win, failed); } };

  document.getElementById('z-in').onclick = function () { zoom(0.5); };
  document.getElementById('z-out').onclick = function () { zoom(2); };
  document.getElementById('p-left').onclick = function () { pan(-0.3); };
  document.getElementById('p-right').onclick = function () { pan(0.3); };
  cv.addEventListener('wheel', function (e) { e.preventDefault(); var r = cv.getBoundingClientRect(); zoom(e.deltaY > 0 ? 1.25 : 0.8, tAt(e.clientX - r.left)); }, { passive: false });
  cv.addEventListener('keydown', function (e) { if (e.key === 'ArrowLeft') pan(-0.15); else if (e.key === 'ArrowRight') pan(0.15); else if (e.key === '+' || e.key === '=') zoom(0.6); else if (e.key === '-') zoom(1.6); else return; e.preventDefault(); });
  var pts = new Map(), pinch = 0;
  cv.addEventListener('pointerdown', function (e) { cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, e.clientX); pinch = 0; });
  cv.addEventListener('pointermove', function (e) {
    var r = cv.getBoundingClientRect(), x = e.clientX - r.left;
    if (pts.has(e.pointerId)) { var prev = pts.get(e.pointerId); pts.set(e.pointerId, e.clientX);
      if (pts.size === 1) { var dt = (prev - e.clientX) / (W - PAD.l - PAD.r) * (b - a); view(a + dt, b + dt); }
      else if (pts.size === 2) { var xs = Array.from(pts.values()), d = Math.abs(xs[0] - xs[1]); if (pinch && d > 8) zoom(pinch / d, tAt((xs[0] + xs[1]) / 2 - r.left)); pinch = d; } }
    cursor = tAt(x); say(cursor); draw();
  });
  function up(e) { pts.delete(e.pointerId); pinch = 0; }
  cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
  cv.addEventListener('pointerleave', function () { cursor = null; draw(); });
  window.addEventListener('resize', resize);
  if (window.matchMedia) window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', draw);
})();
