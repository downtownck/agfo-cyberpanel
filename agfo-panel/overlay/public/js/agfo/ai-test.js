/* AI Test Merkezi */
(function () {
  'use strict';
  var root = document.getElementById('ait');
  if (!root || root.dataset.on) return;
  root.dataset.on = '1';
  var $ = function (id) { return document.getElementById(id); };
  var KEY = 'agfo-ai-test', LIMIT = 6, ALL = [], SEL = [], busy = 0;
  var EFFORT = { low: 'düşük', medium: 'orta', high: 'yüksek' };
  try { SEL = JSON.parse(localStorage.getItem(KEY) || '[]').slice(0, LIMIT); } catch (e) { SEL = []; }
  function el(tag, text, cls) { var n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; }
  function num(n) { return Number(n).toLocaleString('tr-TR'); }
  function same(a, b) { return a.p === b.p && a.m === b.m; }
  function picked(m) { return SEL.some(function (s) { return same(s, m); }); }
  function call(path, body) {
    return fetch('/admin/ai-test/' + path, { method: body ? 'POST' : 'GET', credentials: 'same-origin', headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': root.dataset.csrf }, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) {
        if (r.status === 401 || r.status === 419) { location.reload(); throw new Error('Oturum süresi doldu'); }
        return r.text().then(function (t) { var j; try { j = JSON.parse(t); } catch (e) { throw new Error('Yanıt okunamadı (HTTP ' + r.status + ')'); } if (!r.ok) throw new Error(j.message || 'HTTP ' + r.status); return j; });
      });
  }
  function toggle(m) {
    if (picked(m)) SEL = SEL.filter(function (s) { return !same(s, m); });
    else if (SEL.length < LIMIT) SEL.push({ p: m.p, m: m.m, l: m.l });
    try { localStorage.setItem(KEY, JSON.stringify(SEL)); } catch (e) { /* yoksay */ }
    list(); chips();
  }
  function chips() {
    var box = $('ait-sel'); box.textContent = '';
    if (!SEL.length) box.appendChild(el('span', 'En fazla ' + LIMIT + ' model seçin'));
    SEL.forEach(function (m) { var b = el('button', m.l + ' · ' + m.m); b.type = 'button'; b.setAttribute('aria-label', m.m + ' kaldır'); b.onclick = function () { toggle(m); }; box.appendChild(b); });
    $('ait-go').disabled = busy > 0 || !SEL.length;
  }
  function list() {
    var box = $('ait-list'), top = box.scrollTop, words = $('ait-f').value.toLocaleLowerCase('en').split(/\s+/).filter(Boolean), p = $('ait-p').value;
    var hit = ALL.filter(function (m) { var s = (m.l + ' ' + m.m).toLowerCase(); return (!p || m.p === p) && words.every(function (w) { return s.indexOf(w) >= 0; }); });
    box.textContent = '';
    if (!hit.length) box.appendChild(el('p', 'Model yok'));
    hit.slice(0, 200).forEach(function (m) {
      var b = el('button'); b.type = 'button'; b.setAttribute('aria-pressed', picked(m) ? 'true' : 'false');
      b.appendChild(el('span', m.m)); b.appendChild(el('small', m.l + (m.f ? ' · ücretsiz' : ''))); b.onclick = function () { toggle(m); }; box.appendChild(b);
    });
    box.scrollTop = top;
  }
  function card(m) {
    var c = el('article', undefined, 'ait-card'), h = el('header'), t = el('div', undefined, 'ait-text'), f = el('footer');
    h.appendChild(el('h3', m.m)); h.appendChild(el('small', m.l)); c.appendChild(h); c.appendChild(t); c.appendChild(f); $('ait-out').appendChild(c);
    return { text: t, foot: f };
  }
  function fill(c, r) {
    c.foot.textContent = '';
    if (r.error) { c.text.textContent = r.error; c.text.classList.add('ait-bad'); } else c.text.textContent = r.body || '';
    var bits = [(r.ms / 1000).toLocaleString('tr-TR', { maximumFractionDigits: 1 }) + ' sn'];
    if (r.tokens_in != null || r.tokens_out != null) bits.push(num(r.tokens_in || 0) + ' giriş / ' + num(r.tokens_out || 0) + ' çıkış token');
    if (r.cost != null) bits.push('$' + Number(r.cost).toFixed(5));
    if (r.effort) bits.push('düşünme ' + (EFFORT[r.effort] || r.effort));
    if (Number(r.cut)) bits.push('sınırda kesildi');
    c.foot.appendChild(el('small', bits.join(' · ')));
    if (r.body) { var b = el('button', 'Kopyala'); b.type = 'button'; b.onclick = function () { navigator.clipboard.writeText(r.body).then(function () { b.textContent = 'Kopyalandı'; setTimeout(function () { b.textContent = 'Kopyala'; }, 1500); }); }; c.foot.appendChild(b); }
  }
  function go() {
    var q = $('ait-q').value.trim();
    if (!q) { $('ait-q').focus(); return; }
    if (busy || !SEL.length) return;
    var run = SEL.slice(); busy = run.length; chips(); $('ait-out').textContent = '';
    call('baslat', { prompt: q, system: $('ait-s').value.trim() }).then(function (j) {
      run.forEach(function (m) {
        var c = card(m), t0 = Date.now(), tick = setInterval(function () { c.text.textContent = Math.round((Date.now() - t0) / 1000) + ' sn…'; }, 1000);
        c.text.textContent = 'Yanıt bekleniyor…';
        call('calistir', { id: j.id, p: m.p, m: m.m, max: Number($('ait-max').value), effort: $('ait-e').value })
          .catch(function (e) { return { error: e.message, ms: Date.now() - t0 }; })
          .then(function (r) { clearInterval(tick); fill(c, r); busy--; chips(); });
      });
    }).catch(function (e) { busy = 0; chips(); $('ait-out').appendChild(el('p', e.message, 'ait-bad')); });
  }
  $('ait-go').addEventListener('click', go);
  $('ait-f').addEventListener('input', list);
  $('ait-p').addEventListener('change', list);
  var old = null; try { old = JSON.parse($('ait-old').textContent); } catch (e) { old = null; }
  if (old) { $('ait-q').value = old.prompt; $('ait-s').value = old.system; old.results.forEach(function (r) { fill(card({ m: r.model, l: r.l }), r); }); }
  chips();
  call('modeller').then(function (j) {
    ALL = j.models;
    var seen = {}; ALL.forEach(function (m) { seen[m.p] = m.l; });
    Object.keys(seen).sort(function (a, b) { return seen[a].localeCompare(seen[b]); }).forEach(function (p) { var o = el('option', seen[p]); o.value = p; $('ait-p').appendChild(o); });
    var bad = Object.keys(j.errors || {}); if (bad.length) { $('ait-err').hidden = false; $('ait-err').textContent = 'Listesi alınamayan: ' + bad.map(function (k) { return k + ' (' + j.errors[k] + ')'; }).join(', '); }
    list();
  }).catch(function (e) { $('ait-list').textContent = e.message; });
})();
