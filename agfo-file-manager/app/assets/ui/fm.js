/* AGFO File Manager - yeni arayuz. AgfoFM.mount(kutu, {servers: [{key, label, base}], server, path, onNavigate}) */
(function () {
  'use strict';
  var IMG = /\.(png|jpe?g|gif|webp|avif|svg|ico|bmp)$/i, VID = /\.(mp4|webm|mov|m4v)$/i, AUD = /\.(mp3|wav|ogg|m4a|flac)$/i,
    ARC = /\.(zip|tar|tgz|tar\.gz|tar\.bz2|tar\.xz)$/i, BIN = /\.(gz|bz2|xz|7z|rar|pdf|docx?|xlsx?|pptx?|exe|so|deb|iso|sqlite3?|db|mmdb|woff2?|ttf|eot|otf|jar|pyc|sql\.gz)$/i;
  var MODES = { js: 'javascript', mjs: 'javascript', ts: 'typescript', jsx: 'jsx', tsx: 'tsx', php: 'php', py: 'python', css: 'css', scss: 'scss', html: 'html', htm: 'html', twig: 'twig',
    json: 'json', md: 'markdown', sh: 'sh', bash: 'sh', yml: 'yaml', yaml: 'yaml', xml: 'xml', sql: 'sql', ini: 'ini', conf: 'apache_conf', service: 'ini', timer: 'ini', toml: 'toml', log: 'text', txt: 'text' };
  var PLACES = [['/home', 'Siteler', 'globe2'], ['/', 'Sunucu', 'hdd-stack'], ['/root', 'root', 'house'], ['/usr/local/lsws/conf', 'Web sunucusu', 'sliders'], ['/etc', 'Ayarlar', 'gear'],
    ['/opt', 'Araçlar', 'box-seam'], ['/var/log', 'Günlükler', 'journal-text'], ['/tmp', 'Geçici', 'clock-history']];
  var CHUNK = 8 * 1024 * 1024;

  function h(tag, attr, kids) {
    var n = document.createElement(tag);
    Object.keys(attr || {}).forEach(function (k) {
      var v = attr[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') n.className = v; else if (k === 'text') n.textContent = v; else if (k.slice(0, 2) === 'on') n.addEventListener(k.slice(2), v);
      else if (k in n && k !== 'list' && typeof v !== 'string') n[k] = v; else n.setAttribute(k, v === true ? '' : v);
    });
    [].concat(kids || []).forEach(function (c) { if (c !== null && c !== undefined && c !== false) n.append(c); });
    return n;
  }
  function icon(name) { return h('i', { class: 'bi bi-' + name, 'aria-hidden': 'true' }); }
  function store(k, v) { try { if (v === undefined) return JSON.parse(localStorage.getItem('agfo_fm_' + k)); localStorage.setItem('agfo_fm_' + k, JSON.stringify(v)); } catch (e) { return null; } }
  function size(b) { var u = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0; b = Number(b || 0); while (b >= 1024 && i < 4) { b /= 1024; i++; } return (i && b < 100 ? b.toFixed(1).replace('.', ',') : Math.round(b)) + ' ' + u[i]; }
  function when(t) { return new Date(t * 1000).toLocaleString('tr-TR', { dateStyle: 'short', timeStyle: 'short' }); }
  function join(p, n) { return (p === '/' ? '' : p) + '/' + n; }
  function parent(p) { return p.replace(/\/[^/]*$/, '') || '/'; }
  function look(e) {
    if (e.t === 'd') return ['folder-fill', 'dir'];
    if (IMG.test(e.n)) return ['image', 'img']; if (VID.test(e.n)) return ['film', 'img']; if (AUD.test(e.n)) return ['music-note-beamed', 'img'];
    if (ARC.test(e.n) || /\.(gz|bz2|xz|7z|rar)$/i.test(e.n)) return ['file-earmark-zip', 'arc'];
    if (/\.pdf$/i.test(e.n)) return ['file-earmark-pdf', 'pdf']; if (/\.(docx?|odt)$/i.test(e.n)) return ['file-earmark-word', 'doc']; if (/\.(xlsx?|csv)$/i.test(e.n)) return ['file-earmark-spreadsheet', 'xls'];
    if (/\.(log|txt|md)$/i.test(e.n)) return ['file-earmark-text', 'txt'];
    if (/\.(php|js|mjs|ts|css|scss|html?|py|sh|json|ya?ml|xml|sql|twig|conf|ini|toml|service|timer)$/i.test(e.n) || /^\.(ht|env|git|user|bash|profile)/.test(e.n)) return ['file-earmark-code', 'code'];
    return ['file-earmark', 'txt'];
  }

  function FM(root, opt) {
    var S = { server: opt.server, path: opt.path || store('path_' + opt.server) || '/home', entries: [], sel: new Set(), last: null, sort: store('sort') || ['n', 1], grid: !!store('grid'), hidden: store('hidden') !== false,
      filter: '', clip: null, hist: [], mode: 'list', seq: 0 };
    var el = {}, menu = null;
    function srv() { return opt.servers.filter(function (s) { return s.key === S.server; })[0]; }
    function url(op, q) { return srv().base + 'api/files/' + op + (q ? '?' + new URLSearchParams(q) : ''); }
    function answer(r) {
      return r.json().catch(function () { return { ok: false, error: r.status === 404 ? 'Oturum bitti; sayfayı yenileyin' : 'HTTP ' + r.status }; }).then(function (j) {
        if (!r.ok || !j.ok) { var e = new Error(j.error || 'HTTP ' + r.status); e.code = r.status; throw e; } return j;
      });
    }
    function get(op, q) { return fetch(url(op, q), { credentials: 'same-origin' }).then(answer); }
    function post(op, body) { return fetch(url(op), { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-AGFO-FM': '1' }, body: JSON.stringify(body) }).then(answer); }
    function toast(text, bad, act) {
      var t = h('div', { class: 'afm-toast' + (bad ? ' bad' : ''), role: 'status' }, [h('span', { text: text }), act && h('button', { type: 'button', text: act[0], onclick: function () { t.remove(); act[1](); } })]);
      el.toasts.append(t); setTimeout(function () { t.remove(); }, act ? 9000 : bad ? 7000 : 3000);
    }
    function oops(e) { toast(e.message || String(e), true); }
    function busy(on) { el.bar.classList.toggle('on', on); }
    function run(p, msg) { busy(true); return p.then(function (r) { if (msg) toast(msg); return r; }, function (e) { oops(e); throw e; }).finally(function () { busy(false); }); }
    function quiet() {}

    /* --- pencere --- */
    function dialog(title, body, buttons, wide) {
      var back = document.activeElement, box;
      var d = h('div', { class: 'afm-modal' + (wide ? ' wide' : ''), onmousedown: function (ev) { if (ev.target === d && !wide) close(); } }, [
        box = h('form', { class: 'afm-dialog', role: 'dialog', 'aria-modal': 'true', 'aria-label': title, onsubmit: function (ev) { ev.preventDefault(); var b = buttons.filter(function (x) { return x.main; })[0]; if (b) b.run(close); } }, [
          h('header', {}, [h('strong', { text: title }), h('button', { type: 'button', class: 'afm-x', 'aria-label': 'Kapat', onclick: function () { close(); } }, icon('x-lg'))]), h('div', { class: 'afm-body' }, body),
          buttons.length ? h('footer', {}, buttons.map(function (b) { return h('button', { type: b.main ? 'submit' : 'button', class: 'afm-btn' + (b.main ? b.danger ? ' danger' : ' main' : ''), text: b.text, onclick: b.main ? null : function () { b.run ? b.run(close) : close(); } }); })) : null])]);
      function key(ev) { if (ev.key === 'Escape' && !wide) { ev.stopPropagation(); close(); } }
      function close() { document.removeEventListener('keydown', key, true); d.remove(); if (back && back.focus) back.focus(); }
      document.addEventListener('keydown', key, true); el.root.append(d);
      var f = box.querySelector('input,textarea,select') || box.querySelector('footer .main,footer .danger'); if (f) { f.focus(); if (f.select && f.type === 'text') { var i = f.value.lastIndexOf('.'); f.setSelectionRange(0, i > 0 ? i : f.value.length); } }
      return close;
    }
    function ask(title, value, text, done) {
      var i = h('input', { type: 'text', class: 'afm-in', value: value, spellcheck: 'false', autocomplete: 'off' });
      dialog(title, i, [{ text: 'Vazgeç' }, { text: text, main: true, run: function (close) { var v = i.value.trim(); if (v) { close(); done(v); } } }]);
    }
    function sure(title, text, ok, done) { dialog(title, h('p', { text: text }), [{ text: 'Vazgeç' }, { text: ok, main: true, danger: true, run: function (close) { close(); done(); } }]); }

    /* --- gezinme --- */
    function open(path, keep) {
      var seq = ++S.seq; busy(true);
      return get('list', { path: path }).then(function (r) {
        if (seq !== S.seq) return;
        if (!keep) { if (S.mode === 'list' && S.path !== r.path) S.hist.push(S.path); S.sel.clear(); S.filter = ''; el.find.value = ''; }
        S.mode = 'list'; S.path = r.path; S.entries = r.entries; S.free = r.free; S.total = r.total; S.last = null;
        store('path_' + S.server, r.path); if (opt.onNavigate) opt.onNavigate(S.server, r.path);
        draw(); if (!keep) el.main.scrollTop = 0;
      }).catch(function (e) { if (seq === S.seq) { oops(e); if (!S.entries.length && path !== '/') open('/'); } }).finally(function () { if (seq === S.seq) busy(false); });
    }
    function again() { return S.mode === 'trash' ? trash() : S.mode === 'search' ? find(S.q, S.inside) : open(S.path, true); }
    function up() { if (S.mode !== 'list') return open(S.path); if (S.path !== '/') open(parent(S.path)); }
    function find(q, inside) {
      var seq = ++S.seq; busy(true);
      return get('search', { path: S.path, q: q, content: inside ? '1' : '0' }).then(function (r) {
        if (seq !== S.seq) return; S.mode = 'search'; S.q = q; S.inside = inside; S.entries = r.entries; S.more = r.more; S.sel.clear(); draw();
      }).catch(oops).finally(function () { if (seq === S.seq) busy(false); });
    }
    function trash() {
      var seq = ++S.seq; busy(true);
      return get('trash').then(function (r) {
        if (seq !== S.seq) return; S.mode = 'trash'; S.sel.clear();
        S.entries = r.items.map(function (x) { return { n: x.path.split('/').pop(), id: x.id, d: parent(x.path), t: x.t, s: x.s, m: x.at, p: '', o: '' }; }); draw();
      }).catch(oops).finally(function () { if (seq === S.seq) busy(false); });
    }
    function idOf(e) { return e.id || (e.d ? join(e.d, e.n) : e.n); }
    function rows() {
      var f = S.mode === 'list' ? S.filter.toLocaleLowerCase('tr') : '', k = S.sort[0], dir = S.sort[1];
      return S.entries.filter(function (e) { return (S.hidden || S.mode !== 'list' || e.n[0] !== '.') && (!f || e.n.toLocaleLowerCase('tr').indexOf(f) >= 0); }).sort(function (a, b) {
        if ((a.t === 'd') !== (b.t === 'd')) return a.t === 'd' ? -1 : 1;
        var c = k === 'n' ? 0 : a[k] < b[k] ? -1 : a[k] > b[k] ? 1 : 0;
        return (c || a.n.localeCompare(b.n, 'tr', { numeric: true, sensitivity: 'base' })) * dir;
      });
    }
    function picked() { return S.entries.filter(function (e) { return S.sel.has(idOf(e)); }); }
    function where(list) { return list[0] && list[0].d && S.mode === 'search' ? list[0].d : S.path; }
    function names(list) { return list.map(function (e) { return e.n; }); }
    /** Arama sonuclari farkli klasorlerde olabilir: her klasor icin ayri istek. */
    function each(list, fn) {
      var by = {}; list.forEach(function (e) { var d = S.mode === 'search' ? e.d : S.path; (by[d] = by[d] || []).push(e.n); });
      return Object.keys(by).reduce(function (p, d) { return p.then(function () { return fn(d, by[d]); }); }, Promise.resolve());
    }

    /* --- cizim --- */
    var COLS = [['n', 'Ad'], ['s', 'Boyut'], ['m', 'Tarih'], ['p', 'İzin'], ['o', 'Sahip']];
    function draw() {
      var list = rows(); S.rows = list; el.root.classList.toggle('grid', S.grid); el.root.dataset.mode = S.mode;
      crumbs(); side(); actions();
      var body = document.createDocumentFragment();
      list.forEach(function (e) {
        var id = idOf(e), l = look(e), on = S.sel.has(id);
        var tr = h('div', { class: 'afm-row' + (on ? ' on' : '') + (e.n[0] === '.' ? ' dim' : '') + (S.clip && S.clip.move && S.clip.server === S.server && S.clip.path === (e.d || S.path) && S.clip.names.indexOf(e.n) >= 0 ? ' cut' : ''), role: 'row', 'aria-selected': on ? 'true' : 'false', draggable: S.mode === 'list' ? 'true' : null }, [
          h('span', { class: 'afm-ck', role: 'gridcell' }, h('input', { type: 'checkbox', checked: on, tabindex: '-1', 'aria-label': 'Seç: ' + e.n })),
          h('span', { class: 'afm-n', role: 'gridcell' }, [S.grid && IMG.test(e.n) && e.s < 3e6 && S.mode !== 'trash' ? h('img', { class: 'afm-thumb', loading: 'lazy', alt: '', src: url('download', { path: join(e.d || S.path, e.n) }) }) : h('i', { class: 'afm-i ' + l[1] + ' bi bi-' + l[0] }),
            h('span', { class: 'afm-t' }, [h('a', { href: '#', tabindex: '-1', text: e.n, title: e.n }), e.l && h('small', { text: '→ ' + e.l }), e.d && h('small', { text: e.d }), e.h && h('code', { text: e.h[0] + ': ' + e.h[1] })])]),
          h('span', { class: 'afm-s', role: 'gridcell', text: e.t === 'd' ? '' : size(e.s) }), h('span', { class: 'afm-m', role: 'gridcell', text: when(e.m) }),
          h('span', { class: 'afm-p', role: 'gridcell' }, e.p ? h('code', { text: e.p }) : null), h('span', { class: 'afm-o', role: 'gridcell', text: e.o === e.g || !e.g ? e.o : e.o + ':' + e.g }),
          h('button', { type: 'button', class: 'afm-more', tabindex: '-1', 'aria-label': 'Menü: ' + e.n }, icon('three-dots'))]);
        tr._e = e; body.append(tr);
      });
      if (!list.length) body.append(h('div', { class: 'afm-empty' }, [icon(S.mode === 'trash' ? 'trash3' : S.mode === 'search' || S.filter ? 'search' : 'folder2-open'), h('p', { text: S.mode === 'trash' ? 'Çöp kutusu boş' : S.mode === 'search' || S.filter ? 'Sonuç yok' : 'Klasör boş' })]));
      el.rows.replaceChildren(body);
      el.head.replaceChildren(h('span', { class: 'afm-ck' }, h('input', { type: 'checkbox', 'aria-label': 'Hepsini seç', checked: list.length > 0 && S.sel.size >= list.length, onchange: function () { S.sel = new Set(this.checked ? S.rows.map(idOf) : []); paint(); } })),
        ...COLS.map(function (c) { return h('button', { type: 'button', class: 'afm-' + c[0], onclick: function () { S.sort = [c[0], S.sort[0] === c[0] ? -S.sort[1] : c[0] === 'n' ? 1 : -1]; store('sort', S.sort); draw(); } }, [S.mode === 'trash' && c[0] === 'm' ? 'Silinme' : c[1], S.sort[0] === c[0] && icon(S.sort[1] > 0 ? 'caret-up-fill' : 'caret-down-fill')]); }), h('span', { class: 'afm-more' }));
      foot();
    }
    function paint() {
      [].forEach.call(el.rows.children, function (r) { if (!r._e) return; var on = S.sel.has(idOf(r._e)); r.classList.toggle('on', on); r.setAttribute('aria-selected', on); r.querySelector('input').checked = on; });
      var all = el.head.querySelector('input'); if (all) all.checked = S.rows.length > 0 && S.sel.size >= S.rows.length;
      actions(); foot();
    }
    function foot() {
      var p = picked(), d = S.rows.filter(function (e) { return e.t === 'd'; }).length;
      el.foot.replaceChildren(h('span', { text: p.length ? p.length + ' seçili · ' + size(p.reduce(function (a, e) { return a + e.s; }, 0)) : d + ' klasör, ' + (S.rows.length - d) + ' dosya' + (S.mode === 'search' && S.more ? ' · ilk sonuçlar' : '') }),
        S.total ? h('span', { class: 'afm-disk', title: size(S.total - S.free) + ' / ' + size(S.total) }, [h('i', {}, h('b', { style: 'width:' + Math.round((1 - S.free / S.total) * 100) + '%' })), 'Boş: ' + size(S.free)]) : '');
    }
    function crumbs() {
      var kids = [];
      if (S.mode === 'trash') kids = [h('b', { text: 'Çöp kutusu' })];
      else {
        var acc = ''; kids.push(h('button', { type: 'button', onclick: function () { open('/'); }, 'aria-label': 'Kök' }, icon('hdd')));
        S.path.split('/').filter(Boolean).forEach(function (x) { acc += '/' + x; var to = acc; kids.push(h('i', { text: '/' }), h('button', { type: 'button', text: x, 'data-drop': to, onclick: function () { open(to); } })); });
        if (S.mode === 'search') kids.push(h('b', { text: '“' + S.q + '”' }));
        kids.push(h('button', { type: 'button', class: 'afm-edit', 'aria-label': 'Yolu yaz', onclick: typePath }, icon('pencil')));
      }
      el.crumb.replaceChildren(...kids); el.crumb.scrollLeft = 1e6;
      var fav = store('fav_' + S.server) || [], is = fav.indexOf(S.path) >= 0;
      el.star.replaceChildren(icon(is ? 'star-fill' : 'star')); el.star.classList.toggle('on', is); el.star.setAttribute('aria-pressed', is);
    }
    function typePath() {
      var i = h('input', { type: 'text', class: 'afm-in', value: S.path, spellcheck: 'false', 'aria-label': 'Yol', onkeydown: function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); open(i.value.trim() || '/').then(crumbs); } if (ev.key === 'Escape') crumbs(); ev.stopPropagation(); }, onblur: function () { crumbs(); } });
      el.crumb.replaceChildren(i); i.focus(); i.select();
    }
    function side() {
      var fav = store('fav_' + S.server) || [];
      function item(p, label, ic) { return h('button', { type: 'button', class: S.mode !== 'trash' && S.path === p ? 'on' : '', title: p, 'data-drop': p, onclick: function () { open(p); } }, [icon(ic), h('span', { text: label })]); }
      el.side.replaceChildren(...PLACES.map(function (p) { return item(p[0], p[1], p[2]); }), fav.length ? h('hr') : '', ...fav.map(function (p) { return item(p, p === '/' ? '/' : p.split('/').slice(-2).join('/'), 'star'); }), h('hr'),
        h('button', { type: 'button', class: S.mode === 'trash' ? 'on' : '', onclick: trash }, [icon('trash3'), h('span', { text: 'Çöp kutusu' })]));
    }
    function star() { var k = 'fav_' + S.server, f = store(k) || [], i = f.indexOf(S.path); if (i >= 0) f.splice(i, 1); else f.push(S.path); store(k, f); crumbs(); side(); }

    /* --- islemler --- */
    function acts(list) {
      var one = list.length === 1 ? list[0] : null, a = [];
      if (S.mode === 'trash') {
        if (list.length) a.push(['Geri al', 'arrow-counterclockwise', function () { run(post('restore', { ids: list.map(idOf) }), 'Geri alındı').then(trash, quiet); }], ['Kalıcı sil', 'x-octagon', function () { sure('Kalıcı sil', list.length + ' öğe geri getirilemeyecek.', 'Kalıcı sil', function () { run(post('purge', { ids: list.map(idOf) }), 'Silindi').then(trash, quiet); }); }, 1]);
        else if (S.entries.length) a.push(['Çöpü boşalt', 'trash3', function () { sure('Çöpü boşalt', S.entries.length + ' öğe geri getirilemeyecek.', 'Boşalt', function () { run(post('purge', {}), 'Boşaltıldı').then(trash, quiet); }); }, 1]);
        return a;
      }
      if (!list.length) {
        a.push(['Yükle', 'upload', function () { el.pick.click(); }, 2], ['Yeni klasör', 'folder-plus', function () { ask('Yeni klasör', 'yeni-klasor', 'Oluştur', function (v) { run(post('mkdir', { path: S.path, name: v })).then(again, quiet); }); }],
          ['Yeni dosya', 'file-earmark-plus', function () { ask('Yeni dosya', 'yeni.txt', 'Oluştur', function (v) { run(post('touch', { path: S.path, name: v })).then(function () { return again(); }).then(function () { edit(join(S.path, v)); }, quiet); }); }]);
      } else {
        if (one) a.push([one.t === 'd' ? 'Aç' : 'Aç', one.t === 'd' ? 'folder2-open' : 'eye', function () { act(one); }]);
        if (one && one.t === 'f' && (IMG.test(one.n) || BIN.test(one.n) || ARC.test(one.n)) && /\.svg$/i.test(one.n)) a.push(['Düzenle', 'pencil-square', function () { edit(join(where(list), one.n)); }]);
        if (list.some(function (e) { return e.t === 'f'; })) a.push(['İndir', 'download', function () { list.filter(function (e) { return e.t === 'f'; }).forEach(function (e, i) { setTimeout(function () { save(e); }, i * 400); }); }]);
        a.push(['Kopyala', 'copy', function () { clip(false); }], ['Kes', 'scissors', function () { clip(true); }]);
        if (one) a.push(['Yeniden adlandır', 'input-cursor-text', function () { rename(one); }]);
        if (one && one.t === 'f' && ARC.test(one.n)) a.push(['Arşivi aç', 'box-arrow-up', function () { run(post('unzip', { path: join(where(list), one.n) })).then(function (r) { toast('Açıldı: ' + r.name); again(); }, quiet); }]);
        if (S.mode === 'list') a.push(['Arşivle', 'file-earmark-zip', function () { pack(list); }]);
        a.push(['İzinler', 'shield-lock', function () { chmod(list); }], ['Bilgi', 'info-circle', function () { info(list); }], ['Sil', 'trash3', function () { remove(list); }, 1]);
      }
      if (S.clip && S.mode === 'list' && (!list.length || (one && one.t === 'd'))) a.push(['Yapıştır', 'clipboard-check', function () { paste(one && one.t === 'd' ? join(S.path, one.n) : S.path); }, 2]);
      return a;
    }
    function actions() { el.acts.replaceChildren(...acts(picked()).map(function (a) { return h('button', { type: 'button', class: 'afm-btn' + (a[3] === 1 ? ' red' : a[3] === 2 ? ' main' : ''), onclick: a[2] }, [icon(a[1]), h('span', { text: a[0] })]); })); }
    function act(e) {
      if (S.mode === 'trash') return;
      var p = join(e.d || S.path, e.n);
      if (e.t === 'd') return open(p);
      if (IMG.test(e.n) || VID.test(e.n) || AUD.test(e.n)) return view(e, p);
      if (BIN.test(e.n) || ARC.test(e.n) || e.t !== 'f' || e.s > 5 * 1024 * 1024) return info([e]);
      edit(p, e.h && e.h[0]);
    }
    function save(e) { var a = h('a', { href: url('download', { path: join(e.d || S.path, e.n) }), download: e.n }); document.body.append(a); a.click(); a.remove(); }
    function clip(move) { var l = picked(); if (!l.length) return; S.clip = { server: S.server, path: where(l), names: names(l), move: move }; if (S.mode === 'search') S.clip.names = names(l.filter(function (e) { return e.d === S.clip.path; })); toast(S.clip.names.length + (move ? ' öğe kesildi' : ' öğe kopyalandı')); draw(); }
    function paste(to) {
      var c = S.clip; if (!c) return; if (c.server !== S.server) return toast('Sunucular arasında yapıştırılamaz', true);
      run(post(c.move ? 'move' : 'copy', { path: c.path, names: c.names, to: to }), c.move ? 'Taşındı' : 'Kopyalandı').then(function () { if (c.move) S.clip = null; again(); }, quiet);
    }
    function rename(e) { ask('Yeniden adlandır', e.n, 'Kaydet', function (v) { if (v !== e.n) run(post('rename', { path: e.d || S.path, name: e.n, to: v })).then(again, quiet); }); }
    function remove(list) {
      list = list || picked(); if (!list.length) return;
      sure('Sil', list.length === 1 ? list[0].n + ' çöp kutusuna taşınacak.' : list.length + ' öğe çöp kutusuna taşınacak.', 'Sil', function () {
        run(each(list, function (d, n) { return post('delete', { path: d, names: n }); })).then(function () { toast(list.length + ' öğe silindi', false, ['Çöp kutusu', trash]); again(); }, again);
      });
    }
    function pack(list) {
      var n = h('input', { type: 'text', class: 'afm-in', value: list.length === 1 ? list[0].n : (S.path.split('/').pop() || 'arsiv'), 'aria-label': 'Ad' }), k = h('select', { class: 'afm-in', 'aria-label': 'Tür' }, [h('option', { value: 'zip', text: '.zip' }), h('option', { value: 'tar', text: '.tar.gz' })]);
      dialog('Arşivle', h('div', { class: 'afm-line' }, [n, k]), [{ text: 'Vazgeç' }, { text: 'Oluştur', main: true, run: function (close) { close(); run(post('zip', { path: S.path, names: names(list), name: n.value.trim(), kind: k.value })).then(function (r) { toast('Hazır: ' + r.name); again(); }, quiet); } }]);
    }
    function chmod(list) {
      var v = parseInt(list[0].p || '0644', 8), boxes = [], inp = h('input', { type: 'text', class: 'afm-in', value: ('0000' + v.toString(8)).slice(-4), maxlength: '4', 'aria-label': 'İzin', oninput: function () { if (/^[0-7]{3,4}$/.test(inp.value)) { v = parseInt(inp.value, 8); boxes.forEach(function (b) { b[0].checked = !!(v & b[1]); }); } } });
      var g = h('div', { class: 'afm-perm' }, [h('span'), h('b', { text: 'Oku' }), h('b', { text: 'Yaz' }), h('b', { text: 'Çalıştır' })]);
      [['Sahip', 6], ['Grup', 3], ['Herkes', 0]].forEach(function (r) { g.append(h('b', { text: r[0] })); [4, 2, 1].forEach(function (b) { var bit = b << r[1], c = h('input', { type: 'checkbox', checked: !!(v & bit), 'aria-label': r[0] + ' ' + b, onchange: function () { v = c.checked ? v | bit : v & ~bit; inp.value = ('0000' + v.toString(8)).slice(-4); } }); boxes.push([c, bit]); g.append(c); }); });
      var rec = h('input', { type: 'checkbox' });
      dialog('İzinler' + (list.length > 1 ? ' · ' + list.length + ' öğe' : ' · ' + list[0].n), [g, inp, list.some(function (e) { return e.t === 'd'; }) ? h('label', { class: 'afm-chk' }, [rec, 'Alt klasörlere de uygula']) : null], [{ text: 'Vazgeç' }, { text: 'Uygula', main: true, run: function (close) { if (!/^[0-7]{3,4}$/.test(inp.value)) return inp.focus(); close(); run(each(list, function (d, n) { return post('chmod', { path: d, names: n, mode: inp.value, recursive: rec.checked }); }), 'İzinler değişti').then(again, quiet); } }]);
    }
    function info(list) {
      var one = list.length === 1 ? list[0] : null, s = h('dd', { text: '…' }), dl = h('dl', {}, one ? [h('dt', { text: 'Yol' }), h('dd', { text: join(one.d || S.path, one.n) }), h('dt', { text: 'Tarih' }), h('dd', { text: when(one.m) }), h('dt', { text: 'İzin' }), h('dd', { text: one.p }), h('dt', { text: 'Sahip' }), h('dd', { text: one.o + ':' + one.g })] : [h('dt', { text: 'Seçili' }), h('dd', { text: list.length + ' öğe' })]);
      dl.append(h('dt', { text: 'Boyut' }), s);
      var b = [{ text: 'Kapat' }]; if (one && one.t === 'f') { b.push({ text: 'Yolu kopyala', run: function (close) { navigator.clipboard.writeText(join(one.d || S.path, one.n)).then(function () { toast('Kopyalandı'); }, oops); close(); } }); if (!BIN.test(one.n) && !ARC.test(one.n) && one.s <= 5242880) b.push({ text: 'Düzenle', run: function (close) { close(); edit(join(one.d || S.path, one.n)); } }); b.push({ text: 'İndir', main: true, run: function (close) { close(); save(one); } }); }
      dialog(one ? one.n : 'Bilgi', dl, b);
      var tot = [0, 0, false]; each(list, function (d, n) { return post('size', { path: d, names: n }).then(function (r) { tot = [tot[0] + r.size, tot[1] + r.files, tot[2] || r.more]; }); }).then(function () { s.textContent = (tot[2] ? 'en az ' : '') + size(tot[0]) + ' · ' + tot[1] + ' dosya'; }, function (e) { s.textContent = e.message; });
    }
    function view(e, p) {
      var u = url('download', { path: p }), m = IMG.test(e.n) ? h('img', { src: u, alt: e.n }) : h(VID.test(e.n) ? 'video' : 'audio', { src: u, controls: true });
      dialog(e.n, h('div', { class: 'afm-view' }, m), [{ text: 'Kapat' }, { text: 'İndir', main: true, run: function () { save(e); } }]);
    }

    /* --- duzenleyici --- */
    var ace_ = null;
    function loadAce() {
      if (window.ace) return Promise.resolve(window.ace);
      return ace_ = ace_ || new Promise(function (ok, no) {
        var b = opt.assets + 'ace/'; var s = h('script', { src: b + 'ace.js' }); s.onload = function () { ace.config.set('basePath', b); var t = h('script', { src: b + 'ext-searchbox.js' }); document.head.append(t); ok(window.ace); }; s.onerror = function () { ace_ = null; no(new Error('Düzenleyici yüklenemedi')); }; document.head.append(s);
      });
    }
    function edit(p, line) {
      busy(true);
      Promise.all([get('read', { path: p }), loadAce()]).then(function (r) {
        var f = r[0], server = S.server, dirty = false, box = h('div', { class: 'afm-ace' }), st = h('span', { class: 'afm-state', text: '' }), ed;
        var btn = h('button', { type: 'button', class: 'afm-btn main', onclick: function () { put(false); } }, [icon('floppy'), h('span', { text: 'Kaydet' })]);
        var d = h('div', { class: 'afm-modal wide' }, h('div', { class: 'afm-dialog', role: 'dialog', 'aria-modal': 'true', 'aria-label': p }, [h('header', {}, [h('strong', { text: p.split('/').pop() }), h('small', { text: parent(p) }), st, h('button', { type: 'button', class: 'afm-btn', onclick: function () { ed.execCommand('find'); } }, [icon('search'), h('span', { text: 'Bul' })]), btn, h('button', { type: 'button', class: 'afm-x', 'aria-label': 'Kapat', onclick: shut }, icon('x-lg'))]), box]));
        el.root.append(d); document.documentElement.style.overflow = 'hidden'; window.addEventListener('beforeunload', warn);
        ed = ace.edit(box); var dark = document.documentElement.classList.contains('dark'), x = (p.match(/\.([^./]+)$/) || [])[1], n = p.split('/').pop();
        ed.setTheme('ace/theme/' + (dark ? 'one_dark' : 'github')); ed.session.setMode('ace/mode/' + (/^\.ht/.test(n) ? 'apache_conf' : /^\.env/.test(n) ? 'ini' : MODES[(x || '').toLowerCase()] || 'text'));
        ed.setOptions({ fontSize: 14, showPrintMargin: false, useSoftTabs: false, tabSize: 4, scrollPastEnd: .3 }); ed.session.setUseWorker(false); ed.setValue(f.content, -1); ed.session.getUndoManager().reset(); if (line) ed.gotoLine(line);
        ed.on('change', function () { if (!dirty) { dirty = true; st.textContent = '● kaydedilmedi'; } });
        ed.commands.addCommand({ name: 'kaydet', bindKey: { win: 'Ctrl-S', mac: 'Command-S' }, exec: function () { put(false); } }); ed.focus();
        function warn(ev) { if (dirty) { ev.preventDefault(); ev.returnValue = ''; } }
        function done() { window.removeEventListener('beforeunload', warn); document.documentElement.style.overflow = ''; ed.destroy(); d.remove(); if (S.mode === 'list') again(); }
        function shut() { if (!dirty) return done(); sure('Kaydedilmedi', 'Değişiklikler kaybolacak.', 'Kaydetmeden kapat', done); }
        function put(force) {
          if (server !== S.server) return; btn.disabled = true; st.textContent = 'Kaydediliyor…'; var text = ed.getValue(); dirty = false;
          post('save', { path: p, content: text, mtime: String(f.mtime), enc: f.enc, force: force }).then(function (r) { f.mtime = r.mtime; st.textContent = dirty ? '● kaydedilmedi' : 'Kaydedildi'; }, function (e) {
            dirty = true; st.textContent = '● kaydedilmedi'; if (e.code === 409) sure('Dosya değişmiş', 'Siz düzenlerken başka biri değiştirmiş.', 'Üzerine yaz', function () { put(true); }); else oops(e);
          }).finally(function () { btn.disabled = false; });
        }
      }).catch(oops).finally(function () { busy(false); });
    }

    /* --- yukleme --- */
    function sendFiles(files, to) {
      if (!files.length) return; var server = srv(), stop = false, all = files.reduce(function (a, f) { return a + f.file.size; }, 0), sent = 0, bad = [];
      var bar = h('b'), txt = h('span'), box = h('div', { class: 'afm-up' }, [h('header', {}, [h('strong', { text: files.length + ' dosya yükleniyor' }), h('button', { type: 'button', class: 'afm-x', 'aria-label': 'Durdur', onclick: function () { stop = true; } }, icon('x-lg'))]), txt, h('i', {}, bar)]);
      el.root.append(box);
      function part(f, off) {
        var b = f.file.slice(off, off + CHUNK), q = { path: to, name: f.name, offset: off, total: f.file.size };
        return fetch(server.base + 'api/files/upload?' + new URLSearchParams(q), { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/octet-stream', 'X-AGFO-FM': '1' }, body: b }).then(answer).then(function (r) {
          sent += b.size; bar.style.width = Math.round(sent * 100 / (all || 1)) + '%'; if (stop) throw new Error('Durduruldu'); if (r.next !== undefined) return part(f, r.next);
        });
      }
      files.reduce(function (p, f, i) { return p.then(function () { if (stop) return; txt.textContent = (i + 1) + '/' + files.length + ' · ' + f.name; return part(f, 0).catch(function (e) { bad.push(f.name + ': ' + e.message); }); }); }, Promise.resolve()).then(function () {
        box.remove(); if (bad.length) toast(bad.slice(0, 3).join('\n'), true); else toast(files.length + ' dosya yüklendi'); if (S.mode === 'list') again();
      });
    }
    function check(files, to) {
      var have = to === S.path ? files.filter(function (f) { return S.entries.some(function (e) { return e.n === f.name && e.t === 'f'; }); }) : [];
      if (!have.length) return sendFiles(files, to);
      sure('Dosya var', have.length === 1 ? have[0].name + ' değiştirilecek.' : have.length + ' dosya değiştirilecek.', 'Değiştir', function () { sendFiles(files, to); });
    }
    function walk(item, base) {
      return new Promise(function (ok) {
        if (item.isFile) return item.file(function (f) { ok([{ name: base + f.name, file: f }]); }, function () { ok([]); });
        var rd = item.createReader(), out = [];
        (function more() { rd.readEntries(function (l) { if (!l.length) return Promise.all(out).then(function (x) { ok([].concat.apply([], x)); }); l.forEach(function (i) { out.push(walk(i, base + item.name + '/')); }); more(); }, function () { ok([]); }); })();
      });
    }
    function dropped(ev, to) {
      var it = [].map.call(ev.dataTransfer.items || [], function (i) { return i.webkitGetAsEntry && i.webkitGetAsEntry(); }).filter(Boolean);
      if (it.length) Promise.all(it.map(function (i) { return walk(i, ''); })).then(function (x) { check([].concat.apply([], x), to); });
      else check([].map.call(ev.dataTransfer.files, function (f) { return { name: f.name, file: f }; }), to);
    }

    /* --- sag tus --- */
    function unmenu() { if (menu) { menu.remove(); menu = null; } }
    function popup(x, y) {
      unmenu(); var a = acts(picked()); if (!a.length) return;
      menu = h('div', { class: 'afm-menu', role: 'menu' }, a.map(function (i) { return h('button', { type: 'button', role: 'menuitem', class: i[3] === 1 ? 'red' : '', onclick: function () { unmenu(); i[2](); } }, [icon(i[1]), i[0]]); }));
      el.root.append(menu); menu.style.left = Math.max(4, Math.min(x, innerWidth - menu.offsetWidth - 8)) + 'px'; menu.style.top = Math.max(4, Math.min(y, innerHeight - menu.offsetHeight - 8)) + 'px';
    }
    function rowOf(ev) { var r = ev.target.closest && ev.target.closest('.afm-row'); return r && r._e ? r : null; }
    function choose(e, ev, toggle) {
      var id = idOf(e);
      if (ev.shiftKey && S.last !== null) { var ids = S.rows.map(idOf), a = ids.indexOf(S.last), b = ids.indexOf(id); if (!(ev.ctrlKey || ev.metaKey)) S.sel.clear(); ids.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(function (x) { S.sel.add(x); }); }
      else { if (toggle || ev.ctrlKey || ev.metaKey) { if (S.sel.has(id)) S.sel.delete(id); else S.sel.add(id); } else S.sel = new Set([id]); S.last = id; }
      paint();
    }

    /* --- kurulum --- */
    var tool = function (ic, label, fn, x) { return h('button', Object.assign({ type: 'button', class: 'afm-tool', title: label, 'aria-label': label, onclick: fn }, x || {}), icon(ic)); };
    el.root = root; root.classList.add('afm'); root.tabIndex = -1;
    root.replaceChildren(
      h('div', { class: 'afm-top' }, [
        h('div', { class: 'afm-srv', role: 'group', 'aria-label': 'Sunucu' }, opt.servers.map(function (s) { return h('button', { type: 'button', text: s.label, 'data-srv': s.key, 'aria-pressed': s.key === S.server ? 'true' : 'false', onclick: function () { if (s.key === S.server) return; S.server = s.key; S.hist = []; S.entries = []; S.sel.clear(); S.mode = 'list'; S.path = store('path_' + s.key) || '/home'; [].forEach.call(root.querySelectorAll('[data-srv]'), function (b) { b.setAttribute('aria-pressed', b.dataset.srv === S.server); }); draw(); open(S.path); } }); })),
        tool('arrow-left', 'Geri', function () { if (S.mode !== 'list') return open(S.path); var p = S.hist.pop(); if (p) open(p).then(function () { S.hist.pop(); }); }), tool('arrow-up', 'Üst klasör', up), tool('arrow-clockwise', 'Yenile', function () { again(); }),
        h('div', { class: 'afm-path' }, [el.crumb = h('nav', { class: 'afm-crumb', 'aria-label': 'Yol', ondblclick: function (ev) { if (ev.target === el.crumb) typePath(); } }), el.star = tool('star', 'Sık kullanılan', star)]),
        h('form', { class: 'afm-find', role: 'search', onsubmit: function (ev) { ev.preventDefault(); var q = el.find.value.trim(); if (q.length > 1) find(q, el.inside.checked); } }, [icon('search'), el.find = h('input', { type: 'search', placeholder: 'Süz ya da Enter ile ara', 'aria-label': 'Ara', oninput: function () { S.filter = this.value.trim(); if (S.mode === 'search' && !S.filter) return open(S.path); if (S.mode === 'list') draw(); } }), h('label', { title: 'Dosyaların içinde ara' }, [el.inside = h('input', { type: 'checkbox' }), 'içinde'])]),
        el.grid = tool(S.grid ? 'list-ul' : 'grid', 'Görünüm', function () { S.grid = !S.grid; store('grid', S.grid); el.grid.replaceChildren(icon(S.grid ? 'list-ul' : 'grid')); draw(); }), el.hid = tool(S.hidden ? 'eye' : 'eye-slash', 'Gizli dosyalar', function () { S.hidden = !S.hidden; store('hidden', S.hidden); el.hid.replaceChildren(icon(S.hidden ? 'eye' : 'eye-slash')); draw(); })]),
      el.bar = h('div', { class: 'afm-bar' }),
      h('div', { class: 'afm-mid' }, [el.side = h('aside', { class: 'afm-side', 'aria-label': 'Yerler' }), h('section', { class: 'afm-work' }, [el.acts = h('div', { class: 'afm-acts', role: 'toolbar', 'aria-label': 'İşlemler' }), el.main = h('div', { class: 'afm-main', role: 'grid', 'aria-label': 'Dosyalar', tabindex: '0' }, [el.head = h('div', { class: 'afm-head' }), el.rows = h('div', { class: 'afm-rows' })]), el.foot = h('div', { class: 'afm-foot' })])]),
      el.pick = h('input', { type: 'file', multiple: true, hidden: true, onchange: function () { check([].map.call(this.files, function (f) { return { name: f.name, file: f }; }), S.path); this.value = ''; } }), el.toasts = h('div', { class: 'afm-toasts', 'aria-live': 'polite' }));

    el.rows.addEventListener('click', function (ev) {
      var r = rowOf(ev); if (!r) return; ev.stopPropagation();
      if (ev.target.closest('.afm-more')) { if (!S.sel.has(idOf(r._e))) choose(r._e, {}); var b = ev.target.closest('.afm-more').getBoundingClientRect(); return popup(b.left - 150, b.bottom + 2); }
      if (ev.target.matches('a')) { ev.preventDefault(); if (!ev.ctrlKey && !ev.metaKey && !ev.shiftKey && S.mode !== 'trash') return act(r._e); }
      if (ev.target.matches('input')) return choose(r._e, ev, true);
      choose(r._e, ev);
    });
    el.main.addEventListener('click', function () { if (S.sel.size) { S.sel.clear(); paint(); } });
    el.rows.addEventListener('dblclick', function (ev) { var r = rowOf(ev); if (r && !ev.target.matches('a,input')) act(r._e); });
    el.main.addEventListener('contextmenu', function (ev) { var r = rowOf(ev); ev.preventDefault(); if (r) { if (!S.sel.has(idOf(r._e))) choose(r._e, {}); } else if (S.sel.size) { S.sel.clear(); paint(); } popup(ev.clientX, ev.clientY); });
    function away(ev) { if (menu && !menu.contains(ev.target)) unmenu(); }
    document.addEventListener('mousedown', away); window.addEventListener('blur', unmenu);

    /* surukle birak: disaridan yukleme, iceride tasima */
    var drag = null;
    root.addEventListener('dragstart', function (ev) { var r = rowOf(ev); if (!r) return; if (!S.sel.has(idOf(r._e))) choose(r._e, {}); drag = names(picked()); ev.dataTransfer.setData('text/plain', drag.join('\n')); ev.dataTransfer.effectAllowed = 'move'; });
    function target(ev) { var d = ev.target.closest && ev.target.closest('[data-drop]'), r = rowOf(ev); return d ? [d, d.dataset.drop] : r && r._e.t === 'd' && !(drag && drag.indexOf(r._e.n) >= 0) ? [r, join(S.path, r._e.n)] : null; }
    function mark(n) { [].forEach.call(root.querySelectorAll('.drop'), function (x) { if (x !== n) x.classList.remove('drop'); }); if (n) n.classList.add('drop'); }
    root.addEventListener('dragover', function (ev) { if (S.mode !== 'list') return; var file = [].indexOf.call(ev.dataTransfer.types, 'Files') >= 0 && !drag, t = target(ev); if (!file && !drag) return; if (file || t) ev.preventDefault(); mark(t ? t[0] : file ? el.main : null); });
    root.addEventListener('dragleave', function (ev) { if (!root.contains(ev.relatedTarget)) mark(null); });
    root.addEventListener('dragend', function () { drag = null; mark(null); });
    root.addEventListener('drop', function (ev) {
      if (S.mode !== 'list') return; var t = target(ev); mark(null);
      if (drag) { var n = drag; drag = null; if (t && t[1] !== S.path) { ev.preventDefault(); sure('Taşı', (n.length === 1 ? n[0] : n.length + ' öğe') + ' → ' + t[1], 'Taşı', function () { run(post('move', { path: S.path, names: n, to: t[1] }), 'Taşındı').then(again, quiet); }); } return; }
      ev.preventDefault(); dropped(ev, t ? t[1] : S.path);
    });

    root.addEventListener('keydown', function (ev) {
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) && ev.target.type !== 'checkbox' || root.querySelector('.afm-modal')) return;
      var c = ev.ctrlKey || ev.metaKey, k = ev.key, l = picked(), ids = S.rows.map(idOf), at = ids.indexOf(S.last), used = true;
      if (k === 'ArrowDown' || k === 'ArrowUp') { var i = Math.max(0, Math.min(ids.length - 1, at + (k === 'ArrowDown' ? 1 : -1))); if (S.rows[i]) { if (ev.shiftKey) S.sel.add(ids[i]); else S.sel = new Set([ids[i]]); S.last = ids[i]; paint(); el.rows.children[i].scrollIntoView({ block: 'nearest' }); } }
      else if (k === 'Enter' && l.length === 1 && ev.target.tagName !== 'BUTTON') act(l[0]); else if (k === 'Backspace') up(); else if (k === 'Delete' && S.mode !== 'trash') remove();
      else if (k === 'F2' && l.length === 1 && S.mode !== 'trash') rename(l[0]); else if (c && k === 'a') { S.sel = new Set(ids); paint(); }
      else if (c && k === 'c' && l.length && S.mode !== 'trash') clip(false); else if (c && k === 'x' && l.length && S.mode !== 'trash') clip(true); else if (c && k === 'v' && S.clip && S.mode === 'list') paste(S.path);
      else if (c && k === 'f') { el.find.focus(); el.find.select(); } else if (k === 'Escape') { unmenu(); S.sel.clear(); paint(); } else used = false;
      if (used) ev.preventDefault();
    });
    S.rows = []; draw(); open(S.path);
    return { open: open, state: S };
  }
  window.AgfoFM = { mount: function (root, opt) { return FM(root, opt); } };
})();
