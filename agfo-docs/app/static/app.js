/* AGFO Belgeler: SuperDoc editor + AI Manager tools. */
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
  const st = { docs: [], id: null, title: '', sd: null, dirty: false, catalog: null, user: 'AGFO', snap: null,
    chat: [], lastResult: null, backend: '', saving: false, autosave: null, opening: false };

  // ------------------------------------------------------------------ helpers
  async function api(path, opts) {
    opts = opts || {};
    const h = Object.assign({ 'X-AGFO-Docs': '1' }, opts.headers || {});
    let body = opts.body;
    if (opts.json !== undefined) { h['Content-Type'] = 'application/json'; body = JSON.stringify(opts.json); }
    const r = await fetch(path, { method: opts.method || (body !== undefined ? 'POST' : 'GET'), headers: h, body, credentials: 'same-origin' });
    if (r.status === 401 && path !== '/api/login') { showLogin(); throw new Error('Oturum kapandı.'); }
    if (opts.raw) { if (!r.ok) throw new Error('HTTP ' + r.status); return r; }
    let d = {};
    try { d = await r.json(); } catch (e) { d = {}; }
    if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
    return d;
  }
  function status(msg, err) {
    const s = $('#status');
    s.textContent = msg || '';
    s.className = err ? 'err' : '';
  }
  function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
  function fmtDate(t) { const d = new Date(t * 1000); return d.toLocaleDateString('tr-TR') + ' ' + d.toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' }); }
  function fmtSize(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; }
  function opt(sel, values, cur) {
    const el = $(sel);
    el.innerHTML = '';
    values.forEach((v) => {
      const o = document.createElement('option');
      if (typeof v === 'object') { o.value = v.key; o.textContent = v.label; if (v.desc) o.title = v.desc; } else { o.value = v; o.textContent = v; }
      el.appendChild(o);
    });
    if (cur !== undefined) el.value = cur;
  }
  function busy(on, btn) {
    document.body.classList.toggle('busy', !!on);
    if (btn) btn.disabled = !!on;
  }
  // Safe HTML from AI output: only basic text structure survives.
  const ALLOWED = new Set(['P', 'BR', 'STRONG', 'B', 'EM', 'I', 'U', 'S', 'UL', 'OL', 'LI', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
    'BLOCKQUOTE', 'TABLE', 'THEAD', 'TBODY', 'TR', 'TD', 'TH', 'A', 'SUB', 'SUP', 'CODE', 'PRE', 'SPAN']);
  function sanitize(html) {
    const doc = new DOMParser().parseFromString('<div>' + (html || '') + '</div>', 'text/html');
    const walk = (node) => {
      Array.from(node.childNodes).forEach((c) => {
        if (c.nodeType === 1) {
          if (!ALLOWED.has(c.tagName)) {
            if (['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'SVG', 'MATH', 'TEMPLATE'].includes(c.tagName)) { c.remove(); return; }
            walk(c);
            c.replaceWith(...Array.from(c.childNodes));
            return;
          }
          Array.from(c.attributes).forEach((a) => {
            const keep = (c.tagName === 'A' && a.name === 'href' && /^https?:\/\//i.test(a.value)) ||
              ((c.tagName === 'TD' || c.tagName === 'TH') && (a.name === 'colspan' || a.name === 'rowspan'));
            if (!keep) c.removeAttribute(a.name);
          });
          walk(c);
        } else if (c.nodeType !== 3) {
          c.remove();
        }
      });
    };
    const root = doc.body.firstChild;
    walk(root);
    return root.innerHTML;
  }
  function textToHtml(t) {
    return String(t || '').split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean)
      .map((p) => '<p>' + esc(p).replace(/\n/g, '<br>') + '</p>').join('');
  }

  // ------------------------------------------------------------------ auth
  function showLogin() {
    $('#app').hidden = true;
    $('#login').hidden = false;
    $('#pw').focus();
  }
  async function showApp() {
    $('#login').hidden = true;
    $('#app').hidden = false;
    try {
      const s = await api('/api/settings');
      st.user = s.user_name || 'AGFO';
    } catch (e) { /* ignore */ }
    await refreshFiles();
    loadAI();
  }
  $('#loginForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('#loginMsg').textContent = '';
    try {
      await api('/api/login', { json: { password: $('#pw').value } });
      $('#pw').value = '';
      showApp();
    } catch (err) { $('#loginMsg').textContent = err.message; }
  });
  $('#btnLogout').addEventListener('click', async () => {
    if (st.dirty && !confirm('Kaydedilmemiş değişiklikler var. Çıkılsın mı?')) return;
    try { await api('/api/logout', { json: {} }); } catch (e) { /* ignore */ }
    st.dirty = false;
    location.href = '/';
  });

  // ------------------------------------------------------------------ files
  async function refreshFiles(list) {
    st.docs = list || (await api('/api/files')).files;
    renderFiles();
  }
  function renderFiles() {
    const q = $('#search').value.trim().toLocaleLowerCase('tr-TR');
    const ul = $('#fileList');
    ul.innerHTML = '';
    const rows = st.docs.filter((d) => !q || d.title.toLocaleLowerCase('tr-TR').includes(q));
    $('#emptyFiles').hidden = rows.length > 0 || st.side !== 'docs';
    rows.forEach((d) => {
      const li = document.createElement('li');
      li.className = d.id === st.id ? 'on' : '';
      li.title = d.title;
      li.innerHTML = '<span class="fname"></span><span class="fmeta"></span><span class="fact"><button data-a="ren" title="Yeniden adlandır">✎</button><button data-a="del" title="Sil">✕</button></span>';
      li.querySelector('.fname').textContent = d.title;
      li.querySelector('.fmeta').textContent = fmtDate(d.mtime);
      li.addEventListener('click', (e) => {
        const a = e.target.dataset && e.target.dataset.a;
        if (a === 'ren') return renameDoc(d);
        if (a === 'del') return deleteDoc(d);
        openDoc(d.id);
      });
      ul.appendChild(li);
    });
  }
  $('#search').addEventListener('input', renderFiles);
  $('#btnFiles').addEventListener('click', () => $('#files').classList.toggle('closed'));

  function askName(title, value) {
    return new Promise((resolve) => {
      const dlg = $('#dlgName');
      $('#nameTitle').textContent = title;
      $('#nameInput').value = value || '';
      const done = (v) => { dlg.close(); $('#nameForm').onsubmit = null; $('#nameCancel').onclick = null; resolve(v); };
      $('#nameForm').onsubmit = (e) => { e.preventDefault(); done($('#nameInput').value.trim()); };
      $('#nameCancel').onclick = () => done(null);
      dlg.showModal();
      $('#nameInput').select();
    });
  }
  async function renameDoc(d) {
    const t = await askName('Yeniden adlandır', d.title);
    if (!t) return;
    try {
      const r = await api('/api/rename', { json: { id: d.id, title: t } });
      if (d.id === st.id) { st.title = t; $('#docTitle').value = t; }
      refreshFiles(r.files);
    } catch (e) { status(e.message, true); }
  }
  async function deleteDoc(d) {
    if (!confirm('"' + d.title + '" silinsin mi?')) return;
    try {
      const r = await api('/api/delete', { json: { id: d.id } });
      if (d.id === st.id) closeEditor();
      refreshFiles(r.files);
      status('Silindi: ' + d.title);
    } catch (e) { status(e.message, true); }
  }

  // ------------------------------------------------------------------ editor
  function closeEditor() {
    if (st.sd) { try { st.sd.destroy(); } catch (e) { /* ignore */ } }
    st.sd = null; st.id = null; st.title = ''; st.dirty = false;
    $('#editor').innerHTML = ''; $('#toolbar').innerHTML = '';
    $('#editor').hidden = true; $('#welcome').hidden = false;
    marks.list = []; marks.ed = null; marks.layer = null;
    $('#btnMarks').hidden = true; $('#tabOutline').disabled = true; setSide('docs');
    setDocUI(false);
    renderFiles();
  }
  function setDocUI(on) {
    ['#btnSave', '#btnDownload', '#mode', '#btnAI', '#docTitle'].forEach((s) => { $(s).disabled = !on; });
    $('#btnVersions').disabled = !(on && st.id);
    $('#docTitle').value = on ? st.title : '';
    $('#dirty').hidden = !st.dirty;
  }
  function markDirty(v) {
    st.dirty = v;
    $('#dirty').hidden = !v;
    clearTimeout(st.autosave);
    if (v && st.id) st.autosave = setTimeout(() => { if (st.dirty && !st.saving) save(true); }, 90000);
  }
  function mount(file, title, id) {
    if (st.sd) { try { st.sd.destroy(); } catch (e) { /* ignore */ } }
    marks.list = []; marks.ed = null; marks.layer = null; $('#btnMarks').hidden = true;
    $('#editor').innerHTML = '<div id="sd"></div>';
    $('#toolbar').innerHTML = '<div id="sdbar"></div>';
    $('#welcome').hidden = true;
    $('#editor').hidden = false;
    st.id = id || null;
    st.title = title;
    st.dirty = false;
    st.opening = true;
    const cfg = {
      selector: '#sd',
      toolbar: '#sdbar',
      documentMode: $('#mode').value || 'editing',
      user: { name: st.user, email: '' },
      telemetry: { enabled: false },
      disablePiniaDevtools: true,
      onReady: () => {
        st.opening = false; setDocUI(true); status(title + ' açıldı');
        bindMarks(); $('#tabOutline').disabled = false; setSide('outline');
        setTimeout(() => { try { if (document.activeElement && document.activeElement.tagName === 'BUTTON') document.activeElement.blur(); const ed = editor(); if (typeof ed.focus === 'function') ed.focus(); else ed.view.focus(); } catch (e) { /* ignore */ } }, 80);
      },
      onEditorUpdate: () => { if (!st.opening) markDirty(true); },
      onException: (p) => { status('Editör hatası: ' + ((p && p.error && p.error.message) || ''), true); },
    };
    if (file) cfg.document = file;
    st.sd = new window.SuperDoc(cfg);
    setDocUI(true);
    renderFiles();
  }
  async function openDoc(id) {
    if (id === st.id) return;
    if (st.dirty && !confirm('Kaydedilmemiş değişiklikler var. Devam edilsin mi?')) return;
    const d = st.docs.find((x) => x.id === id);
    status('Açılıyor…');
    try {
      const r = await api('/api/file?id=' + encodeURIComponent(id), { raw: true });
      const blob = await r.blob();
      const title = d ? d.title : id;
      mount(new File([blob], title + '.docx', { type: DOCX }), title, id);
    } catch (e) { status(e.message, true); }
  }
  async function newDoc() {
    if (st.dirty && !confirm('Kaydedilmemiş değişiklikler var. Devam edilsin mi?')) return;
    const t = await askName('Yeni belge', 'Yeni belge');
    if (!t) return;
    mount(null, t, null);
    markDirty(true);
  }
  $('#btnNew').addEventListener('click', newDoc);
  $('#btnNew2').addEventListener('click', newDoc);
  const pickFile = () => $('#fileInput').click();
  $('#btnUpload').addEventListener('click', pickFile);
  $('#btnUpload2').addEventListener('click', pickFile);
  $('#fileInput').addEventListener('change', async () => {
    const f = $('#fileInput').files[0];
    $('#fileInput').value = '';
    if (!f) return;
    if (!/\.docx$/i.test(f.name)) { status('Yalnız .docx dosyası yüklenir.', true); return; }
    if (st.dirty && !confirm('Kaydedilmemiş değişiklikler var. Devam edilsin mi?')) return;
    const title = f.name.replace(/\.docx$/i, '');
    try {
      const r = await api('/api/save?title=' + encodeURIComponent(title), { body: f, headers: { 'Content-Type': DOCX } });
      await refreshFiles(r.files);
      st.id = null;
      await openDoc(r.id);
      status('Yüklendi: ' + title);
    } catch (e) { status(e.message, true); }
  });

  async function exportBlob() {
    return st.sd.export({ exportType: ['docx'], triggerDownload: false, commentsType: 'external', isFinalDoc: false });
  }
  async function save(auto) {
    if (!st.sd || st.saving) return;
    st.saving = true;
    const btn = $('#btnSave');
    busy(true, btn);
    try {
      const blob = await exportBlob();
      const title = ($('#docTitle').value.trim() || st.title || 'Belge');
      const q = st.id ? '?id=' + encodeURIComponent(st.id) + '&title=' + encodeURIComponent(title) : '?title=' + encodeURIComponent(title);
      const r = await api('/api/save' + q, { body: blob, headers: { 'Content-Type': DOCX } });
      st.id = r.id; st.title = title;
      markDirty(false);
      await refreshFiles(r.files);
      setDocUI(true);
      status((auto ? 'Otomatik kaydedildi ' : 'Kaydedildi ') + new Date().toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' }));
    } catch (e) { status('Kaydedilemedi: ' + e.message, true); }
    st.saving = false;
    busy(false, btn);
  }
  $('#btnSave').addEventListener('click', () => save(false));
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); if (st.sd) save(false); }
  }, true);
  $('#docTitle').addEventListener('change', () => { if (st.sd) markDirty(true); });
  $('#btnDownload').addEventListener('click', async () => {
    try {
      const blob = await exportBlob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = ($('#docTitle').value.trim() || 'belge') + '.docx';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (e) { status(e.message, true); }
  });
  $('#mode').addEventListener('change', () => { if (st.sd) st.sd.setDocumentMode($('#mode').value); });
  window.addEventListener('beforeunload', (e) => { if (st.dirty) { e.preventDefault(); e.returnValue = ''; } });

  $('#btnVersions').addEventListener('click', async () => {
    if (!st.id) return;
    const ul = $('#versionList');
    ul.innerHTML = '<li class="muted">Yükleniyor…</li>';
    $('#dlgVersions').showModal();
    try {
      const r = await api('/api/versions?id=' + encodeURIComponent(st.id));
      ul.innerHTML = r.versions.length ? '' : '<li class="muted">Önceki sürüm yok.</li>';
      r.versions.forEach((v) => {
        const li = document.createElement('li');
        const m = v.v.match(/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})$/);
        li.innerHTML = '<span></span><button data-a="dl">İndir</button><button data-a="rs">Geri yükle</button>';
        li.querySelector('span').textContent = (m ? m[3] + '.' + m[2] + '.' + m[1] + ' ' + m[4] + ':' + m[5] : v.v) + ' · ' + fmtSize(v.size);
        li.querySelector('[data-a=dl]').onclick = () => { location.href = '/api/version?id=' + encodeURIComponent(st.id) + '&v=' + v.v; };
        li.querySelector('[data-a=rs]').onclick = async () => {
          if (!confirm('Bu sürüm geri yüklensin mi? Mevcut hâl de sürüm olarak saklanır.')) return;
          try {
            await api('/api/restore?id=' + encodeURIComponent(st.id) + '&v=' + v.v, { body: '' });
            $('#dlgVersions').close();
            const id = st.id; st.id = null; st.dirty = false;
            await refreshFiles();
            await openDoc(id);
          } catch (e) { status(e.message, true); }
        };
        ul.appendChild(li);
      });
    } catch (e) { ul.innerHTML = '<li class="err"></li>'; ul.firstChild.textContent = e.message; }
  });
  $('#verClose').addEventListener('click', () => $('#dlgVersions').close());

  // ------------------------------------------------------------------ side panel: documents / headings
  st.side = 'docs';
  function setSide(name) {
    st.side = name;
    $$('.side-tabs button').forEach((b) => b.classList.toggle('on', b.dataset.side === name));
    $$('[data-sidepane]').forEach((el) => { el.hidden = el.dataset.sidepane !== name; });
    $('#emptyFiles').hidden = name !== 'docs' || $('#fileList').children.length > 0;
    $('#emptyOutline').hidden = name !== 'outline' || $('#outline').children.length > 0;
    if (name === 'outline') buildOutline();
  }
  $$('.side-tabs button').forEach((b) => b.addEventListener('click', () => { if (!b.disabled) setSide(b.dataset.side); }));
  function styleLevel(styleId) {
    const m = String(styleId || '').match(/^(?:heading|balk|başlık|titre|berschrift|encabezado|ttulo)\s*([1-6])$/i);
    if (m) return parseInt(m[1], 10);
    return /^(title|konuBal|kapak)$/i.test(String(styleId || '')) ? 1 : 0;
  }
  async function buildOutline() {
    const ed = editor();
    const ul = $('#outline');
    if (!ed || st.side !== 'outline') return;
    const levels = new Map();
    try {
      let offset = 0;
      for (let i = 0; i < 20; i++) {
        const r = await ed.doc.blocks.list({ nodeTypes: ['heading'], offset, limit: 500 });
        (r.blocks || []).forEach((b) => { if (b.nodeType === 'heading') levels.set(b.nodeId, b.headingLevel || 1); });
        offset += (r.blocks || []).length;
        if (!r.blocks || !r.blocks.length || offset >= (r.total || 0)) break;
      }
    } catch (e) { /* style names are used instead */ }
    const items = [];
    ed.state.doc.descendants((n, pos) => {
      if (!n.isTextblock) return true;
      const a = n.attrs || {};
      const lvl = levels.get(a.paraId) || levels.get(a.sdBlockId) || styleLevel(a.paragraphProperties && a.paragraphProperties.styleId);
      const text = n.textContent.trim();
      if (lvl && text) items.push({ pos, lvl, text });
      return false;
    });
    ul.innerHTML = '';
    items.forEach((it) => {
      const li = document.createElement('li');
      li.className = 'l' + Math.min(6, it.lvl);
      li.textContent = it.text;
      li.title = it.text;
      li.addEventListener('click', () => {
        scrollToPos(it.pos + 1, 'start');
      });
      ul.appendChild(li);
    });
    $('#emptyOutline').hidden = items.length > 0;
  }
  let outlineTimer = null;
  function outlineSoon() { clearTimeout(outlineTimer); outlineTimer = setTimeout(buildOutline, 700); }

  // ------------------------------------------------------------------ marks: AI target and changed text (screen only, not saved)
  const marks = { list: [], layer: null, unsub: null, ed: null };
  function markLayer() {
    const ed = editor();
    const pe = ed && ed.presentationEditor;
    const ov = pe && pe.overlayElement;
    if (!ov || !ov.parentElement) return null;
    if (!marks.layer || marks.layer.parentElement !== ov.parentElement) {
      marks.layer = document.createElement('div');
      marks.layer.className = 'agfo-marks';
      ov.parentElement.insertBefore(marks.layer, ov);
    }
    return marks.layer;
  }
  function renderMarks() {
    const layer = markLayer();
    const ed = editor();
    if (!layer || !ed) return;
    layer.innerHTML = '';
    const pe = ed.presentationEditor;
    marks.list.forEach((m) => {
      let rects = [];
      try { rects = pe.getRangeRects(m.from, m.to, layer.parentElement) || []; } catch (e) { rects = []; }
      rects.forEach((r) => {
        if (r.width < 1 || r.height < 1) return;
        const d = document.createElement('div');
        d.className = 'agfo-mark ' + m.kind;
        d.style.left = r.left + 'px'; d.style.top = r.top + 'px';
        d.style.width = r.width + 'px'; d.style.height = r.height + 'px';
        layer.appendChild(d);
      });
    });
    const n = marks.list.filter((m) => m.kind === 'changed').length;
    $('#btnMarks').hidden = n === 0;
    $('#btnMarks').textContent = 'AI işaretlerini kaldır (' + n + ')';
  }
  function bindMarks() {
    const ed = editor();
    if (!ed || marks.ed === ed) return;
    marks.ed = ed;
    marks.list = [];
    ed.on('transaction', (p) => {
      const tr = p && p.transaction;
      if (!tr || !tr.docChanged) return;
      marks.list.forEach((m) => { m.from = tr.mapping.map(m.from, 1); m.to = tr.mapping.map(m.to, -1); });
      marks.list = marks.list.filter((m) => m.to > m.from);
      requestAnimationFrame(renderMarks);
    });
    ed.on('update', () => { if (!st.opening) outlineSoon(); });
    try { if (marks.unsub) marks.unsub(); marks.unsub = ed.presentationEditor.onLayoutUpdated(() => requestAnimationFrame(renderMarks)); } catch (e) { /* ignore */ }
  }
  function setMark(kind, from, to, replace) {
    if (from === null || to === null || to <= from) return null;
    if (replace) marks.list = marks.list.filter((m) => m.kind !== kind);
    const m = { kind, from, to };
    marks.list.push(m);
    renderMarks();
    return m;
  }
  function clearMarks(kind) { marks.list = marks.list.filter((m) => kind && m.kind !== kind); renderMarks(); }
  $('#btnMarks').addEventListener('click', () => clearMarks('changed'));
  window.addEventListener('resize', () => requestAnimationFrame(renderMarks));
  // where: 'start' puts the position near the top, 'center' only scrolls when it is out of view.
  async function scrollToPos(pos, where) {
    const ed = editor();
    const box = $('#editor');
    if (!ed) return;
    const pe = ed.presentationEditor;
    let rects = [];
    try { rects = pe.getRangeRects(pos, Math.min(pos + 2, ed.state.doc.content.size), box) || []; } catch (e) { rects = []; }
    if (!rects.length) {
      // Pages far from view are not drawn: go to the page from the layout first, then measure.
      let frag = null, page = null;
      try {
        const L = pe.getLayoutSnapshot().layout;
        let best = -1;
        for (const pg of L.pages || []) {
          for (const x of pg.fragments || []) {
            if (typeof x.pmStart === 'number' && x.pmStart <= pos + 1 && x.pmStart > best) { best = x.pmStart; page = pg; frag = x; }
          }
        }
      } catch (e) { page = null; }
      if (!page) return;
      try { await pe.scrollToPage(page.number, 'auto'); } catch (e) { /* ignore */ }
      await new Promise((r) => setTimeout(r, 150));
      try { rects = pe.getRangeRects(pos, Math.min(pos + 2, ed.state.doc.content.size), box) || []; } catch (e) { rects = []; }
      if (!rects.length) {
        let zoom = 1;
        try { zoom = pe.zoom || 1; } catch (e) { zoom = 1; }
        box.scrollTo({ top: Math.max(0, box.scrollTop + (frag.y || 0) * zoom - 24) });
        return;
      }
    }
    const top = rects[0].top;
    if (where !== 'start' && top > 40 && top < box.clientHeight - 80) return;
    const target = box.scrollTop + top - (where === 'start' ? 24 : box.clientHeight / 3);
    box.scrollTo({ top: Math.max(0, target), behavior: 'smooth' });
  }

  // ------------------------------------------------------------------ selection
  function editor() { return st.sd && st.sd.activeEditor; }
  async function readSelection() {
    const ed = editor();
    if (!ed) return null;
    let info = null;
    try { info = await ed.doc.selection.current({ includeText: true }); } catch (e) { info = null; }
    let from = null, to = null, text = info && info.text ? info.text : '';
    try {
      const sel = ed.state.selection;
      from = sel.from; to = sel.to;
      if (!text && to > from) text = ed.state.doc.textBetween(from, to, '\n\n', ' ');
    } catch (e) { /* ignore */ }
    if (!text || !text.trim()) return null;
    return { info, text, from, to, at: Date.now() };
  }
  // Panel clicks move focus away from the document: remember the selection first.
  $('#ai').addEventListener('pointerdown', () => {
    readSelection().then((s) => { if (s) st.snap = s; });
  }, true);
  async function selection() {
    const live = await readSelection();
    if (live) { st.snap = live; return live; }
    if (st.snap && Date.now() - st.snap.at < 10 * 60000) return st.snap;
    return null;
  }
  function changeOpts() { return $('#mode').value === 'suggesting' ? { changeMode: 'tracked' } : undefined; }
  function toSelectionTarget(t) {
    if (!t || !t.segments || !t.segments.length) return null;
    const a = t.segments[0], b = t.segments[t.segments.length - 1];
    return { kind: 'selection', start: { kind: 'text', blockId: a.blockId, offset: a.range.start },
      end: { kind: 'text', blockId: b.blockId, offset: b.range.end } };
  }
  function htmlToText(html) {
    const doc = new DOMParser().parseFromString('<div>' + (html || '') + '</div>', 'text/html');
    const out = [];
    doc.body.firstChild.querySelectorAll('p,h1,h2,h3,h4,h5,h6,li,blockquote,pre,tr').forEach((el) => {
      if (el.querySelector('p,li,tr')) return;
      const t = (el.tagName === 'TR' ? Array.from(el.children).map((c) => c.textContent.trim()).join('\t') : el.textContent).trim();
      if (t) out.push((el.tagName === 'LI' ? '- ' : '') + t);
    });
    return out.length ? out.join('\n\n') : doc.body.textContent.trim();
  }
  // Suggesting mode: SuperDoc tracks plain-text edits only, so the result goes in as text there.
  function docSize() { try { return editor().state.doc.content.size; } catch (e) { return 0; } }
  function livePending(snap) {
    const m = marks.list.find((x) => x.kind === 'pending');
    return m ? { from: m.from, to: m.to } : { from: snap.from, to: snap.to };
  }
  async function replaceSelection(snap, html) {
    const r = livePending(snap);
    const before = docSize();
    await replaceSelectionRaw(snap, html, r);
    clearMarks('pending');
    if (r.from !== null) setMark('changed', r.from, r.to + (docSize() - before));
  }
  async function insertAfter(snap, html) {
    const r = livePending(snap);
    let at = null;
    try { const $p = editor().state.doc.resolve(r.to); at = $p.after($p.depth); } catch (e) { at = null; }
    const before = docSize();
    await insertAfterRaw(snap, html, r);
    clearMarks('pending');
    if (at !== null) {
      const start = changeOpts() ? at - 1 : at;
      setMark('changed', start, start + (docSize() - before));
    }
  }
  async function replaceSelectionRaw(snap, html, r) {
    const ed = editor();
    const target = snap.info && toSelectionTarget(snap.info.target);
    const tracked = changeOpts();
    if (target && tracked) {
      await ed.doc.replace({ target, text: htmlToText(html) }, tracked);
      return;
    }
    if (target) {
      let deleted = false;
      try {
        await ed.doc.delete({ target, behavior: 'exact' });
        deleted = true;
        await ed.doc.insert({ target: { kind: 'selection', start: target.start, end: target.start }, value: html, type: 'html' });
        return;
      } catch (e) {
        console.warn('doc api replace', e);
        if (deleted) { try { await ed.doc.history.undo(); } catch (e2) { throw new Error('Seçim değiştirilemedi; Geri Al ile dönün.'); } }
      }
    }
    if (r.from !== null && ed.commands && ed.commands.insertContentAt) {
      ed.commands.insertContentAt({ from: r.from, to: r.to }, html);
      return;
    }
    throw new Error('Seçim değiştirilemedi.');
  }
  async function insertAfterRaw(snap, html, r) {
    const ed = editor();
    const t = snap.info && snap.info.target;
    const last = t && t.segments && t.segments[t.segments.length - 1];
    const tracked = changeOpts();
    if (last && tracked) {
      const at = { kind: 'text', blockId: last.blockId, offset: last.range.end };
      await ed.doc.insert({ target: { kind: 'selection', start: at, end: at }, value: '\n\n' + htmlToText(html), type: 'text' }, tracked);
      return;
    }
    if (last) {
      try {
        await ed.doc.insert({ target: { kind: 'block', nodeType: 'paragraph', nodeId: last.blockId }, placement: 'after', value: html, type: 'html' });
        return;
      } catch (e) { console.warn('doc api insert', e); }
    }
    if (r.to !== null && ed.commands && ed.commands.insertContentAt) {
      const $pos = ed.state.doc.resolve(r.to);
      const end = $pos.depth > 0 ? $pos.after($pos.depth) : r.to;
      ed.commands.insertContentAt(end, html);
      return;
    }
    throw new Error('Metin eklenemedi.');
  }
  function documentText() {
    const ed = editor();
    if (!ed) return '';
    try { const t = ed.doc.getText({}); if (typeof t === 'string') return t; } catch (e) { /* ignore */ }
    try { return ed.state.doc.textBetween(0, ed.state.doc.content.size, '\n\n', ' '); } catch (e) { return ''; }
  }

  // ------------------------------------------------------------------ AI
  async function loadAI() {
    try {
      const d = await api('/api/ai/info');
      st.catalog = d.catalog;
      st.backend = d.backend;
      const c = d.catalog;
      opt('#action', c.actions.filter((a) => a.mode !== 'chat' || c.chat_prompts[a.key]), 'rewrite_balanced');
      opt('#auditAction', c.audit);
      opt('#standard', c.standards);
      opt('#language', c.languages, 'Türkçe');
      opt('#targetLang', c.languages, 'English');
      opt('#tone', c.tones); opt('#audience', c.audiences); opt('#length', c.lengths);
      const s = $('#aiState');
      s.className = 'ai-state' + (d.backend ? '' : ' err');
      s.textContent = d.backend === 'panel' ? 'AGFO Panel' : d.backend === 'aim' ? 'AI Manager: ' + d.url.replace(/^https:\/\//, '') : 'AI bağlantısı yok (⚙ Ayarlar)';
      $('#tabVoice').hidden = !d.aim;
      $('#modelRow').hidden = d.backend !== 'panel';
      if (d.backend === 'panel') loadModels(false);
    } catch (e) { $('#aiState').textContent = e.message; }
  }
  async function loadModels(refresh) {
    try {
      const r = await api('/api/ai/models' + (refresh ? '?refresh=1' : ''));
      const el = $('#model');
      el.innerHTML = '';
      r.models.forEach((m) => {
        const o = document.createElement('option');
        o.value = m.id;
        o.textContent = m.id.replace('|', ' · ');
        el.appendChild(o);
      });
      if (!r.models.some((m) => m.id === r.model)) {
        const o = document.createElement('option'); o.value = r.model; o.textContent = r.model.replace('|', ' · '); el.prepend(o);
      }
      el.value = r.model;
    } catch (e) { $('#aiState').textContent = e.message; $('#aiState').className = 'ai-state err'; }
  }
  $('#model').addEventListener('change', async () => {
    try { await api('/api/settings', { json: { panel_model: $('#model').value } }); status('Model: ' + $('#model').value.replace('|', ' · ')); }
    catch (e) { status(e.message, true); }
  });
  function modelField() { return st.backend === 'panel' && $('#model').value ? { model: $('#model').value } : {}; }
  $('#btnAI').addEventListener('click', () => {
    const p = $('#ai');
    p.hidden = !p.hidden;
    $('#btnAI').classList.toggle('on', !p.hidden);
    if (!p.hidden && window.innerWidth < 1700) $('#files').classList.add('closed');
  });
  $$('.tabs button').forEach((b) => b.addEventListener('click', () => {
    $$('.tabs button').forEach((x) => x.classList.toggle('on', x === b));
    $$('.tab').forEach((t) => { t.hidden = t.dataset.pane !== b.dataset.tab; });
    $('#aiResult').hidden = true;
    clearMarks('pending');
  }));

  function showResult(res) {
    st.lastResult = res;
    $('#resBody').innerHTML = res.html;
    const src = res.snap && res.mode !== 'chat' ? res.snap.text.replace(/\s+/g, ' ').trim() : '';
    $('#resSrc').hidden = !src;
    $('#resSrc').classList.toggle('append', res.mode === 'append');
    $('#resSrc').textContent = src.length > 180 ? src.slice(0, 180) + '…' : src;
    if (src) { const m = marks.list.find((x) => x.kind === 'pending'); if (m) scrollToPos(m.from); }
    $('#resModel').textContent = [res.provider, res.model].filter(Boolean).join(' · ');
    $('#resApply').hidden = res.mode === 'append' || res.mode === 'chat';
    $('#resInsert').textContent = res.mode === 'append' ? 'Ekle' : 'Altına ekle';
    $('#resInsert').hidden = res.mode === 'chat' && !res.html;
    $('#aiResult').hidden = false;
    $('#aiResult').scrollIntoView({ block: 'nearest' });
  }
  async function runTransform(body, btn) {
    const snap = await selection();
    if (!snap) { status('Önce belgede metin seçin.', true); return; }
    setMark('pending', snap.from, snap.to, true);
    $('#aiResult').hidden = true;
    busy(true, btn);
    status('AI çalışıyor…');
    try {
      const r = await api('/api/ai/transform', { json: Object.assign({ text: snap.text }, body, modelField()) });
      const html = sanitize(r.html || textToHtml(r.text));
      showResult({ html, text: r.text, mode: r.mode, provider: r.provider, model: r.model, snap });
      status('AI sonucu hazır');
      return r;
    } catch (e) { status(e.message, true); clearMarks('pending'); }
    finally { busy(false, btn); }
  }
  async function runChatAction(key, btn) {
    const snap = await selection();
    const text = snap ? snap.text : documentText();
    if (!text.trim()) { status('Belge boş.', true); return; }
    const prompt = (st.catalog.chat_prompts[key] || '').replace('{language}', $('#language').value);
    busy(true, btn);
    status('AI çalışıyor…');
    try {
      const r = await api('/api/ai/chat', { json: Object.assign({ messages: [{ role: 'user', content: prompt }], document: text }, modelField()) });
      showResult({ html: sanitize(textToHtml(r.text)), text: r.text, mode: 'chat', provider: r.provider, model: r.model, snap });
      status('AI sonucu hazır');
    } catch (e) { status(e.message, true); }
    finally { busy(false, btn); }
  }
  $('#runContent').addEventListener('click', (e) => {
    const key = $('#action').value;
    const a = st.catalog && st.catalog.actions.find((x) => x.key === key);
    if (a && a.mode === 'chat') return runChatAction(key, e.currentTarget);
    runTransform({ action: key, language: $('#language').value, tone: $('#tone').value, audience: $('#audience').value,
      length: $('#length').value, extra: $('#extra').value }, e.currentTarget);
  });
  $('#runAudit').addEventListener('click', (e) => {
    runTransform({ action: $('#auditAction').value, standard: $('#standard').value, clause: $('#clause').value,
      extra: $('#auditExtra').value, language: $('#language').value }, e.currentTarget);
  });
  async function translate(btn, below) {
    const r = await runTransform({ action: 'custom', translate: true, language: $('#targetLang').value, extra: $('#trExtra').value }, btn);
    if (r && below) $('#resInsert').click();
  }
  $('#runTranslate').addEventListener('click', (e) => translate(e.currentTarget, false));
  $('#runTranslateBelow').addEventListener('click', (e) => translate(e.currentTarget, true));

  $('#resApply').addEventListener('click', async () => {
    const r = st.lastResult;
    if (!r || !r.snap) return;
    try { await replaceSelection(r.snap, r.html); $('#aiResult').hidden = true; st.snap = null; markDirty(true); status('Uygulandı'); }
    catch (e) { status(e.message, true); }
  });
  $('#resInsert').addEventListener('click', async () => {
    const r = st.lastResult;
    if (!r) return;
    const snap = r.snap || (await selection());
    if (!snap) { status('Eklenecek yeri seçin.', true); return; }
    try { await insertAfter(snap, r.html); $('#aiResult').hidden = true; markDirty(true); status('Eklendi'); }
    catch (e) { status(e.message, true); }
  });
  $('#resCopy').addEventListener('click', async () => {
    const r = st.lastResult;
    if (!r) return;
    try {
      const text = r.text || $('#resBody').innerText;
      if (window.ClipboardItem) {
        await navigator.clipboard.write([new ClipboardItem({ 'text/html': new Blob([r.html], { type: 'text/html' }), 'text/plain': new Blob([text], { type: 'text/plain' }) })]);
      } else { await navigator.clipboard.writeText(text); }
      status('Kopyalandı');
    } catch (e) { status('Kopyalanamadı', true); }
  });
  $('#resClose').addEventListener('click', () => { $('#aiResult').hidden = true; clearMarks('pending'); });
  $('#resSrc').addEventListener('click', () => { const m = marks.list.find((x) => x.kind === 'pending'); if (m) scrollToPos(m.from); });

  // chat
  function renderChat() {
    const log = $('#chatLog');
    log.innerHTML = '';
    st.chat.forEach((m) => {
      const d = document.createElement('div');
      d.className = 'm ' + m.role;
      d.textContent = m.content;
      if (m.role === 'assistant') {
        const b = document.createElement('button');
        b.className = 'ins'; b.textContent = 'Belgeye ekle';
        b.onclick = async () => {
          const snap = await selection();
          if (!snap) { status('Eklenecek yeri seçin.', true); return; }
          try { await insertAfter(snap, textToHtml(m.content)); markDirty(true); status('Eklendi'); } catch (e) { status(e.message, true); }
        };
        d.appendChild(document.createElement('br'));
        d.appendChild(b);
      }
      log.appendChild(d);
    });
    log.scrollTop = log.scrollHeight;
  }
  $('#chatSend').addEventListener('click', async (e) => {
    const text = $('#chatInput').value.trim();
    if (!text) return;
    st.chat.push({ role: 'user', content: text });
    $('#chatInput').value = '';
    renderChat();
    const btn = e.currentTarget;
    busy(true, btn);
    try {
      const r = await api('/api/ai/chat', { json: Object.assign({ messages: st.chat.map((m) => ({ role: m.role, content: m.content })),
        document: $('#chatDoc').checked ? documentText() : '' }, modelField()) });
      st.chat.push({ role: 'assistant', content: r.text });
      renderChat();
      status([r.provider, r.model].filter(Boolean).join(' · '));
    } catch (err) { status(err.message, true); st.chat.pop(); renderChat(); $('#chatInput').value = text; }
    finally { busy(false, btn); }
  });
  $('#chatInput').addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) $('#chatSend').click(); });
  $('#chatClear').addEventListener('click', () => { st.chat = []; renderChat(); });

  // voice
  $('#runSpeech').addEventListener('click', async (e) => {
    const snap = await selection();
    const text = snap ? snap.text : '';
    if (!text) { status('Önce belgede metin seçin.', true); return; }
    const btn = e.currentTarget;
    busy(true, btn);
    status('Ses hazırlanıyor…');
    try {
      const r = await api('/api/ai/speech', { json: { text, speed: parseFloat($('#speed').value), reading_script: $('#readingScript').checked } });
      const bin = atob(r.audio_base64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const url = URL.createObjectURL(new Blob([bytes], { type: 'audio/mpeg' }));
      const p = $('#player');
      if (p.src) URL.revokeObjectURL(p.src);
      p.src = url; p.hidden = false; p.play().catch(() => {});
      $('#audioDl').href = url; $('#audioDl').hidden = false;
      status('Ses hazır');
    } catch (err) { status(err.message, true); }
    finally { busy(false, btn); }
  });

  // ------------------------------------------------------------------ settings
  $('#btnSettings').addEventListener('click', async () => {
    $('#setMsg').textContent = ''; $('#setMsg').className = 'msg';
    try {
      const s = await api('/api/settings');
      const ai = await api('/api/ai/info');
      $('#setUser').value = s.user_name || '';
      $('#setAimUrl').value = s.aim_url || '';
      $('#setPanelUrl').value = s.panel_url || '';
      $('#setPanelKey').value = '';
      $('#setPanelKey').placeholder = ai.panel.key_tail ? '…' + ai.panel.key_tail : 'agfoap.…';
      $('#setPanelClear').checked = false;
      $('#setAimKey').value = '';
      $('#setAimKey').placeholder = ai.aim ? '…' + ai.key_tail + (ai.source === 'firewall-ai' ? ' (Firewall AI)' : '') : 'agfoed.…';
      $('#setAimClear').checked = false;
      $('#setIps').value = (s.allow_ips || []).join(', ');
      $('#setOld').value = ''; $('#setNew').value = '';
      $('#dlgSettings').showModal();
    } catch (e) { status(e.message, true); }
  });
  $('#setCancel').addEventListener('click', () => $('#dlgSettings').close());
  $('#settingsForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = { user_name: $('#setUser').value, aim_url: $('#setAimUrl').value, panel_url: $('#setPanelUrl').value,
      allow_ips: $('#setIps').value.split(/[\s,]+/).filter(Boolean) };
    if ($('#setAimKey').value.trim()) body.aim_key = $('#setAimKey').value.trim();
    if ($('#setAimClear').checked) body.aim_key_clear = true;
    if ($('#setPanelKey').value.trim()) body.panel_key = $('#setPanelKey').value.trim();
    if ($('#setPanelClear').checked) body.panel_key_clear = true;
    if ($('#setNew').value) { body.new_password = $('#setNew').value; body.old_password = $('#setOld').value; }
    try {
      await api('/api/settings', { json: body });
      st.user = body.user_name || 'AGFO';
      $('#dlgSettings').close();
      status('Ayarlar kaydedildi');
      loadAI();
    } catch (err) { $('#setMsg').textContent = err.message; $('#setMsg').className = 'msg err'; }
  });

  // ------------------------------------------------------------------ start
  api('/api/ping').then((d) => (d.auth ? showApp() : showLogin())).catch(() => showLogin());
})();
