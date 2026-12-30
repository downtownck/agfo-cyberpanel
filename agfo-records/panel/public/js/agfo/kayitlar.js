/* AGFO Kayitlar: sign-in, menu, reports, forms and permissions around the record screen. */
/* opts.panel: the screen runs inside AGFO Panel (its own sign-in, menu and address bar). Returns a function that ends it. */
window.AGFOKayitlar = function (root, opts) {
    'use strict';
    var P = opts.panel, API = opts.api, B = null, con = null, last = {}, timer = 0, fresh = 0, over = new AbortController(), current = 'kayitlar', title = document.title;
    function on(target, type, fn) { target.addEventListener(type, fn, { signal: over.signal }); }
    var GROUPS = [['leads', 'Teklif talepleri'], ['tickets', 'Genel talepler'], ['complaints', 'Şikâyetler'], ['feedback', 'Geri bildirimler'], ['capa', 'CAPA / Aksiyon'], ['applications', 'İş başvuruları (CV)']];
    var ICONS = { records: '<path d="M3 5h18v14H3zM3 13h5l2 3h4l2-3h5"/>', forms: '<path d="M6 3h12v18H6zM9 8h6M9 12h6M9 16h3"/>', reports: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>', board: '<path d="M4 4h7v16H4zM13 4h7v9h-7z"/>', people: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-4 3-6 6.500-6s5.900 2 6.500 6M16 5a3.500 3.500 0 0 1 0 6.500M18.500 14.500c1.800.8 2.800 2.600 3 5"/>' };

    function esc(v) { return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
    function api(action, data) {
        if (action === 'counts') { return api('pulse', { site: data.site, last: last }).then(arrived); }
        return fetch(API + action, { method: 'POST', credentials: 'same-origin', headers: Object.assign({ 'Content-Type': 'application/json', 'Accept': 'application/json', 'X-AGFO': '1' }, opts.headers || {}), body: JSON.stringify(data || {}) }).then(function (r) {
            return r.json().catch(function () { return null; }).then(function (j) {
                if (j && j.success) { return j.data; }
                if (r.status === 401 && action !== 'login' && !P) { clearInterval(timer); if (!con || !con.dirty()) { login(); } }
                var e = new Error(j && j.data && j.data.message || 'Bağlantı kurulamadı. Yeniden deneyin.'); e.status = r.status; throw e;
            });
        }, function () { throw new Error('Bağlantı kurulamadı. Yeniden deneyin.'); });
    }
    function toast(text, bad, click) {
        var el = document.querySelector('.acx-toast');
        if (!el) { el = document.createElement('div'); el.className = 'acx-toast'; el.setAttribute('role', 'status'); document.body.appendChild(el); }
        el.textContent = text; el.classList.toggle('err', !!bad); el.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(function () { el.classList.remove('on'); }, 4500);
    }

    /* ---------- sign-in ---------- */
    function boardToken() {
        try {
            if (localStorage.getItem('agfoCikis') || sessionStorage.getItem('agfoKayitCikis')) { return ''; }
            var a = JSON.parse(localStorage.getItem('agfoPano') || 'null'); if (a && a.token) { return a.token; }
        } catch (e) { /* storage is closed: the form is shown */ }
        return '';
    }
    function login(message) {
        con = null; clearInterval(timer);
        root.innerHTML = '<form class="login"><h1>AGFO Kayıtlar</h1><label>Pano kullanıcı adı<input name="user" autocomplete="username" required></label><label>Şifre<input name="password" type="password" autocomplete="current-password" required></label><label hidden>Doğrulama kodu<input name="code" inputmode="numeric" autocomplete="one-time-code"></label><button class="btn p">Giriş</button><p role="alert">' + esc(message || '') + '</p></form>';
        var f = root.querySelector('form'), p = f.querySelector('p');
        f.user.focus();
        f.addEventListener('submit', function (e) {
            e.preventDefault(); f.querySelector('button').disabled = true; p.textContent = '';
            api('login', { user: f.user.value, password: f.password.value, code: f.code.value }).then(function () { try { sessionStorage.removeItem('agfoKayitCikis'); } catch (x) { /* optional */ } start(); }, function (x) {
                f.querySelector('button').disabled = false; p.textContent = x.message; if (x.status === 412) { f.code.parentNode.hidden = false; f.code.focus(); }
            });
        });
    }
    /* Domain Center opens the page with a key after "#": it never reaches a server log and leaves the address bar at once */
    function menuKey() {
        var m = /^#k=([A-Za-z0-9_-]{40,})$/.exec(location.hash);
        if (m) { history.replaceState(null, '', location.pathname + location.search); }
        return m ? m[1] : '';
    }
    function start(tried) {
        root.innerHTML = '<div class="empty">Yükleniyor</div>';
        api('boot').then(function (d) { B = d; route(); }).catch(function (e) {
            if (P || e.status !== 401) { root.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
            var t = tried ? '' : boardToken();
            if (t) { root.innerHTML = '<div class="empty">Yükleniyor</div>'; api('login', { token: t }).then(function () { start(true); }, function () { login(); }); } else { login(); }
        });
    }

    /* ---------- menu ---------- */
    function pageName() { if (P) { return current; } var m = /^#(formlar|raporlar|yetkiler)$/.exec(location.hash); return m ? m[1] : 'kayitlar'; }
    function shell(page, body) {
        if (P) {
            root.innerHTML = '<div class="ak-tabs" role="tablist">' + [['kayitlar', 'Kayıtlar'], ['formlar', 'Formlar'], ['raporlar', 'Raporlar'], ['yetkiler', 'Yetkiler']].map(function (t) { return '<button type="button" role="tab" data-tab-page="' + t[0] + '" aria-selected="' + (t[0] === page) + '">' + t[1] + '</button>'; }).join('') + '</div>' + body;
            return;
        }
        var item = function (key, text, icon) { return '<a class="agfo-nav-main' + (page === key ? ' is-on' : '') + '" href="#' + key + '"' + (page === key ? ' aria-current="page"' : '') + '><svg viewBox="0 0 24 24" aria-hidden="true">' + ICONS[icon] + '</svg><span>' + text + '</span></a>'; };
        root.innerHTML = '<div class="page"><nav class="agfo-nav" aria-label="AGFO Kayıtlar"><div class="agfo-nav-brand">AGFO Kayıtlar</div>' + (page === 'kayitlar' && B.views ? '<button type="button" class="agfo-nav-search" id="agfo-console-search">Ara<kbd>Ctrl K</kbd></button>' : '') + item('kayitlar', 'Kayıtlar', 'records') + (page === 'kayitlar' && B.views ? '<div class="agfo-nav-sub" id="agfo-console-views">' + Object.keys(B.views).map(function (k) { return '<a href="#kayitlar" data-view="' + esc(k) + '"><span>' + esc(B.views[k]) + '</span><b></b></a>'; }).join('') + '</div>' : '') + item('formlar', 'Formlar', 'forms') + item('raporlar', 'Raporlar', 'reports') + (B.me.admin ? item('yetkiler', 'Yetkiler', 'people') : '') + item('pano', 'Pano', 'board').replace('#pano', '/pano/') + '<div class="agfo-nav-user"><span>' + esc(B.me.name) + '</span><button type="button" id="out">Çıkış</button></div><div class="agfo-nav-foot">AGFO Kayıtlar v' + esc(B.version) + '</div></nav>' + body + '</div>';
        document.getElementById('out').addEventListener('click', function () { if (con && con.dirty() && !confirm('Gönderilmemiş yanıtınız var. Çıkılsın mı?')) { return; } try { sessionStorage.setItem('agfoKayitCikis', '1'); } catch (e) { /* optional */ } api('logout').then(function () { login(); }, function () { login(); }); });
    }
    function route() {
        var page = pageName();
        if (page !== 'kayitlar' || !B.views) { con = null; clearInterval(timer); if (bound) { bound.abort(); bound = null; } }
        if (!B.views) { shell(page, '<div class="plain"><div class="empty">' + (B.sites.length ? esc(B.errors.length ? 'Sitelere ulaşılamadı. Yeniden deneyin.' : 'Size henüz kayıt yetkisi verilmedi.') : (B.me.admin ? 'Bağlı site yok.' : 'Size henüz kayıt yetkisi verilmedi. Yöneticinize haber verin.')) + '</div></div>'); if (page === 'yetkiler' && B.me.admin) { rightsPage(); } return; }
        if (page === 'kayitlar') { records(); } else if (page === 'formlar') { formsPage(''); } else if (page === 'raporlar') { reportsPage('', 90); } else if (B.me.admin) { rightsPage(); } else { location.hash = '#kayitlar'; }
    }
    if (P) { on(root, 'click', function (e) { var b = e.target.closest('[data-tab-page]'); if (!b || !B || b.getAttribute('data-tab-page') === current || (con && con.dirty() && !confirm('Gönderilmemiş yanıtınız var. Sayfadan çıkılsın mı?'))) { return; } current = b.getAttribute('data-tab-page'); route(); }); }
    on(window, 'hashchange', function () { if (B && !P) { if (pageName() === 'kayitlar' && con) { return; } route(); } });

    /* ---------- records ---------- */
    var bound = null;
    function records() {
        var u = new URLSearchParams(location.search), q = { site: u.get('site') || '', view: u.get('view') || 'open', type: u.get('record_type') || '', status: u.get('status') || '', s: u.get('s') || '', sort: u.get('sort') || 'newest' };
        if (!B.views[q.view]) { q.view = 'open'; }
        /* the record screen listens on the document, so it is built once per page load */
        if (bound) { bound.abort(); }
        bound = new AbortController();
        shell('kayitlar', '<div id="app" class="acx" aria-busy="true"></div>');
        var zero = {}; Object.keys(B.views).forEach(function (k) { zero[k] = ''; });
        B.base = P ? '' : '/kayitlar/'; B.board = u.get('mode') === 'board'; delete B.open; B.data = { q: q, rows: [], total: 0, counts: zero };
        con = window.AGFOConsole(B, document.getElementById('app'), api, bound.signal);
        clearInterval(timer);
        api('pulse', { site: q.site, last: {} }).then(arrived).catch(function () {});
        var tick = 0;
        timer = setInterval(function () { tick++; if (con && (!document.hidden || tick % 5 === 0)) { api('pulse', { site: con.scope(), last: last }).then(arrived).then(function (d) { con.counts(d.counts); con.down(d.errors); }).catch(function () {}); } }, 60000);
    }
    /* polling: new records are announced and the list is refreshed when nobody is writing */
    function arrived(d) {
        Object.keys(d.last).forEach(function (k) { last[k] = d.last[k]; });
        B.open = d.open;
        if (d.new.length) {
            fresh += d.new.length;
            var n = d.new[0]; toast(d.new.length === 1 ? 'Yeni kayıt: ' + (n.name || n.title) + ' · ' + n.site : d.new.length + ' yeni kayıt geldi');
            if (con) { con.refresh(); }
        }
        document.title = (document.hidden && fresh ? '(' + fresh + ') ' : '') + title;
        return d;
    }
    on(document, 'visibilitychange', function () { if (!document.hidden) { fresh = 0; document.title = title; } });

    /* ---------- other pages ---------- */
    function pickSite(current) { return '<select id="f-site" aria-label="Site"><option value="">AGFO siteleri</option><option value="all"' + (current === 'all' ? ' selected' : '') + '>Tüm siteler</option>' + B.sites.map(function (s) { return '<option' + (s.site === current ? ' selected' : '') + '>' + esc(s.site) + '</option>'; }).join('') + '</select>'; }
    function errors(list) { return list.length ? '<div class="acx-down" role="status">' + list.map(function (e) { return '<span><b>' + esc(e.site) + '</b> ' + esc(e.message) + '</span>'; }).join('') + '</div>' : ''; }
    function plain(page, head, work) {
        shell(page, '<div class="plain"><header>' + head + '</header><div id="body"><div class="empty">Yükleniyor</div></div></div>');
        var box = document.getElementById('body');
        work().then(function (html) { if (document.body.contains(box)) { box.innerHTML = html; } }).catch(function (e) { box.innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; });
    }
    function formsPage(site) {
        plain('formlar', '<h1>Formlar</h1>' + pickSite(site), function () { return api('forms', { site: site }).then(function (d) {
            return errors(d.errors) + (d.forms.length ? '<div class="rows">' + d.forms.map(function (f) { return '<div><span><b>' + esc(f.title) + '</b>' + (f.active ? '' : ' <span class="c w">Kapalı</span>') + '<br><code>' + esc(f.shortcode) + '</code></span><span>' + esc(f.site) + '</span><span class="m">' + f.count + ' kayıt' + (f.last ? '<br>Son: ' + esc(f.last.slice(0, 10).split('-').reverse().join('.')) : '') + '</span><a href="' + esc(f.admin) + '" target="_blank" rel="noopener noreferrer">Sitede aç</a></div>'; }).join('') + '</div>' : '<div class="empty">Form yok</div>');
        }); });
        document.getElementById('f-site').addEventListener('change', function () { formsPage(this.value); });
    }
    function reportsPage(site, days) {
        plain('raporlar', '<h1>Raporlar</h1>' + pickSite(site) + '<select id="f-days" aria-label="Dönem">' + [[30, 'Son 30 gün'], [90, 'Son 90 gün'], [365, 'Son 1 yıl'], [0, 'Tümü']].map(function (p) { return '<option value="' + p[0] + '"' + (p[0] === days ? ' selected' : '') + '>' + p[1] + '</option>'; }).join('') + '</select>', function () { return api('report', { site: site, days: days }).then(function (d) {
            var h = d.hours, n = function (v) { return Number(v).toLocaleString('tr-TR', { maximumFractionDigits: 1 }); }, figs = d.figures.map(function (f) { return [n(f[0]), f[1]]; }).concat([[h === null ? '—' : h < 48 ? n(h) + ' sa' : n(h / 24) + ' gün', 'Ortalama ilk yanıt']]);
            return errors(d.errors) + '<div class="agfo-figures">' + figs.map(function (f) { return '<div><b>' + esc(f[0]) + '</b><span>' + esc(f[1]) + '</span></div>'; }).join('') + '</div><div class="agfo-charts">' + Object.keys(d.charts).map(function (t) { var rows = d.charts[t], max = Math.max.apply(null, [1].concat(rows.map(function (r) { return r[1]; }))); return '<section><h2>' + esc(t) + '</h2>' + (rows.length ? rows.map(function (r) { return '<div class="agfo-bar"><span>' + esc(r[0]) + '</span><i><u style="width:' + (r[1] / max * 100).toFixed(1) + '%"></u></i><b>' + n(r[1]) + '</b></div>'; }).join('') : '<p class="m">Kayıt yok</p>') + '</section>'; }).join('') + '</div>';
        }); });
        document.getElementById('f-site').addEventListener('change', function () { reportsPage(this.value, days); });
        document.getElementById('f-days').addEventListener('change', function () { reportsPage(site, +this.value); });
    }
    function person(p, sites) {
        var level = function (g) { return p.edit.indexOf(g) > -1 ? 'edit' : p.view.indexOf(g) > -1 ? 'view' : ''; }, open = p.admin || (p.sites.length && p.view.length);
        return '<details class="person" data-id="' + esc(p.id) + '"><summary><b>' + esc(p.name) + '</b><span class="m">' + esc(p.email) + '</span><span class="c' + (open ? '' : ' w') + '">' + (p.admin ? 'Yönetici' : open ? p.sites.length + ' site' : 'Yetki verilmedi') + '</span></summary><form><fieldset><div class="picks"><label><input type="checkbox" name="admin"' + (p.admin ? ' checked' : '') + '>Yönetici (her şeyi görür, yetki verir)</label></div></fieldset><fieldset><legend>Siteler</legend><div class="picks">' + sites.map(function (s) { return '<label><input type="checkbox" name="site" value="' + esc(s) + '"' + (p.sites.indexOf(s) > -1 ? ' checked' : '') + '>' + esc(s) + '</label>'; }).join('') + '</div></fieldset><fieldset><legend>Kayıt türleri</legend><div class="levels">' + GROUPS.map(function (g) { return '<label>' + esc(g[1]) + '<select name="' + g[0] + '">' + [['', 'Kapalı'], ['view', 'Görür'], ['edit', 'Görür ve işler']].map(function (o) { return '<option value="' + o[0] + '"' + (o[0] === level(g[0]) ? ' selected' : '') + '>' + o[1] + '</option>'; }).join('') + '</select></label>'; }).join('') + '</div></fieldset><div class="end"><button class="btn p">Kaydet</button></div></form></details>';
    }
    function rightsPage() {
        var draw = function (d) { return d.people.map(function (p) { return person(p, d.sites); }).join(''); };
        plain('yetkiler', '<h1>Yetkiler</h1>', function () { return api('people').then(draw); });
        document.getElementById('body').addEventListener('submit', function (e) {
            e.preventDefault();
            var f = e.target, all = function (s) { return Array.prototype.slice.call(f.querySelectorAll(s)); }, by = function (lv) { return GROUPS.map(function (g) { return g[0]; }).filter(function (g) { return f.elements[g].value === lv; }); }, box = this, btn = f.querySelector('.btn');
            btn.disabled = true;
            api('grant', { id: f.parentNode.getAttribute('data-id'), admin: f.elements.admin.checked, sites: all('[name=site]:checked').map(function (x) { return x.value; }), view: by('view'), edit: by('edit') }).then(function (d) { box.innerHTML = draw(d); toast(d.message); }, function (x) { btn.disabled = false; toast(x.message, true); });
        });
    }

    var key = P ? '' : menuKey();
    if (key) { root.innerHTML = '<div class="empty">Yükleniyor</div>'; api('login', { key: key }).then(function () { start(true); }, function (e) { login(e.message); }); } else { start(); }
    return function () { clearInterval(timer); over.abort(); if (bound) { bound.abort(); } con = null; document.title = title; };
};
