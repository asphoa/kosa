/* 260804d §2.2：全站浮動反饋膠囊。單例；外點收起不銷毀（草稿保留）；Esc 同外點。
   互動語言與 AI 討論面板同一套，不另發明。純 vanilla，跟站上其它靜態 JS 一致。 */
(function () {
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  }); }

  var LANG = (document.documentElement.lang || 'zh').slice(0, 2);
  var T = {
    title: { zh: '意見反饋', en: 'Feedback', th: 'ความคิดเห็น' },
    placeholder: { zh: '報告問題、提建議…', en: 'Report a problem, suggest something…', th: 'แจ้งปัญหาหรือข้อเสนอแนะ…' },
    pageNote: { zh: '將自動附上目前頁面', en: 'Will attach the current page automatically', th: 'จะแนบหน้าปัจจุบันให้อัตโนมัติ' },
    send: { zh: '送出', en: 'Send', th: 'ส่ง' },
    sent: { zh: '已送達，站方會在站內信回覆你', en: 'Sent — you’ll get a reply in your inbox', th: 'ส่งแล้ว จะได้รับคำตอบในกล่องข้อความ' },
    err: { zh: '送出失敗，請稍後再試', en: 'Failed to send, try again later', th: 'ส่งไม่สำเร็จ' },
    shotNote: { zh: '將自動附上目前畫面的近似截圖（非真實螢幕截圖，複雜排版偶爾會有落差）', en: 'Will attach an approximate screenshot of the current view (not a real screen capture — complex layouts may render slightly off)', th: 'จะแนบภาพหน้าจอโดยประมาณ (ไม่ใช่ภาพจริง 100%)' },
    shotOff: { zh: '不附截圖', en: "Don't attach screenshot", th: 'ไม่แนบภาพ' },
  };
  function tr(k) { return (T[k] && (T[k][LANG] || T[k].zh)) || ''; }

  var pill = document.createElement('div');
  pill.id = 'fbPill';
  pill.title = tr('title');
  pill.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"><path d="M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H8l-4 4V5a1 1 0 0 1 1-1z"/></svg><span id="fbDot" class="fbdot" style="display:none"></span>';
  document.body.appendChild(pill);

  var card = document.createElement('div');
  card.id = 'fbCard';
  card.style.display = 'none';
  card.innerHTML =
    '<div class="fbhead"><span>' + esc(tr('title')) + '</span><button type="button" id="fbClose" class="fbx">✕</button></div>' +
    '<textarea id="fbBody" rows="4" placeholder="' + esc(tr('placeholder')) + '"></textarea>' +
    '<input type="text" id="fbHp" name="hp_note" style="position:absolute;left:-9999px" tabindex="-1" autocomplete="off">' +
    '<div class="fbnote">' + esc(tr('pageNote')) + '</div>' +
    '<label class="fbshotrow"><input type="checkbox" id="fbShot" checked><span>' + esc(tr('shotNote')) + '</span></label>' +
    '<div id="fbStatus" class="fbstatus"></div>' +
    '<button type="button" id="fbSend" class="fbsend">' + esc(tr('send')) + '</button>';
  document.body.appendChild(card);

  // html2canvas 惰性載入(198KB,只在真的要用截圖時載,不拖慢一般頁面首次載入)。
  var H2C_URL = '/static/vendor/html2canvas.min.js';
  var h2cLoading = null;
  function loadHtml2Canvas() {
    if (window.html2canvas) return Promise.resolve();
    if (h2cLoading) return h2cLoading;
    h2cLoading = new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = H2C_URL;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
    return h2cLoading;
  }
  pill.addEventListener('mouseenter', function () { loadHtml2Canvas().catch(function () {}); });
  pill.addEventListener('touchstart', function () { loadHtml2Canvas().catch(function () {}); }, { passive: true });

  var style = document.createElement('style');
  style.textContent =
    '#fbPill{position:fixed;right:20px;bottom:80px;z-index:225;width:42px;height:42px;border-radius:50%;' +
    'background:#7a5230;color:#fff;display:flex;align-items:center;justify-content:center;cursor:pointer;' +
    'box-shadow:0 2px 10px rgba(122,82,48,.35);opacity:.45;transition:opacity .15s}' +
    '#fbPill:hover{opacity:1}' +
    '#fbPill .fbdot{position:absolute;top:0;right:0;width:8px;height:8px;border-radius:50%;background:#c8442b;border:1.5px solid #fff}' +
    '#fbCard{position:fixed;right:16px;bottom:130px;z-index:225;width:min(340px,92vw);background:#fff;' +
    'border:1px solid #e3dccd;border-radius:12px;box-shadow:0 8px 24px rgba(0,0,0,.18);padding:.8rem;font-family:inherit}' +
    '#fbCard .fbhead{display:flex;justify-content:space-between;align-items:center;font-size:.85rem;font-weight:600;margin-bottom:.5rem;color:#2b2722}' +
    '#fbCard .fbx{background:none;border:0;cursor:pointer;color:#8a8175;font-size:.9rem}' +
    '#fbCard textarea{width:100%;box-sizing:border-box;border:1px solid #e3dccd;border-radius:8px;padding:.5rem .6rem;' +
    'font-family:inherit;font-size:.85rem;resize:vertical;color:#2b2722;background:#faf7f0}' +
    '#fbCard textarea:focus{outline:0;border-color:#7a5230}' +
    '#fbCard .fbnote{font-size:.68rem;color:#8a8175;margin:.35rem 0}' +
    '#fbCard .fbshotrow{display:flex;align-items:flex-start;gap:.35rem;font-size:.68rem;color:#8a8175;margin:.35rem 0;cursor:pointer}' +
    '#fbCard .fbshotrow input{margin-top:.15rem;flex:none}' +
    '#fbCard .fbstatus{font-size:.75rem;margin:.2rem 0}' +
    '#fbCard .fbstatus.ok{color:#0F6E56}#fbCard .fbstatus.err{color:#c8442b}' +
    '#fbCard .fbsend{width:100%;background:#7a5230;color:#fff;border:0;border-radius:8px;padding:.45rem;cursor:pointer;font-size:.85rem}' +
    '#fbCard .fbsend:disabled{opacity:.5;cursor:default}' +
    '@media (max-width:640px){#fbCard{left:0;right:0;bottom:0;width:100%;border-radius:12px 12px 0 0}}';
  document.head.appendChild(style);

  var draftKey = 'kosa_fb_draft';
  function openCard() {
    card.style.display = 'block'; pill.style.display = 'none';
    var draft = sessionStorage.getItem(draftKey);
    if (draft) document.getElementById('fbBody').value = draft;
    document.getElementById('fbBody').focus();
  }
  function closeCard(destroy) {
    var body = document.getElementById('fbBody');
    if (destroy) { sessionStorage.removeItem(draftKey); body.value = ''; }
    card.style.display = 'none'; pill.style.display = 'flex';
  }
  pill.addEventListener('click', openCard);
  document.getElementById('fbClose').addEventListener('click', function () { closeCard(false); });
  document.addEventListener('click', function (e) {
    if (card.style.display !== 'block') return;
    if (card.contains(e.target) || pill.contains(e.target)) return;
    var body = document.getElementById('fbBody');
    if (body.value.trim()) sessionStorage.setItem(draftKey, body.value);
    closeCard(false);
    pill.querySelector('.fbdot') && (document.getElementById('fbDot').style.display = body.value.trim() ? 'block' : 'none');
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && card.style.display === 'block') closeCard(false);
  });

  // 近似截圖：html2canvas 畫整個 body，畫之前先把反饋卡片自己藏起來(不然截圖裡
  // 會出現反饋卡片本身)，畫完立刻復原。壓縮到 JPEG q=0.5、長邊限 1280px，
  // 失敗(複雜排版/跨源圖片偶爾會炸)就靜默放棄，不擋正常送出。
  function captureScreenshot() {
    return loadHtml2Canvas().then(function () {
      card.style.visibility = 'hidden';
      return window.html2canvas(document.body, { logging: false, useCORS: true, scale: 1 })
        .then(function (canvas) {
          card.style.visibility = '';
          var scale = Math.min(1, 1280 / canvas.width);
          var out = canvas;
          if (scale < 1) {
            out = document.createElement('canvas');
            out.width = canvas.width * scale; out.height = canvas.height * scale;
            out.getContext('2d').drawImage(canvas, 0, 0, out.width, out.height);
          }
          return out.toDataURL('image/jpeg', 0.5);
        }).catch(function () { card.style.visibility = ''; return null; });
    }).catch(function () { return null; });
  }

  document.getElementById('fbSend').addEventListener('click', function () {
    var body = document.getElementById('fbBody').value.trim();
    var statusEl = document.getElementById('fbStatus');
    if (!body) return;
    var btn = this; btn.disabled = true;
    var wantShot = document.getElementById('fbShot').checked;
    (wantShot ? captureScreenshot() : Promise.resolve(null)).then(function (screenshot) {
      return fetch('/api/feedback', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          body: body, page_path: location.pathname, page_title: document.title,
          hp_note: document.getElementById('fbHp').value,
          screenshot: screenshot || undefined,
        }),
      });
    }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (res.ok) {
          statusEl.textContent = tr('sent'); statusEl.className = 'fbstatus ok';
          setTimeout(function () { closeCard(true); statusEl.textContent = ''; }, 1400);
        } else {
          statusEl.textContent = res.d.error || tr('err'); statusEl.className = 'fbstatus err';
        }
      }).catch(function () {
        statusEl.textContent = tr('err'); statusEl.className = 'fbstatus err';
      }).finally(function () { btn.disabled = false; });
  });
})();
