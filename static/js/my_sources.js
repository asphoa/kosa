/* 260806c CP6-1：「我的內容」頁第四塊——用戶個人上傳文庫的列表/上傳/改名/刪除。
   純 vanilla，跟站上其它靜態 JS（feedback.js）同一套慣例：IIFE、document.documentElement.lang
   取語言、window.fetch 已由 csrf.js 全站打補丁自動帶 X-CSRF-Token，這裡不用另外處理。
   上傳走 XMLHttpRequest（不是 fetch）——只有 XHR 有 upload.onprogress，拖放上傳框
   要看得到真實進度條就得用它，fetch 目前瀏覽器支援還不到那一步。 */
(function () {
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  }); }
  var LANG = (document.documentElement.lang || 'zh').slice(0, 2);
  if (LANG !== 'zh' && LANG !== 'en' && LANG !== 'th') LANG = 'zh';

  var T = {
    usage: { zh: function (u, l) { return '已用 ' + u + ' / ' + l; }, en: function (u, l) { return u + ' / ' + l + ' used'; }, th: function (u, l) { return 'ใช้ไป ' + u + ' / ' + l; } },
    dropLimit: { zh: function (n) { return '單檔上限 ' + n; }, en: function (n) { return 'Max ' + n + ' per file'; }, th: function (n) { return 'สูงสุด ' + n + ' ต่อไฟล์'; } },
    rename: { zh: '改名', en: 'Rename', th: 'เปลี่ยนชื่อ' },
    preview: { zh: '預覽', en: 'Preview', th: 'ดูตัวอย่าง' },
    download: { zh: '下載', en: 'Download', th: 'ดาวน์โหลด' },
    del: { zh: '刪除', en: 'Delete', th: 'ลบ' },
    delConfirm: { zh: '確定刪除這份文獻？已引用它的舊討論串日後重載時會顯示「來源已由用戶刪除」，討論本身不受影響。',
      en: 'Delete this source? Old discussion threads that reference it will show "source deleted by user" when reloaded — the discussions themselves are unaffected.',
      th: 'ลบเอกสารนี้? กระทู้เก่าที่อ้างอิงจะแสดง "ผู้ใช้ลบแหล่งที่มาแล้ว" เมื่อโหลดใหม่' },
    renamePrompt: { zh: '新標題：', en: 'New title:', th: 'ชื่อใหม่:' },
    statusReady: { zh: '就緒', en: 'Ready', th: 'พร้อม' },
    statusFailed: { zh: '失敗', en: 'Failed', th: 'ล้มเหลว' },
    tokLabel: { zh: function (n) { return '約 ' + n + ' token'; }, en: function (n) { return '~' + n + ' tok'; }, th: function (n) { return '~' + n + ' tok'; } },
    uploadErr: { zh: '上傳失敗', en: 'Upload failed', th: 'อัปโหลดไม่สำเร็จ' },
    docUnsupported: { zh: '不支援 .doc（舊版 Word），請另存為 .docx 後重傳',
      en: '.doc (old Word format) isn\'t supported — save as .docx and re-upload',
      th: 'ไม่รองรับ .doc กรุณาบันทึกเป็น .docx แล้วอัปโหลดใหม่' },
  };
  function tr(k) { var e = T[k]; return e ? (e[LANG] || e.zh) : k; }
  function trf(k) { var e = T[k]; var fn = e && (e[LANG] || e.zh); return typeof fn === 'function' ? fn : function () { return ''; }; }

  function fmtBytes(n) {
    if (n >= 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
    return n + ' B';
  }
  function fmtDate(iso) {
    try { return new Date(iso).toLocaleDateString(); } catch (e) { return iso || ''; }
  }

  var usageEl = document.getElementById('srcUsage');
  var dropzone = document.getElementById('srcDropzone');
  var dropLimit = document.getElementById('srcDropLimit');
  var fileInput = document.getElementById('srcFileInput');
  var progressWrap = document.getElementById('srcUploadProgress');
  var progressFill = document.getElementById('srcUploadBarFill');
  var progressPct = document.getElementById('srcUploadPct');
  var uploadErr = document.getElementById('srcUploadErr');
  var table = document.getElementById('srcTable');
  var tbody = document.getElementById('srcTableBody');
  var emptyEl = document.getElementById('srcEmpty');
  if (!usageEl) return; // 頁面沒有這個塊（理論上不會，防呆）

  var QUOTA_LIMIT = 100 * 1024 * 1024; // 後端權威值另外從 /api/sources 回傳帶回來，這只是首繪前的暫估
  var MAX_FILE = 25 * 1024 * 1024;
  dropLimit.textContent = trf('dropLimit')(fmtBytes(MAX_FILE));

  function renderUsage(used, limit) {
    QUOTA_LIMIT = limit;
    var pct = limit ? Math.min(100, (used / limit) * 100) : 0;
    usageEl.innerHTML =
      '<div class="src-usage-label">' + esc(trf('usage')(fmtBytes(used), fmtBytes(limit))) + '</div>' +
      '<div class="src-usage-bar"><div style="width:' + pct.toFixed(1) + '%"></div></div>';
  }

  function rowHTML(s) {
    var typeLabel = (s.kind || '').toUpperCase();
    var statusBadge = s.status === 'failed'
      ? '<span class="src-badge src-badge-err">' + esc(tr('statusFailed')) + '</span>' : '';
    var tokNote = s.est_tokens ? '<div class="src-tok">' + esc(trf('tokLabel')(s.est_tokens.toLocaleString())) + '</div>' : '';
    return '<tr data-id="' + s.id + '">' +
      '<td><div class="src-title">' + esc(s.title) + '</div>' + tokNote + statusBadge + '</td>' +
      '<td>' + esc(typeLabel) + '</td>' +
      '<td>' + esc(fmtBytes((s.bytes_original || 0) + (s.bytes_extracted || 0))) + '</td>' +
      '<td>' + esc(fmtDate(s.created_at)) + '</td>' +
      '<td class="src-actions">' +
        '<button type="button" class="btn-xs" data-act="rename">' + esc(tr('rename')) + '</button>' +
        '<button type="button" class="btn-xs" data-act="preview">' + esc(tr('preview')) + '</button>' +
        '<button type="button" class="btn-xs" data-act="download">' + esc(tr('download')) + '</button>' +
        '<button type="button" class="btn-xs danger" data-act="del">' + esc(tr('del')) + '</button>' +
      '</td></tr>';
  }

  function loadSources() {
    fetch('/api/sources', { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        renderUsage(d.quota_used || 0, d.quota_limit || QUOTA_LIMIT);
        var rows = d.sources || [];
        if (!rows.length) {
          table.style.display = 'none'; emptyEl.style.display = 'block'; return;
        }
        emptyEl.style.display = 'none'; table.style.display = 'table';
        tbody.innerHTML = rows.map(rowHTML).join('');
      }).catch(function () {});
  }

  function csrfToken() {
    var m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function doUpload(file) {
    uploadErr.style.display = 'none';
    var ext = (file.name.split('.').pop() || '').toLowerCase();
    if (ext === 'doc') {
      uploadErr.textContent = tr('docUnsupported'); uploadErr.style.display = 'block'; return;
    }
    var fd = new FormData();
    fd.append('file', file);
    var xhr = new XMLHttpRequest();
    progressWrap.style.display = 'flex'; progressFill.style.width = '0%'; progressPct.textContent = '0%';
    xhr.upload.onprogress = function (e) {
      if (!e.lengthComputable) return;
      var pct = Math.round((e.loaded / e.total) * 100);
      progressFill.style.width = pct + '%'; progressPct.textContent = pct + '%';
    };
    xhr.onload = function () {
      progressWrap.style.display = 'none';
      var data; try { data = JSON.parse(xhr.responseText); } catch (e) { data = {}; }
      if (xhr.status >= 200 && xhr.status < 300 && data.ok) {
        loadSources();
      } else {
        uploadErr.textContent = data.message || data.error || tr('uploadErr');
        uploadErr.style.display = 'block';
      }
    };
    xhr.onerror = function () {
      progressWrap.style.display = 'none';
      uploadErr.textContent = tr('uploadErr'); uploadErr.style.display = 'block';
    };
    xhr.open('POST', '/api/sources');
    // 260806c CP6-1：csrf.js 只補丁 window.fetch（見該檔頂部註解），這裡走
    // XMLHttpRequest（要拿 upload.onprogress 才能有真實進度條，fetch 現階段
    // 瀏覽器支援還做不到）不會被自動補上 token，得手動帶——否則每次上傳都會被
    // app/csrf.py 的全站 before_request 擋成一個非 JSON 的 400 錯誤頁。
    var tok = csrfToken();
    if (tok) xhr.setRequestHeader('X-CSRF-Token', tok);
    xhr.send(fd);
  }

  dropzone.addEventListener('click', function () { fileInput.click(); });
  dropzone.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') fileInput.click(); });
  fileInput.addEventListener('change', function () {
    if (fileInput.files && fileInput.files[0]) doUpload(fileInput.files[0]);
    fileInput.value = '';
  });
  ['dragover', 'dragenter'].forEach(function (ev) {
    dropzone.addEventListener(ev, function (e) { e.preventDefault(); dropzone.classList.add('drag'); });
  });
  ['dragleave', 'dragend'].forEach(function (ev) {
    dropzone.addEventListener(ev, function () { dropzone.classList.remove('drag'); });
  });
  dropzone.addEventListener('drop', function (e) {
    e.preventDefault(); dropzone.classList.remove('drag');
    var f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) doUpload(f);
  });

  tbody.addEventListener('click', function (e) {
    var btn = e.target.closest('button[data-act]'); if (!btn) return;
    var tr_ = btn.closest('tr'); var id = tr_.dataset.id; var act = btn.dataset.act;
    if (act === 'rename') {
      var cur = tr_.querySelector('.src-title').textContent;
      var name = prompt(tr('renamePrompt'), cur);
      if (name == null || !name.trim() || name.trim() === cur) return;
      fetch('/api/sources/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: name.trim() }) })
        .then(function () { loadSources(); });
    } else if (act === 'preview') {
      fetch('/api/sources/' + id + '/text?s=0&n=2000', { headers: { Accept: 'application/json' } })
        .then(function (r) { return r.json(); })
        .then(function (d) { alert((d.text || '').slice(0, 2000) || '(empty)'); });
    } else if (act === 'download') {
      window.open('/api/sources/' + id + '/file', '_blank');
    } else if (act === 'del') {
      if (!confirm(tr('delConfirm'))) return;
      fetch('/api/sources/' + id, { method: 'DELETE' }).then(function () { loadSources(); });
    }
  });

  loadSources();
})();
