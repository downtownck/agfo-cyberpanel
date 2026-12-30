/* AGFO Kayitlar: records of several sites. Built from the console of AGFO Native Forms 6.5.1; keep both alike. */
window.AGFOConsole = function (B, app, api, signal) {
    'use strict';
    /* page listeners end with the screen: in AGFO Panel the page changes without a reload */
    function on(target, type, fn, capture) { target.addEventListener(type, fn, { signal: signal, capture: !!capture }); }
    var DONE = ['won', 'lost', 'closed'];
    var S = { q: B.data.q, board: B.board, rows: B.data.rows || [], total: B.data.total || 0, columns: B.data.columns || null, counts: B.data.counts, sel: 0, rec: null, tab: 'out', errors: [], drafts: {}, source: {}, checked: {}, full: false, fromBoard: false };
    var listSeq = 0, recSeq = 0;

    function $(s, r) { return (r || document).querySelector(s); }
    function all(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
    function esc(v) { return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
    function opts(pairs, current, empty) {
        var found = false, html = empty === undefined ? '' : '<option value="">' + esc(empty) + '</option>';
        pairs.forEach(function (p) { var on = String(p[0]) === String(current); found = found || on; html += '<option value="' + esc(p[0]) + '"' + (on ? ' selected' : '') + '>' + esc(p[1]) + '</option>'; });
        /* a stored value that is no longer an active option stays visible */
        if (!found && current) { html += '<option value="' + esc(current) + '" selected>' + esc(current) + '</option>'; }
        return html;
    }
    function toast(text, bad) {
        var el = $('.acx-toast');
        if (!el) { el = document.createElement('div'); el.className = 'acx-toast'; el.setAttribute('role', 'status'); document.body.appendChild(el); }
        el.textContent = text; el.classList.toggle('err', !!bad); el.classList.add('on');
        clearTimeout(toast.timer); toast.timer = setTimeout(function () { el.classList.remove('on'); }, bad ? 5000 : 2600);
    }
    function post(action, data) { return api(action === 'agfo_ffrt_prepare_reply' ? 'draft' : action.replace('agfo_desk_console_', ''), data); }
    /* lists of the record's own site; the merged lists are for filters and mixed selections */
    function own(r) { return B.choices[r.site] || B; }
    function siteName(r) { return '<span class="c site">' + esc(r.site) + '</span>'; }
    function down(list) { S.errors = list || []; var el = $('.acx-down'); if (el) { el.innerHTML = S.errors.length ? S.errors.map(function (e) { return '<span><b>' + esc(e.site) + '</b> ' + esc(e.message) + '</span>'; }).join('') : ''; el.hidden = !S.errors.length; } }
    function recount() { return post('counts', { site: S.q.site, view: 'x' }).then(function (d) { setCounts(d.counts); }).catch(function () {}); }
    function fail(e) { toast(e && e.message ? e.message : 'Bağlantı kurulamadı.', true); }

    /* ---------- list and board ---------- */
    function params(extra) { var q = S.q, d = { site: q.site, view: q.view, record_type: q.type, status: q.status, s: q.s, sort: q.sort }; Object.keys(extra || {}).forEach(function (k) { d[k] = extra[k]; }); return d; }
    function remember() {
        if (!B.base) { return; }
        var u = new URL(B.base, location.href), q = S.q;
        [['site', q.site], ['view', q.view], ['record_type', q.type], ['status', q.status], ['s', q.s], ['sort', q.sort === 'newest' ? '' : q.sort], ['mode', S.board ? 'board' : '']].forEach(function (p) { if (p[1]) { u.searchParams.set(p[0], p[1]); } });
        history.replaceState(null, '', u.toString());
    }
    function setCounts(c) { if (!c) { return; } S.counts = c; all('#agfo-console-views a').forEach(function (a) { var k = a.getAttribute('data-view'); $('b', a).textContent = c[k]; a.classList.toggle('is-on', k === S.q.view); }); }
    function load(more) {
        var seq = ++listSeq;
        app.setAttribute('aria-busy', 'true');
        return post('agfo_desk_console_list', params(S.board ? { board: 1 } : { offset: more ? S.rows.length : 0 })).then(function (d) {
            if (seq !== listSeq) { return; }
            if (d.columns) { S.columns = d.columns; } else { S.rows = more ? S.rows.concat(d.rows) : d.rows; S.total = d.total; }
            setCounts(d.counts); down(d.errors); drawBody();
        }).catch(fail).then(function () { if (seq === listSeq) { app.setAttribute('aria-busy', 'false'); } });
    }
    function reset() { S.checked = {}; S.full = false; remember(); drawTop(); S.sel = 0; S.rec = null; return load().then(first); }
    function first() { if (!S.board && S.rows.length && window.matchMedia('(min-width:1241px)').matches && !S.sel) { open(S.rows[0].id, true); } else if (!S.board && !S.sel) { drawPane(); } }

    function pill(r) { return r.edit ? '<select class="pill ' + esc(r.tone) + '" data-status="' + r.id + '" aria-label="' + esc(r.no) + ' durumu">' + opts(own(r).statuses, r.status) + '</select>' : '<span class="c">' + esc(label(own(r).statuses, r.status)) + '</span>'; }
    function label(pairs, key) { var hit = pairs.filter(function (p) { return p[0] === key; })[0]; return hit ? hit[1] : key; }
    function chips(r) { return (r.sla ? '<span class="c ' + esc(r.slaClass) + '">' + esc(r.sla) + '</span>' : '') + (['high', 'urgent', 'critical'].indexOf(r.priority) > -1 ? '<span class="c' + (r.priority === 'high' ? '' : ' e') + '">' + esc(r.prioText) + '</span>' : ''); }
    function item(r) {
        return '<div class="acx-it' + (r.id === S.sel ? ' is-on' : '') + '" data-row="' + r.id + '"><input type="checkbox" data-check="' + r.id + '" aria-label="' + esc(r.no) + ' seç"' + (S.checked[r.id] ? ' checked' : '') + '><div class="acx-l1"><button type="button" class="t' + (r.wait ? ' un' : '') + '" data-open="' + r.id + '">' + esc(r.name) + '</button><span class="m co">' + esc(r.company && r.company !== r.name ? r.company : r.typeText) + '</span><time class="m">' + esc(r.date) + '</time></div><p class="msg" data-open="' + r.id + '"><b>' + esc(r.title) + '</b> ' + esc(r.message) + '</p><div class="acx-ac">' + siteName(r) + pill(r) + chips(r) + '<span class="m">' + esc(r.owner || 'Atanmamış') + '</span>' + (r.edit ? '<span class="do"><button type="button" class="gh" data-note="' + r.id + '">Not</button><button type="button" class="gh" data-reply="' + r.id + '">Hızlı cevap</button></span>' : '') + '</div></div>';
    }
    function card(r) {
        return '<article class="acx-card" data-card="' + r.id + '" draggable="' + (r.edit ? 'true' : 'false') + '"><button type="button" class="t' + (r.wait ? ' un' : '') + '" data-open="' + r.id + '">' + esc(r.title) + '</button><div class="m">' + esc(r.name) + (r.company && r.company !== r.name ? ' · ' + esc(r.company) : '') + '</div><p>' + esc(r.message) + '</p><div class="acx-ac">' + siteName(r) + pill(r) + chips(r) + '</div><div class="acx-ac" style="margin-top:7px"><span class="m">' + esc(r.owner || 'Atanmamış') + '</span>' + (r.edit ? '<span class="do"><button type="button" class="gh" data-reply="' + r.id + '">Hızlı cevap</button></span>' : '') + '</div></article>';
    }
    function drawBulk() {
        var box = $('#acx-bulk'), n = Object.keys(S.checked).length;
        if (!box) { return; }
        if (!n) { box.innerHTML = ''; return; }
        if ($('.acx-bulk', box)) { $('.acx-bulk strong', box).textContent = n + ' kayıt seçildi'; return; }
        var acts = [['status', 'Durum değiştir'], ['assign', 'Sorumlu ata'], ['priority', 'Öncelik değiştir'], ['followup', 'Takip tarihi ver'], ['note', 'İç not ekle'], ['close', 'Kapat'], ['reopen', 'Yeniden aç'], ['legal_hold_on', 'Silmeye karşı koru'], ['legal_hold_off', 'Korumayı kaldır']];
        box.innerHTML = '<form class="acx-bulk" id="acx-bulk-form"><strong>' + n + ' kayıt seçildi</strong><select name="bulk_action" aria-label="Toplu işlem">' + opts(acts, '', 'İşlem seç') + '</select><select name="bulk_status" data-for="status" aria-label="Durum" hidden>' + opts(B.statuses, '', 'Durum') + '</select><select name="bulk_assigned_user_id" data-for="assign" aria-label="Sorumlu" hidden>' + opts(B.users, '', 'Sorumlu') + '</select><select name="bulk_priority" data-for="priority" aria-label="Öncelik" hidden>' + opts(B.priorities, '', 'Öncelik') + '</select><input type="date" name="bulk_followup_at" data-for="followup" aria-label="Takip tarihi" hidden><select name="bulk_close_reason" data-for="close" aria-label="Kapanış sebebi" hidden>' + opts(B.reasons, '', 'Kapanış sebebi') + '</select><input type="text" name="bulk_note" data-for="note close" placeholder="Not" aria-label="Not" hidden><button class="b p">Uygula</button><button type="button" class="b" data-act="uncheck">Vazgeç</button></form>';
    }
    function siteOpts(current) {
        var one = function (v, text) { return '<option value="' + esc(v) + '"' + (v === current ? ' selected' : '') + '>' + esc(text) + '</option>'; };
        var part = function (agfo) { return B.sites.filter(function (s) { return s.agfo === agfo; }).map(function (s) { return one(s.site, s.site + (B.open && B.open[s.site] ? ' (' + B.open[s.site] + ')' : '')); }).join(''); }, a = part(true), o = part(false);
        return a && o ? one('', 'AGFO siteleri') + one('all', 'Tüm siteler') + '<optgroup label="AGFO">' + a + '</optgroup><optgroup label="Diğer">' + o + '</optgroup>' : one('', 'Tüm siteler') + a + o;
    }
    function drawTop() {
        var labels = B.views, q = S.q, title = S.board && ['open', 'done', 'all'].indexOf(q.view) > -1 ? 'Pano' : labels[q.view];
        $('.acx-top').innerHTML = '<h1>' + esc(title) + '</h1><select class="acx-vs" id="acx-view" aria-label="Görünüm">' + opts(Object.keys(labels).map(function (k) { return [k, labels[k]]; }), q.view) + '</select><input type="search" id="acx-q" placeholder="Listede ara" aria-label="Listede ara" value="' + esc(q.s) + '"><select id="acx-site" aria-label="Site">' + siteOpts(q.site) + '</select><select id="acx-type" aria-label="Tür">' + opts(B.types, q.type, 'Tüm türler') + '</select><select id="acx-status" aria-label="Durum">' + opts(B.statuses, q.status, 'Tüm durumlar') + '</select><select id="acx-sort" aria-label="Sırala">' + opts(B.sorts, q.sort) + '</select><div class="acx-seg" role="group" aria-label="Görünüm biçimi"><button type="button" data-mode="list" class="' + (S.board ? '' : 'is-on') + '" aria-pressed="' + !S.board + '">Liste</button><button type="button" data-mode="board" class="' + (S.board ? 'is-on' : '') + '" aria-pressed="' + S.board + '">Pano</button></div>';
    }
    function drawBody() {
        var body = $('#acx-body'), scroll;
        if (S.board) {
            scroll = $('.acx-brd') ? $('.acx-brd').scrollTop : 0;
            body.className = 'acx-brd';
            body.innerHTML = Object.keys(B.columns).map(function (k) { var c = (S.columns && S.columns[k]) || { rows: [], total: 0 }; return '<section class="acx-col" data-col="' + k + '" aria-label="' + esc(B.columns[k].label) + '"><h2>' + esc(B.columns[k].label) + '<span>' + c.total + '</span></h2>' + c.rows.map(card).join('') + (c.total > c.rows.length ? '<p class="m" style="padding:0 6px">İlk ' + c.rows.length + ' kayıt gösteriliyor</p>' : '') + '</section>'; }).join('');
            body.scrollTop = scroll; return;
        }
        if (!body.classList.contains('acx-split')) { body.className = 'acx-split'; body.innerHTML = '<div class="acx-list"><div id="acx-bulk"></div><div id="acx-rows"></div></div><div class="acx-pane" id="acx-pane"></div>'; drawPane(); }
        body.classList.toggle('full', S.full);
        $('#acx-rows').innerHTML = S.rows.map(item).join('') + (S.rows.length ? (S.total > S.rows.length ? '<div class="acx-more"><button type="button" class="b" data-act="more">Daha fazla (' + (S.total - S.rows.length) + ')</button></div>' : '') : '<div class="acx-empty">Bu görünümde kayıt yok</div>');
        drawBulk();
    }

    /* ---------- open record ---------- */
    function open(id, quiet) {
        var seq = ++recSeq;
        keepDraft();
        if (S.board) { S.board = false; S.fromBoard = true; drawTop(); load(); }
        S.sel = id; S.tab = 'out'; S.writing = false; if (!quiet) { S.full = true; }
        drawBody(); all('.acx-it').forEach(function (el) { el.classList.toggle('is-on', +el.getAttribute('data-row') === id); });
        return post('agfo_desk_console_record', { record_id: id }).then(function (r) { if (seq !== recSeq) { return; } S.rec = r; drawPane(); var s = $('.acx-scr'); if (s) { s.scrollTop = 0; } }).catch(function (e) { if (seq === recSeq) { S.rec = null; drawPane(); } fail(e); });
    }
    function keepDraft() { var t = $('#acx-text'); if (t && S.rec) { S.drafts[S.rec.id + S.tab] = t.value; } }
    function greet(text, r) { return r.recipient ? String(text).replace(/^Merhaba,/, 'Merhaba ' + r.recipient + ',').replace(/^Dear Sir\/Madam,/, 'Dear ' + r.recipient + ',') : text; }
    function replyTools(r, id) {
        return '<div class="ft"><select id="' + id + '-tpl" aria-label="Hazır cevap">' + opts(own(r).templates.map(function (t, i) { return [i, t[0]]; }), '', 'Hazır cevap') + '</select><input type="text" class="ask" id="' + id + '-ask" placeholder="AI talimatı (isteğe bağlı)" aria-label="AI talimatı"><button type="button" class="b" data-ai="' + id + '">AI taslağı</button></div><div class="ft">' + (r.email ? '<input type="text" class="subj" id="' + id + '-subject" aria-label="E-posta konusu" value="' + esc(r.subject) + '"><label><input type="checkbox" id="' + id + '-mail" checked>E-posta gönder</label><label><input type="checkbox" id="' + id + '-orig" checked>Gelen mesajı ekle</label>' : '<span class="m">E-posta adresi yok, yanıt yalnız kayda işlenir</span>');
    }
    function drawPane() {
        var p = $('#acx-pane'), r = S.rec, note = S.tab === 'note';
        if (!p) { return; }
        if (!r) { p.innerHTML = '<div class="acx-empty">' + (S.sel ? 'Yükleniyor' : 'Soldan bir kayıt seçin') + '</div>'; return; }
        var dis = r.edit ? '' : ' disabled';
        function f(l, h) { return '<label>' + l + h + '</label>'; }
        var html = '<div class="acx-scr"><div class="row"><button type="button" class="b acx-back" data-act="back">Geri</button><code>' + esc(r.no) + '</code><span class="sp"></span><button type="button" class="gh" data-act="mark">' + (r.mark ? 'Yer imini kaldır' : 'Yer imi') + '</button>' + (r.edit ? '<a class="gh" style="line-height:28px" target="_blank" rel="noopener noreferrer" href="' + esc(r.url) + '#agfo-forward">Yönlendir</a>' + (r.closed ? '' : '<button type="button" class="gh d" data-act="spam">Spam</button>') : '') + '<a class="gh" style="line-height:28px" target="_blank" rel="noopener noreferrer" href="' + esc(r.url) + '">Tüm alanlar</a>' + (r.edit ? '<button type="button" class="b" data-act="' + (r.closed ? 'reopen' : 'close') + '">' + (r.closed ? 'Yeniden aç' : 'Kaydı kapat') + '</button>' : '') + '</div><h2>' + esc(r.title) + '</h2><p class="m">' + esc([r.site, r.typeText, r.source, r.date].filter(Boolean).join(' · ')) + '</p>';
        html += '<div class="acx-pr">' + f('Durum', '<select data-field="status"' + dis + '>' + opts(own(r).statuses, r.status) + '</select>') + f('Sorumlu', '<select data-field="assigned_user_id"' + dis + '><option value="0">Atanmamış</option>' + opts(r.ownerId && !own(r).users.some(function (u) { return u[0] === r.ownerId; }) ? own(r).users.concat([[r.ownerId, r.owner]]) : own(r).users, r.ownerId || '') + '</select>') + (B.me.admin && own(r).admin ? '<a class="gh acx-add" target="_blank" rel="noopener noreferrer" href="' + esc(own(r).admin) + 'admin.php?page=agfo-ffrt-staff">Sorumlu ekle</a>' : '') + f('Öncelik', '<select data-field="priority"' + dis + '>' + opts(own(r).priorities, r.priority) + '</select>') + f('Hizmet', '<select data-field="program"' + dis + '>' + opts(own(r).services, r.program, 'Belirtilmedi') + '</select>') + f('Son tarih', '<input type="date" data-field="sla_due_at" value="' + esc(r.slaDate) + '"' + dis + '>') + '</div>';
        html += '<div class="acx-cu"><div><h3>Müşteri</h3><div><b>' + esc(r.reporter || r.name) + '</b></div>' + (r.company ? '<div>' + esc(r.company) + (r.country ? ', ' + esc(r.country) : '') + '</div>' : '') + (r.email ? '<div><a href="mailto:' + esc(r.email) + '">' + esc(r.email) + '</a></div>' : '') + (r.phone ? '<div>' + esc(r.phone) + '</div>' : '') + '</div><div><h3>Önceki kayıtlar</h3>' + (r.previous.length ? r.previous.map(function (x) { return '<div><button type="button" class="t" data-open="' + x.id + '">' + esc(x.title) + '</button><br><span class="m">' + esc(x.info) + '</span></div>'; }).join('') : '<div class="m">Kayıt yok</div>') + '</div>' + (r.files.length ? '<div><h3>Ekler</h3>' + r.files.map(function (x) { return '<div><a href="' + esc(x.url) + '" target="_blank" rel="noopener noreferrer">' + esc(x.label) + '</a></div>'; }).join('') + '</div>' : '') + (r.closed && r.reason ? '<div><h3>Kapanış sebebi</h3><div>' + esc(r.reason) + '</div></div>' : '') + '</div>';
        /* desc and events[].html are sanitised with wp_kses_post() on the server */
        html += '<div class="acx-ev in"><header><b>' + esc(r.name) + '</b><span class="m">' + esc(r.date) + '</span></header>' + (r.desc || '<span class="m">Mesaj metni yok</span>') + (r.meta.length ? '<details><summary>Form alanları</summary>' + r.meta.map(function (m) { return '<p><b>' + esc(m[0]) + ':</b> ' + esc(m[1]) + '</p>'; }).join('') + '</details>' : '') + '</div>';
        html += r.events.map(function (e) { return e.kind === 'sys' ? '<div class="acx-ev sys">' + esc(e.at) + ' · ' + (e.by && e.by !== 'Sistem' ? '<b>' + esc(e.by) + '</b> · ' : '') + esc(e.title) + (e.text ? ': ' + esc(e.text) : '') + '</div>' : '<div class="acx-ev ' + e.kind + '"><header><b>' + esc(e.kind === 'in' ? r.name : (e.by || (e.kind === 'note' ? 'Eski kayıt' : 'AGFO'))) + (e.kind === 'note' ? ' · ' + esc(e.title || 'İç not') : '') + '</b><span class="m">' + esc(e.at) + '</span></header>' + e.html + '</div>'; }).join('') + '</div>';
        if (r.edit) { html += '<div class="acx-rep' + (note ? ' nt' : '') + (S.drafts[r.id + S.tab] || S.writing ? ' act' : '') + '"><div class="tabs"><button type="button" data-tab="out" class="' + (note ? '' : 'is-on') + '">Müşteriye yanıt</button><button type="button" data-tab="note" class="' + (note ? 'is-on' : '') + '">İç not</button></div><textarea id="acx-text" aria-label="' + (note ? 'İç not' : 'Yanıt') + '" placeholder="' + (note ? 'Yalnız ekip görür' : 'Yanıtınızı yazın') + '">' + esc(S.drafts[r.id + S.tab] || '') + '</textarea><div id="acx-text-src"' + (S.source[r.id] && !note ? ' class="acx-src"' : ' hidden') + '>' + esc(S.source[r.id] || '') + '</div>' + (note ? '<div class="ft">' : replyTools(r, 'acx-text')) + '<span class="sp"></span><button type="button" class="b p" data-send="acx-text">' + (note ? 'Notu kaydet' : 'Gönder') + '</button></div></div>'; }
        p.innerHTML = html;
    }
    /* Puts a changed record into the list, the board and the pane without a jump. */
    function applied(d, text) {
        if (d.record) {
            S.rows = S.rows.map(function (r) { return r.id === d.record.id ? Object.assign({}, r, d.record) : r; });
            if (S.rec && S.rec.id === d.record.id) { keepDraft(); var s = $('.acx-scr'), y = s ? s.scrollTop : 0; S.rec = d.record; drawPane(); s = $('.acx-scr'); if (s) { s.scrollTop = y; } }
        }
        recount();
        if (S.board) { load(); } else { drawBody(); }
        toast(text || d.message, d.level === 'warning');
    }
    function save(id, fields) { fields.record_id = id; return post('agfo_desk_console_save', fields).then(applied).catch(function (e) { fail(e); if (S.board) { load(); } else { drawBody(); drawPane(); } }); }
    function changeStatus(r, status) {
        if (DONE.indexOf(status) > -1 && !r.closed) { closeDialog(r, status); return; }
        statusDialog(r, status);
    }
    function statusDialog(r, status) {
        var d = dialog('<h2>' + esc(r.title) + '</h2><p>' + esc(label(own(r).statuses, r.status)) + ' → <b>' + esc(label(own(r).statuses, status)) + '</b></p><label class="f">Not (isteğe bağlı)<textarea id="dx-snote" rows="3"></textarea></label><div class="end">' + CANCEL + '<button type="button" class="b p" id="dx-ok">Durumu değiştir</button></div>');
        d.addEventListener('close', function () { if (d.returnValue !== 'ok') { if (S.board) { load(); } else { drawBody(); keepDraft(); drawPane(); } } });
        $('#dx-ok', d).addEventListener('click', function () { var n = $('#dx-snote', d).value.trim(), f = { status: status }; if (n) { f.status_note = n; } d.close('ok'); save(r.id, f); });
    }
    function rowOf(id) {
        id = +id;
        if (S.rec && S.rec.id === id) { return S.rec; }
        var hit = S.rows.filter(function (r) { return r.id === id; })[0];
        if (!hit && S.columns) { Object.keys(S.columns).forEach(function (k) { S.columns[k].rows.forEach(function (r) { if (r.id === id) { hit = r; } }); }); }
        return hit;
    }
    function send(r, box, visibility, btn) {
        var text = $('#' + box).value.trim(), mail = $('#' + box + '-mail'), data;
        if (!text) { toast(visibility === 'customer' ? 'Önce yanıtı yazın.' : 'Önce notu yazın.', true); return Promise.resolve(false); }
        data = { record_id: r.id, note_body: text, note_visibility: visibility };
        if (visibility === 'customer' && mail) {
            data.note_subject = $('#' + box + '-subject').value;
            if (mail.checked) { data.note_send_email = 1; }
            if ($('#' + box + '-orig').checked) { data.note_include_original = 1; }
        }
        btn.disabled = true;
        return post('agfo_desk_console_note', data).then(function (d) {
            if (box === 'acx-text') { $('#acx-text').value = ''; S.drafts[r.id + S.tab] = ''; delete S.source[r.id]; }
            applied(d); return true;
        }).catch(function (e) { fail(e); return false; }).then(function (ok) { btn.disabled = false; return ok; });
    }
    function draft(r, box, btn) {
        btn.disabled = true; btn.textContent = 'Hazırlanıyor';
        post('agfo_ffrt_prepare_reply', { record_id: r.id, prompt: $('#' + box + '-ask').value }).then(function (d) {
            var t = $('#' + box), src = $('#' + box + '-src');
            if (!t || (box === 'acx-text' && (!S.rec || S.rec.id !== r.id))) { return; }
            t.value = d.draft || ''; if (box === 'acx-text') { S.drafts[r.id + 'out'] = t.value; S.source[r.id] = String(d.section || '').trim(); }
            if (src && d.section) { src.hidden = false; src.className = 'acx-src'; src.textContent = String(d.section).trim(); }
            t.focus(); toast(d.ai_available ? 'Taslak hazır. Göndermeden önce kontrol edin.' : 'AI Manager etkin değil, hazır metin kullanıldı.');
        }).catch(fail).then(function () { btn.disabled = false; btn.textContent = 'AI taslağı'; });
    }

    /* ---------- dialogs ---------- */
    function dialog(html, cls) {
        var d = document.createElement('dialog');
        d.className = 'acx-dlg' + (cls ? ' ' + cls : ''); d.innerHTML = html; document.body.appendChild(d);
        d.addEventListener('close', function () { d.remove(); });
        d.addEventListener('click', function (e) { if (e.target === d || e.target.closest('[data-x]')) { d.close(); } });
        d.showModal(); return d;
    }
    var CANCEL = '<button type="button" class="b" data-x="1">Vazgeç</button>';
    function closeDialog(r, status) {
        var states = own(r).statuses.filter(function (s) { return DONE.indexOf(s[0]) > -1; }), d;
        d = dialog('<h2>' + esc(r.title) + '</h2><label class="f">Sonuç<select id="dx-status">' + opts(states, status || 'closed') + '</select></label><label class="f">Kapanış sebebi<select id="dx-reason">' + opts(own(r).reasons, '', 'Belirtilmedi') + '</select></label><label class="f">Kapanış notu<textarea id="dx-note" rows="3"></textarea></label><div class="end">' + CANCEL + '<button type="button" class="b p" id="dx-ok">Kaydı kapat</button></div>');
        d.addEventListener('close', function () { if (S.board) { load(); } else { drawBody(); if (d.returnValue !== 'ok') { keepDraft(); drawPane(); } } });
        $('#dx-ok', d).addEventListener('click', function () { var f = { status: $('#dx-status', d).value, closure_reason: $('#dx-reason', d).value, record_action: 'close' }, n = $('#dx-note', d).value.trim(); if (n) { f.closure_note = n; } d.close('ok'); save(r.id, f); });
    }
    function spamDialog(r) {
        var d = dialog('<h2>Spam olarak kapat</h2><p>' + esc(r.email || r.name) + ' için kayıt kapatılsın mı? Site formundan geldiyse gönderen de engellenir.</p><div class="end">' + CANCEL + '<button type="button" class="b d" id="dx-ok">Spam olarak kapat</button></div>');
        $('#dx-ok', d).addEventListener('click', function () { d.close(); save(r.id, { status: 'closed', closure_reason: 'spam', record_action: 'close' }); });
    }
    function noteDialog(r) {
        var d = dialog('<h2>' + esc(r.name) + '</h2><label class="f">İç not<textarea id="dx-text" rows="4"></textarea></label><div class="end">' + CANCEL + '<button type="button" class="b p" id="dx-ok">Notu kaydet</button></div>');
        $('#dx-ok', d).addEventListener('click', function () { send(r, 'dx-text', 'internal', this).then(function (ok) { if (ok) { d.close(); } }); });
    }
    function replyDialog(id) {
        post('agfo_desk_console_record', { record_id: id }).then(function (r) {
            var last = r.events.filter(function (e) { return e.kind === 'in'; }).pop(), holder = document.createElement('div'); holder.innerHTML = last ? last.html : r.desc;
            var d = dialog('<h2>' + esc(r.name) + '</h2><div class="quote">' + esc(holder.textContent.trim()) + '</div><textarea id="dx-reply" rows="7" aria-label="Yanıt" placeholder="Yanıtınızı yazın"></textarea><div id="dx-reply-src" hidden></div>' + replyTools(r, 'dx-reply') + '</div><div class="end">' + CANCEL + '<button type="button" class="b p" id="dx-ok">Gönder</button></div>');
            d.agfoRecord = r;
            $('#dx-ok', d).addEventListener('click', function () { send(r, 'dx-reply', 'customer', this).then(function (ok) { if (ok) { d.close(); } }); });
        }).catch(fail);
    }
    function palette() {
        if ($('dialog[open]')) { return; }
        var d = dialog('<input type="text" id="pal-q" placeholder="Kayıt, müşteri, sayfa veya işlem ara" aria-label="Ara" autocomplete="off"><div class="pal-list"></div>', 'pal'), found = [], entries = [], at = 0, timer = 0, seq = 0;
        var pages = all('.agfo-nav-main').map(function (a) { return ['Sayfalar', a.textContent.trim(), '', function () { location.href = a.href; }]; });
        var acts = [['İşlemler', 'Listeye geç', '', function () { mode(false); }], ['İşlemler', 'Panoya geç', '', function () { mode(true); }]];
        if (B.newUrl) { acts.unshift(['İşlemler', 'Yeni kayıt', '', function () { location.href = B.newUrl; }]); }
        function draw() {
            var q = $('#pal-q', d).value.toLocaleLowerCase('tr').trim(), g = '';
            var views = Object.keys(B.views).map(function (k) { return ['Görünümler', B.views[k], S.counts[k] + ' kayıt', function () { S.q.view = k; reset(); }]; });
            entries = found.concat(views.concat(pages, acts).filter(function (e) { return e[1].toLocaleLowerCase('tr').indexOf(q) > -1; })); at = Math.min(at, Math.max(0, entries.length - 1));
            $('.pal-list', d).innerHTML = entries.map(function (e, i) { var h = e[0] !== g ? '<h3>' + esc(g = e[0]) + '</h3>' : ''; return h + '<button type="button" data-i="' + i + '" class="' + (i === at ? 'is-on' : '') + '">' + esc(e[1]) + '<span>' + esc(e[2]) + '</span></button>'; }).join('') || '<div class="acx-empty">Sonuç yok</div>';
        }
        function run(i) { var e = entries[i]; if (e) { d.close(); e[3](); } }
        function search() {
            var q = $('#pal-q', d).value.trim(), mine = ++seq; at = 0; found = []; draw(); clearTimeout(timer);
            if (q.length < 2) { return; }
            timer = setTimeout(function () { post('agfo_desk_console_list', { site: 'all', view: 'all', s: q }).then(function (r) { if (mine !== seq) { return; } found = r.rows.slice(0, 8).map(function (x) { return ['Kayıtlar', x.name + ' · ' + x.title, x.site, function () { open(x.id); }]; }); draw(); }).catch(fail); }, 220);
        }
        $('#pal-q', d).addEventListener('input', search);
        d.addEventListener('click', function (e) { var b = e.target.closest('[data-i]'); if (b) { run(+b.getAttribute('data-i')); } });
        d.addEventListener('keydown', function (e) {
            if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && entries.length) { e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : -1) + entries.length) % entries.length; draw(); $('.pal-list .is-on', d).scrollIntoView({ block: 'nearest' }); }
            else if (e.key === 'Enter' && e.target.id === 'pal-q') { e.preventDefault(); run(at); }
        });
        draw(); $('#pal-q', d).focus();
    }
    function mode(board) { if (S.board === board && !S.full) { return; } keepDraft(); S.board = board; S.fromBoard = false; reset(); }

    /* ---------- events ---------- */
    on(document, 'click', function (e) {
        var t = e.target, b, r;
        if (t.closest('#agfo-console-search')) { palette(); return; }
        if ((b = t.closest('#agfo-console-views a')) && !e.ctrlKey && !e.metaKey && !e.shiftKey) { e.preventDefault(); S.q.view = b.getAttribute('data-view'); setCounts(S.counts); reset(); return; }
        if ((b = t.closest('[data-ai]'))) { r = b.closest('dialog') ? b.closest('dialog').agfoRecord : S.rec; draft(r, b.getAttribute('data-ai'), b); return; }
        if (!app.contains(t)) { return; }
        if ((b = t.closest('[data-open]'))) { open(+b.getAttribute('data-open')); return; }
        if ((b = t.closest('[data-reply]'))) { replyDialog(+b.getAttribute('data-reply')); return; }
        if ((b = t.closest('[data-note]'))) { noteDialog(rowOf(b.getAttribute('data-note'))); return; }
        if ((b = t.closest('[data-mode]'))) { mode(b.getAttribute('data-mode') === 'board'); return; }
        if ((b = t.closest('[data-tab]'))) { keepDraft(); S.tab = b.getAttribute('data-tab'); drawPane(); $('#acx-text').focus(); return; }
        if ((b = t.closest('[data-send]'))) { send(S.rec, 'acx-text', S.tab === 'note' ? 'internal' : 'customer', b); return; }
        if (!(b = t.closest('[data-act]'))) { return; }
        switch (b.getAttribute('data-act')) {
            case 'more': load(true); break;
            case 'uncheck': S.checked = {}; drawBody(); break;
            case 'back': keepDraft(); S.full = false; if (S.fromBoard) { S.fromBoard = false; S.board = true; drawTop(); load(); } else { drawBody(); } break;
            case 'mark': post('agfo_desk_console_mark', { record_id: S.rec.id }).then(function (d) { S.rec.mark = d.mark; keepDraft(); drawPane(); recount(); toast(d.message); }).catch(fail); break;
            case 'close': keepDraft(); closeDialog(S.rec); break;
            case 'reopen': save(S.rec.id, { record_action: 'reopen', status: DONE.indexOf(S.rec.status) > -1 ? 'follow_up' : S.rec.status }); break;
            case 'spam': spamDialog(S.rec); break;
        }
    });
    on(document, 'change', function (e) {
        var t = e.target, id, f, v;
        if ((id = t.getAttribute('data-status'))) { changeStatus(rowOf(id), t.value); return; }
        if ((id = t.getAttribute('data-check'))) { if (t.checked) { S.checked[id] = 1; } else { delete S.checked[id]; } drawBulk(); return; }
        if ((f = t.getAttribute('data-field'))) {
            if (f === 'status') { keepDraft(); changeStatus(S.rec, t.value); return; }
            v = {}; v[f] = f === 'sla_due_at' && t.value ? t.value + 'T' + S.rec.slaTime : t.value; save(S.rec.id, v); return;
        }
        if (/-tpl$/.test(t.id) && t.value !== '') { var box = t.id.replace(/-tpl$/, ''), dl = t.closest('dialog'); $('#' + box).value = greet(own(dl ? dl.agfoRecord : S.rec).templates[+t.value][1], dl ? dl.agfoRecord : S.rec); $('#' + box).focus(); return; }
        if (t.id === 'acx-site') { S.q.site = t.value; reset(); } else if (t.id === 'acx-type') { S.q.type = t.value; reset(); } else if (t.id === 'acx-status') { S.q.status = t.value; if (t.value && DONE.indexOf(t.value) > -1 && S.q.view === 'open') { S.q.view = 'all'; } reset(); } else if (t.id === 'acx-sort') { S.q.sort = t.value; reset(); } else if (t.id === 'acx-view') { S.q.view = t.value; reset(); }
        else if (t.name === 'bulk_action') { all('#acx-bulk-form [data-for]').forEach(function (el) { el.hidden = el.getAttribute('data-for').split(' ').indexOf(t.value) < 0; }); }
    });
    var typing = 0;
    app.addEventListener('input', function (e) {
        if (e.target.id !== 'acx-q') { return; }
        S.q.s = e.target.value; clearTimeout(typing);
        /* the field keeps its focus: only the list is redrawn */
        typing = setTimeout(function () { S.q.s = S.q.s.trim(); S.checked = {}; S.full = false; remember(); load(); }, 260);
    });
    app.addEventListener('submit', function (e) {
        if (e.target.id !== 'acx-bulk-form') { return; }
        e.preventDefault();
        var data = { record_ids: Object.keys(S.checked).map(Number) }, act = e.target.bulk_action.value, btn = $('.b.p', e.target);
        if (!act) { toast('Önce bir işlem seçin.', true); return; }
        all('[name]', e.target).forEach(function (el) { data[el.name] = el.value; });
        function run() { btn.disabled = true; post('agfo_desk_console_bulk', data).then(function (d) { var again = S.rec && S.checked[S.rec.id]; if (act === 'delete' && again) { S.rec = null; S.sel = 0; again = false; } S.checked = {}; $('#acx-bulk').innerHTML = ''; toast(d.message, d.level === 'warning'); load().then(function () { if (again) { open(S.sel, !S.full); } else { first(); } }); }).catch(fail).then(function () { btn.disabled = false; }); }
        if (act !== 'close' && act !== 'delete') { run(); return; }
        var dl = dialog('<h2>' + data.record_ids.length + ' kayıt ' + (act === 'close' ? 'kapatılsın mı?' : 'kalıcı olarak silinsin mi?') + '</h2><p>' + (act === 'close' ? 'Kayıtlar sonradan yeniden açılabilir.' : 'Bu işlem geri alınamaz.') + '</p><div class="end">' + CANCEL + '<button type="button" class="b ' + (act === 'close' ? 'p' : 'd') + '" id="dx-ok">' + (act === 'close' ? 'Kapat' : 'Kalıcı sil') + '</button></div>');
        $('#dx-ok', dl).addEventListener('click', function () { dl.close(); run(); });
    });
    on(document, 'keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'k') { e.preventDefault(); e.stopImmediatePropagation(); palette(); return; } /* before the WordPress command palette */
        if (e.ctrlKey || e.metaKey || e.altKey || S.board || $('dialog[open]') || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || e.target.isContentEditable) { return; }
        var k = e.key.toLowerCase(), i;
        if (k === 'j' || k === 'k') { i = S.rows.map(function (r) { return r.id; }).indexOf(S.sel) + (k === 'j' ? 1 : -1); if (S.rows[i]) { open(S.rows[i].id, !S.full); var el = $('.acx-it.is-on'); if (el) { el.scrollIntoView({ block: 'nearest' }); } } }
        else if (k === 'r' && $('#acx-text')) { e.preventDefault(); $('#acx-text').focus(); }
    }, true);
    /* the reply tools take room only while someone is writing */
    app.addEventListener('focusin', function (e) { var b = e.target.closest('.acx-rep'); if (b && e.target.id === 'acx-text') { b.classList.add('act'); S.writing = true; } });
    /* board drag and drop; the status list on each card does the same without a mouse */
    var drag = 0;
    function over(col) { all('.acx-col').forEach(function (c) { c.classList.toggle('ov', c === col); }); }
    app.addEventListener('dragstart', function (e) { var c = e.target.closest && e.target.closest('.acx-card[draggable=true]'); if (!c) { return; } drag = +c.getAttribute('data-card'); c.classList.add('dr'); e.dataTransfer.setData('text/plain', String(drag)); e.dataTransfer.effectAllowed = 'move'; });
    app.addEventListener('dragover', function (e) { var c = drag && e.target.closest('.acx-col'); if (c) { e.preventDefault(); } over(c || null); });
    app.addEventListener('dragend', function () { drag = 0; over(null); all('.acx-card.dr').forEach(function (c) { c.classList.remove('dr'); }); });
    app.addEventListener('drop', function (e) {
        var c = e.target.closest('.acx-col'), key, r = rowOf(drag); if (!drag || !c || !r) { return; }
        e.preventDefault(); key = c.getAttribute('data-col'); drag = 0; over(null);
        if (S.columns[key].rows.some(function (x) { return x.id === r.id; })) { return; }
        if (B.columns[key].drop) { save(r.id, { status: B.columns[key].drop }); } else { closeDialog(r); }
    });
    on(window, 'beforeunload', function (e) { keepDraft(); if (Object.keys(S.drafts).some(function (k) { return S.drafts[k] && S.drafts[k].trim(); })) { e.preventDefault(); e.returnValue = ''; } });

    function fit() { app.style.setProperty('--acx-top', Math.max(0, Math.round(app.getBoundingClientRect().top + window.scrollY)) + 'px'); }
    app.innerHTML = '<div class="acx-top"></div><div class="acx-down" role="status" hidden></div><div id="acx-body"></div>';
    drawTop(); drawBody(); fit(); load().then(first);
    on(window, 'resize', fit); on(window, 'load', fit);
    return {
        /* the page tells when records arrived while the list is open and nobody is writing */
        refresh: function () { if (!S.board && !S.writing && !$('dialog[open]') && !Object.keys(S.checked).length && S.rows.length <= 50) { load(); } else { recount(); } },
        open: open, counts: setCounts, down: down, scope: function () { return S.q.site; },
        dirty: function () { keepDraft(); return Object.keys(S.drafts).some(function (k) { return S.drafts[k] && S.drafts[k].trim(); }); }
    };
};
