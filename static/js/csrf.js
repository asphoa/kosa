/* CSRF token 自動附加（2026-08-04）。
 *
 * 給 window.fetch 打一層補丁：本站的非安全請求（POST/PUT/PATCH/DELETE）
 * 自動帶上 X-CSRF-Token 請求頭，值取自服務端鏡像過來的 csrf_token cookie。
 * 服務端的校驗邏輯與論證在 app/csrf.py，改這裏之前先讀那份。
 *
 * 為什麼是「補丁 window.fetch」而不是逐個改調用點：learn 板塊約 140 個靜態頁
 * 共用同一份 app.js，reader/drill/srs 三頁共用 srs-core.js，逐處改既不現實、
 * 又會被下次構建覆蓋。補丁一次，頁面上所有 fetch（含將來新加的）自動覆蓋。
 *
 * ⚠ 這份只管 fetch。HTML 表單的 token 是服務端渲染的隱藏欄（csrf_field()），
 * 不經過這裏——表單是最危險的那批操作（刪帳號、改密碼），它們的防護不該
 * 依賴 JS 跑得起來。
 *
 * ⚠ 只給同源請求加頭。給跨域請求加等於把自己的 token 送給對方，
 * 而且會平白觸發 CORS 預檢。
 */
(function () {
  if (typeof window === 'undefined' || !window.fetch || window.__csrfPatched) return;
  window.__csrfPatched = true;

  var SAFE = { GET: 1, HEAD: 1, OPTIONS: 1, TRACE: 1 };

  function token() {
    var m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function sameOrigin(url) {
    try {
      // 相對路徑（本站絕大多數調用）解析後自然是同源。
      return new URL(url, window.location.href).origin === window.location.origin;
    } catch (e) {
      return false;
    }
  }

  var origFetch = window.fetch;
  window.fetch = function (input, init) {
    init = init || {};
    var url = (typeof input === 'string') ? input : (input && input.url) || '';
    var method = (init.method || (input && input.method) || 'GET').toUpperCase();

    if (!SAFE[method] && sameOrigin(url)) {
      var tok = token();
      if (tok) {
        // Headers 可能是普通對象、Headers 實例或陣列，統一成 Headers 再塞。
        var h = new Headers(init.headers || (input && input.headers) || {});
        if (!h.has('X-CSRF-Token')) h.set('X-CSRF-Token', tok);
        init = Object.assign({}, init, { headers: h });
      }
    }
    return origFetch.call(this, input, init);
  };
})();
