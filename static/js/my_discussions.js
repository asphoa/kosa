/* 260813：「我的內容」頁第五塊——跨書 AI 討論串總覽。
   純 vanilla,跟 my_sources.js 同一套慣例：IIFE、document.documentElement.lang
   取語言、fetch 不帶 book/i 參數即回全站所有討論串(見 app/views_discuss.py
   api_discuss_threads()，未帶參數時走 discussions.list_all_threads()，本來就
   是為了這個總覽頁準備的，本次沒有動後端)。
   點一列會跳到 read.html?t=<book_id>&thread=<id>——那邊 loadText() 裡新加的
   thread 參數處理會呼叫 windowManager.openThread() 開出原本那扇浮動視窗
   (dLoadThread 本來就會自己從伺服器重新推導 book_id/scope，不受目前頁面
   載入的是哪本書影響，所以跨書連結安全)。 */
(function () {
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  }); }
  var LANG = (document.documentElement.lang || 'zh').slice(0, 2);
  if (LANG !== 'zh' && LANG !== 'en' && LANG !== 'th') LANG = 'zh';

  var T = {
    scopeBook: { zh: '整書', en: 'whole book', th: 'ทั้งเล่ม' },
    scopeSet: { zh: '跨書', en: 'cross-text', th: 'ข้ามเล่ม' },
    scopeChapter: { zh: '章', en: 'chapter', th: 'บท' },
    verseN: { zh: function (n) { return '第 ' + n + ' 頌'; }, en: function (n) { return 'Verse ' + n; }, th: function (n) { return 'บทที่ ' + n; } },
    roundtable: { zh: '圓桌', en: 'roundtable', th: 'โต๊ะกลม' },
    loadErr: { zh: '載入失敗', en: 'Failed to load', th: 'โหลดไม่สำเร็จ' },
  };
  function tr(k) { var e = T[k]; return e ? (e[LANG] || e.zh) : k; }
  function trf(k) { var e = T[k]; var fn = e && (e[LANG] || e.zh); return typeof fn === 'function' ? fn : function () { return ''; }; }

  var listEl = document.getElementById('mdList');
  var emptyEl = document.getElementById('mdEmpty');
  if (!listEl) return;

  function fmtDate(unixSec) {
    try { return new Date(unixSec * 1000).toLocaleDateString(); } catch (e) { return ''; }
  }

  function scopeTag(t) {
    if (t.scope === 'book') return tr('scopeBook');
    if (t.scope === 'set') return tr('scopeSet');
    if (t.scope === 'chapter') return tr('scopeChapter') + (t.scope_label ? ' ' + t.scope_label : '');
    return '';
  }

  function rowHTML(t) {
    var isScope = t.scope && t.scope !== 'verse';
    var title = isScope ? (t.scope_label || t.title || t.book_id)
                         : trf('verseN')(t.sent_i != null ? (t.sent_i + 1) : '?');
    var tag = scopeTag(t);
    var badge = t.roundtable ? ' · ' + tr('roundtable') : '';
    var meta = (tag || badge) ? '<span class="md-scope">' + esc(tag) + esc(badge) + '</span>' : '';
    var href = '/static/reader/read.html?t=' + encodeURIComponent(t.book_id) + '&thread=' + t.id;
    return '<a class="md-row" href="' + esc(href) + '">' +
      '<span class="md-title">' + esc(title) + meta + '</span>' +
      '<span class="md-date">' + esc(fmtDate(t.updated_at)) + '</span></a>';
  }

  function render(threads) {
    if (!threads.length) { emptyEl.style.display = 'block'; listEl.innerHTML = ''; return; }
    emptyEl.style.display = 'none';
    // 按 book_id 分組，組的先後順序＝該書最近一次更新的討論串在整體
    // updated_at DESC 排序裡第一次出現的位置（伺服器本來就已按 updated_at
    // DESC 回傳，這裡不再重新排序，只是分組——最近有動靜的書自然排在最前）。
    var order = [];
    var byBook = {};
    threads.forEach(function (t) {
      if (!byBook[t.book_id]) { byBook[t.book_id] = []; order.push(t.book_id); }
      byBook[t.book_id].push(t);
    });
    var html = '';
    order.forEach(function (bookId) {
      html += '<div class="md-group"><div class="md-ghead">' + esc(bookId) + '</div>' +
        byBook[bookId].map(rowHTML).join('') + '</div>';
    });
    listEl.innerHTML = html;
  }

  fetch('/ai-demo/api/discuss/threads', { headers: { Accept: 'application/json' } })
    .then(function (r) { return r.json(); })
    .then(function (d) { render(d.threads || []); })
    .catch(function () { emptyEl.style.display = 'block'; emptyEl.textContent = tr('loadErr'); });
})();
