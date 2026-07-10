/* wordbank.js — 教材頁「選詞 → 加入生詞本」小組件。
   用在 StJames 互動學習版 / learn 課頁：學生選中任意詞（泰/梵/英/中皆可）→ 浮出
   「＋ 收生詞」→ 存入與閱讀器共享的 SRS 生詞本（localStorage srsv1.bank，登錄後自動
   跨設備同步；在 /static/reader/srs.html 複習、導出 Anki）。學生可手填中文釋義/筆記。
   依賴 /static/reader/srs-core.js（本檔自動加載，加載時不跑網絡、不依賴 FSRS）。 */
(function () {
  "use strict";
  if (window.__wbInit) return;
  window.__wbInit = true;

  var SRS_SRC = "/static/reader/srs-core.js";
  var BANK_URL = "/static/reader/srs.html";

  function ensureSRS(cb) {
    if (window.SRS) return cb();
    var s = document.createElement("script");
    s.src = SRS_SRC;
    s.onload = function () { if (window.SRS) cb(); };
    s.onerror = function () {};   // 無法加載則靜默禁用，不干擾頁面
    document.head.appendChild(s);
  }

  /* ---- 語言（跟隨頁面 body[data-lang] / <html lang>），默認中文 ---- */
  function lang() {
    var b = (document.body && document.body.dataset && document.body.dataset.lang) || "";
    var v = (b || document.documentElement.lang || "").toLowerCase();
    if (v.indexOf("zh") === 0) return "zh";
    if (v.indexOf("th") === 0) return "th";
    if (v === "en") return "en";
    return "zh";
  }
  var T = {
    add:    { zh: "＋ 收生詞", en: "＋ Save word", th: "＋ เก็บคำ" },
    save:   { zh: "存入生詞本", en: "Save to word bank", th: "บันทึกลงคลังคำ" },
    cancel: { zh: "取消", en: "Cancel", th: "ยกเลิก" },
    noteph: { zh: "中文意思／筆記（可留空）", en: "meaning / note (optional)", th: "ความหมาย/บันทึก (ไม่บังคับ)" },
    added:  { zh: "✓ 已加入生詞本", en: "✓ Saved", th: "✓ เก็บแล้ว" },
    dup:    { zh: "已在生詞本中", en: "Already in bank", th: "มีอยู่แล้ว" },
    bank:   { zh: "生詞本", en: "Word bank", th: "คลังคำ" },
    ctx:    { zh: "例句", en: "context", th: "ประโยค" },
    word:   { zh: "生詞", en: "word", th: "คำ" }
  };
  function t(k) { return T[k][lang()] || T[k].en; }

  /* ---- 取選區所在的句子/塊上下文 ---- */
  function contextOf(range) {
    var node = range.commonAncestorContainer;
    if (node.nodeType === 3) node = node.parentNode;
    var block = node.closest
      ? node.closest("p,li,td,th,blockquote,figcaption,h1,h2,h3,h4,div,section,article")
      : null;
    var txt = (block ? block.textContent : (node.textContent || "")).replace(/\s+/g, " ").trim();
    return txt.slice(0, 300);
  }
  function source() {
    var ttl = (document.title || "").split(/[·|]/)[0].trim();
    return (ttl || document.title || "").slice(0, 80);
  }

  /* ---- 樣式（自包含，適配兩套頁面配色）---- */
  var css =
    "#wb-pill{position:absolute;z-index:99998;transform:translate(-50%,-115%);background:#7a5230;color:#fff;" +
    "border:0;border-radius:999px;padding:.3rem .7rem;font-size:.82rem;font-weight:600;cursor:pointer;" +
    "box-shadow:0 3px 12px rgba(0,0,0,.28);white-space:nowrap;font-family:system-ui,-apple-system,'Noto Sans',sans-serif;display:none}" +
    "#wb-pill:hover{background:#8a5f38}" +
    "#wb-pop{position:absolute;z-index:99999;transform:translate(-50%,10px);width:min(340px,86vw);background:#fffdf7;" +
    "border:1px solid #e3d5b8;border-radius:12px;box-shadow:0 8px 30px rgba(60,40,20,.28);padding:.8rem .9rem;" +
    "font-family:system-ui,-apple-system,'Noto Sans','Noto Sans Thai',sans-serif;color:#2c2620;display:none}" +
    "#wb-pop .wbw{font-size:1.15rem;font-weight:700;color:#7a5230;word-break:break-word;line-height:1.3}" +
    "#wb-pop .wbc{font-size:.78rem;color:#8a8175;margin:.35rem 0 .5rem;max-height:4.2em;overflow:auto;line-height:1.5}" +
    "#wb-pop textarea{width:100%;box-sizing:border-box;border:1px solid #e3d5b8;border-radius:8px;padding:.4rem .55rem;" +
    "font-size:.9rem;font-family:inherit;resize:vertical;min-height:2.4em;background:#fff;color:#2c2620}" +
    "#wb-pop .wbrow{display:flex;gap:.5rem;margin-top:.6rem}" +
    "#wb-pop button{flex:1;border-radius:8px;padding:.42rem .5rem;font-size:.86rem;cursor:pointer;font-family:inherit;border:1px solid #cdbf9c;background:#fff;color:#5c4326}" +
    "#wb-pop button.wbsave{background:#7a5230;border-color:#7a5230;color:#fff;font-weight:600}" +
    "#wb-pop button.wbsave:hover{background:#8a5f38}" +
    "#wb-pop .wbok{color:#0F6E56;font-size:.86rem;text-align:center;padding:.2rem 0}" +
    "#wb-fab{position:fixed;right:14px;bottom:14px;z-index:99997;background:#7a5230;color:#fff;text-decoration:none;" +
    "border-radius:999px;padding:.5rem .9rem;font-size:.84rem;font-weight:600;box-shadow:0 3px 14px rgba(0,0,0,.28);" +
    "font-family:system-ui,-apple-system,'Noto Sans',sans-serif;display:inline-flex;align-items:center;gap:.35rem}" +
    "#wb-fab:hover{background:#8a5f38}" +
    "#wb-fab .wbn{background:#fff;color:#7a5230;border-radius:999px;padding:0 .45rem;font-size:.76rem;font-weight:700;min-width:1.4em;text-align:center}";

  function el(tag, attrs) {
    var e = document.createElement(tag);
    if (attrs) for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }

  function init() {
    var style = el("style"); style.textContent = css; document.head.appendChild(style);

    var pill = el("button", { id: "wb-pill", type: "button" });
    pill.textContent = t("add");
    var pop = el("div", { id: "wb-pop" });
    var fab = el("a", { id: "wb-fab", href: BANK_URL });
    fab.innerHTML = "📖 <span class='wbl'></span> <span class='wbn'></span>";
    document.body.appendChild(pill);
    document.body.appendChild(pop);
    document.body.appendChild(fab);

    function refreshFab() {
      fab.querySelector(".wbl").textContent = t("bank");
      fab.querySelector(".wbn").textContent = window.SRS ? SRS.bank.count() : 0;
    }
    refreshFab();

    var lastSel = null;   // {word, ctx, x, y}

    function hidePill() { pill.style.display = "none"; }
    function hidePop() { pop.style.display = "none"; }

    function onSelect() {
      var sel = window.getSelection && window.getSelection();
      if (!sel || sel.isCollapsed || !sel.rangeCount) { hidePill(); return; }
      var word = sel.toString().replace(/\s+/g, " ").trim();
      if (!word || word.length > 80) { hidePill(); return; }
      var range = sel.getRangeAt(0);
      // 選區落在組件自身內則忽略
      var anc = range.commonAncestorContainer;
      anc = anc.nodeType === 3 ? anc.parentNode : anc;
      if (anc.closest && anc.closest("#wb-pop,#wb-pill,#wb-fab")) return;
      var rect = range.getBoundingClientRect();
      if (!rect || (!rect.width && !rect.height)) { hidePill(); return; }
      var nearTop = rect.top < 48;   // 選區貼近視口頂部 → 浮條翻到下方，免得頂出視口
      lastSel = {
        word: word,
        ctx: contextOf(range),
        x: window.scrollX + rect.left + rect.width / 2,
        pillY: window.scrollY + (nearTop ? rect.bottom : rect.top),
        below: nearTop,
        popY: window.scrollY + rect.bottom + 8   // 彈框一律在選區下方
      };
      pill.textContent = t("add");
      pill.style.left = lastSel.x + "px";
      pill.style.top = lastSel.pillY + "px";
      pill.style.transform = nearTop ? "translate(-50%,8px)" : "translate(-50%,-115%)";
      pill.style.display = "block";
      hidePop();
    }

    function openPop() {
      if (!lastSel) return;
      pop.innerHTML =
        "<div class='wbw'></div><div class='wbc'></div>" +
        "<textarea rows='2'></textarea>" +
        "<div class='wbrow'><button type='button' class='wbcancel'></button>" +
        "<button type='button' class='wbsave'></button></div>";
      pop.querySelector(".wbw").textContent = lastSel.word;
      pop.querySelector(".wbc").textContent = lastSel.ctx;
      var ta = pop.querySelector("textarea");
      ta.placeholder = t("noteph");
      pop.querySelector(".wbcancel").textContent = t("cancel");
      pop.querySelector(".wbsave").textContent = t("save");
      pop.style.left = lastSel.x + "px";
      pop.style.top = lastSel.popY + "px";
      pop.style.display = "block";
      hidePill();
      setTimeout(function () { ta.focus(); }, 30);

      pop.querySelector(".wbcancel").onclick = function (e) { e.stopPropagation(); hidePop(); };
      pop.querySelector(".wbsave").onclick = function (e) {
        e.stopPropagation();
        var note = ta.value.trim();
        var ok = window.SRS && SRS.bank.add({
          lemma: lastSel.word, form: lastSel.word, morph: "",
          text: source(), sent: 0, ctx: lastSel.ctx,
          gloss: note, dict: "note"
        });
        pop.innerHTML = "<div class='wbok'>" + (ok ? t("added") : t("dup")) + "</div>";
        refreshFab();
        setTimeout(hidePop, 1100);
      };
    }

    pill.addEventListener("mousedown", function (e) { e.preventDefault(); e.stopPropagation(); });
    pill.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); openPop(); });
    pop.addEventListener("mousedown", function (e) { e.stopPropagation(); });
    pop.addEventListener("click", function (e) { e.stopPropagation(); });

    document.addEventListener("mouseup", function () { setTimeout(onSelect, 10); });
    document.addEventListener("touchend", function () { setTimeout(onSelect, 60); });
    document.addEventListener("mousedown", function (e) {
      if (e.target.closest && e.target.closest("#wb-pill,#wb-pop,#wb-fab")) return;
      hidePop();
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") { hidePop(); hidePill(); } });
    window.addEventListener("scroll", hidePill, { passive: true });
    // 跨頁面同步後刷新計數
    window.addEventListener("focus", refreshFab);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { ensureSRS(init); });
  } else {
    ensureSRS(init);
  }
})();
