/* ── CSRF token 自動附加（2026-08-04 加）──────────────────────────────
 * 與 static/js/csrf.js 同一段邏輯，內置在此是因為本檔被靜態頁直接引用、
 * 那些頁不經 Jinja 模板（base.html 那一行 <script src> 蓋不到它們），而
 * learn 板塊約 140 個靜態頁共用本檔，逐頁加 script 標籤既不現實也會被
 * 下次構建覆蓋。服務端校驗邏輯與完整論證見 app/csrf.py。
 * ⚠ 若本檔是構建產物、被重新生成，記得把這一段帶上——掉了的話該頁所有
 *   寫入型 fetch 會收到 400（fail closed，不會靜默失去防護）。
 * ────────────────────────────────────────────────────────────────── */
(function () {
  if (typeof window === 'undefined' || !window.fetch || window.__csrfPatched) return;
  window.__csrfPatched = true;
  var SAFE = { GET: 1, HEAD: 1, OPTIONS: 1, TRACE: 1 };
  function token() {
    var m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }
  function sameOrigin(url) {
    try { return new URL(url, window.location.href).origin === window.location.origin; }
    catch (e) { return false; }
  }
  var origFetch = window.fetch;
  window.fetch = function (input, init) {
    init = init || {};
    var url = (typeof input === 'string') ? input : (input && input.url) || '';
    var method = (init.method || (input && input.method) || 'GET').toUpperCase();
    if (!SAFE[method] && sameOrigin(url)) {
      var tok = token();
      if (tok) {
        var h = new Headers(init.headers || (input && input.headers) || {});
        if (!h.has('X-CSRF-Token')) h.set('X-CSRF-Token', tok);
        init = Object.assign({}, init, { headers: h });
      }
    }
    return origFetch.call(this, input, init);
  };
})();

/* pāṭha 梵語學堂 — 學生前台交互（第一階段，純前端，localStorage）
   功能：kośa 認領+進度 / 詞點擊（佔位，學期一靜態）/ 故事連聲軌切換 /
        構句答案揭示 / 滴灌折疊 / 結晶命名儀式 / 手動完成本課 / 本週手動標記。 */
(function () {
  "use strict";
  var LS_KOSA = "paatha_kosa_v1";
  var LS_DONE = "paatha_done_v1";
  var LS_WEEK = "paatha_week";
  var I18N = window.__I18N || {};
  function S(k, d) { return I18N[k] || d; }
  function kw(s) { return s.replace(/kośa/g, '<span class="kw">kośa</span>'); }

  function load(key) { try { return JSON.parse(localStorage.getItem(key) || "[]"); } catch (e) { return []; } }
  function save(key, arr) { localStorage.setItem(key, JSON.stringify(arr)); }
  function has(arr, v) { return arr.indexOf(v) !== -1; }
  function toggle(arr, v) { var i = arr.indexOf(v); if (i === -1) arr.push(v); else arr.splice(i, 1); return arr; }

  // 頂欄進度
  function paintProg() {
    var kosa = load(LS_KOSA);
    var el = document.getElementById("prog");
    if (el) el.innerHTML = kw(S("kosa", "kośa {n} 詞").replace("{n}", kosa.length));
    var kc = document.getElementById("kcount");
    if (kc) kc.textContent = kosa.length;
  }

  // kośa 認領
  function initClaim() {
    var kosa = load(LS_KOSA);
    document.querySelectorAll(".kcard").forEach(function (card) {
      var id = card.getAttribute("data-id");
      if (has(kosa, id)) card.classList.add("claimed");
      var btn = card.querySelector("[data-claim]");
      if (!btn) return;
      function sync() {
        var on = card.classList.contains("claimed");
        btn.innerHTML = kw(on ? (btn.getAttribute("data-on") || "✓")
                              : (btn.getAttribute("data-off") || "+"));
      }
      sync();
      btn.addEventListener("click", function () {
        kosa = load(LS_KOSA);
        toggle(kosa, id);
        save(LS_KOSA, kosa);
        card.classList.toggle("claimed");
        sync(); paintProg();
        learnPushSoon();
      });
    });
  }

  // 詞點擊：査 window.__VOCAB（build.py 烤進課頁的本課＋之前課詞表）
  // 命中 → 眞詞卡（deva／IAST／當前語言 gloss／note，note 縮寫經 __MORPH 展開）
  // 未命中 → 「不在本課詞表」；頁面沒烤 __VOCAB 時退回舊佔位文案
  function initWords() {
    var pop;
    var VOCAB = window.__VOCAB || null;
    var MORPH = window.__MORPH || {};
    var lang = document.body.getAttribute("data-lang") || "zh";
    function close() { if (pop) { pop.remove(); pop = null; } }
    function norm(w) {  // 與 build.py norm_form 一致：小寫、去標點、ṃ/ṁ→m、剝連字符
      w = w.toLowerCase().trim();
      w = w.replace(/[।॥?!,.'"—]/g, "");
      w = w.replace(/ṃ/g, "m").replace(/ṁ/g, "m");
      w = w.replace(/ं/g, "म्");   // 天城體側同款 anusvāra 容忍：किं↔किम्（IAST 無此字符，不影響）
      return w.replace(/^-+|-+$/g, "");
    }
    function escp(s) {
      return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }
    var devaIx = null;   // 天城體側反査索引（懶建）：norm(entry.deva) → entry
    function lookup(word) {
      if (!VOCAB) return null;
      var nw = norm(word);
      if (!nw) return null;
      if (VOCAB[nw]) return VOCAB[nw];
      if (!devaIx) {
        devaIx = {};
        for (var k in VOCAB) {
          if (VOCAB[k].deva) devaIx[norm(VOCAB[k].deva)] = VOCAB[k];
        }
      }
      return devaIx[nw] || null;
    }
    function morphTxt(k) {
      var m = MORPH[k];
      return m ? (m[lang] || m.en || m.zh || "") : "";
    }
    function expandNote(n) {
      // 縮寫鏈 nom.sg.m：每段都是 __MORPH 鍵才整鏈展開，否則原樣
      n = n.replace(/\b([a-z0-9]+)((?:\.[a-z0-9]+)+)\.?/g, function (m0, first, rest) {
        var parts = [first].concat(rest.slice(1).split("."));
        var out = [];
        for (var i = 0; i < parts.length; i++) {
          var t = morphTxt(parts[i]);
          if (!t) return m0;
          out.push(t);
        }
        return out.join(" · ");
      });
      // 單個帶點縮寫（denom. 一類；≥3 字母，防誤傷 -m 等單字母）
      n = n.replace(/\b([a-z]{3,})\./g, function (m0, k) {
        var t = morphTxt(k);
        return t || m0;
      });
      return n;
    }
    document.addEventListener("click", function (e) {
      var w = e.target.closest(".w");
      if (!w) { if (!e.target.closest(".wpop")) close(); return; }
      close();
      var word = w.getAttribute("data-w") || w.textContent;
      var entry = lookup(word);
      pop = document.createElement("div");
      pop.className = "wpop";
      if (entry) {
        var g = entry["gloss_" + lang] || entry.gloss_en || entry.gloss_zh || "";
        var h = "";
        if (entry.deva) h += '<div class="wp-deva">' + escp(entry.deva) + '</div>';
        h += '<b>' + escp(entry.iast) + '</b>';
        if (g) h += '<span class="wp-gloss">' + escp(g) + '</span>';
        if (entry.note) h += '<span class="wp-note">' + escp(expandNote(entry.note)) + '</span>';
        if (entry.src) h += '<span class="wp-src">' + escp(entry.src) + '</span>';
        pop.className = "wpop hit";
        pop.innerHTML = h;
      } else {
        pop.innerHTML = '<b>' + escp(word) + '</b>' +
          '<span>' + (VOCAB ? S("wpopMiss", "不在本課詞表——完整解析待接 Heritage")
                            : S("wpop", "查詞 · 待接 Heritage")) + '</span>';
      }
      document.body.appendChild(pop);
      var r = w.getBoundingClientRect();
      pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 240)) + "px";
      pop.style.top = (r.bottom + window.scrollY + 6) + "px";
    });
  }

  // 故事連聲軌
  function initTracks() {
    document.querySelectorAll("[data-track]").forEach(function (btn) {
      var sandhi = btn.parentElement.querySelector(".sandhi");
      btn.addEventListener("click", function () {
        if (!sandhi) return;
        var hidden = sandhi.hasAttribute("hidden");
        if (hidden) { sandhi.removeAttribute("hidden"); btn.textContent = btn.getAttribute("data-close") || "▴"; }
        else { sandhi.setAttribute("hidden", ""); btn.textContent = btn.getAttribute("data-open") || "▾"; }
      });
    });
  }

  // 故事句朗讀（Matcha TTS）：有 data-src 真播放；無則佔位動畫
  var curAudio = null, curBtn = null;
  function stopCur() {
    if (curAudio) { curAudio.pause(); curAudio = null; }
    if (curBtn) { curBtn.textContent = "▶"; curBtn = null; }
  }
  function bindAudio(b) {
    b.addEventListener("click", function () {
      var src = b.getAttribute("data-src");
      if (!src) return;                       // 無音頻的一律烤成 noaud span，不再假播
      var wasPlaying = (curBtn === b);
      stopCur();
      if (wasPlaying) return;                 // 再點同一個 = 停
      var a = new Audio(src);
      curAudio = a; curBtn = b; b.textContent = "❚❚";
      a.addEventListener("ended", stopCur);
      a.addEventListener("error", stopCur);
      a.play().catch(function () { stopCur(); });
    });
  }
  function initAudio() {
    document.querySelectorAll("[data-audio]").forEach(bindAudio);
  }

  // 構句答案揭示
  function initAnswers() {
    document.querySelectorAll("[data-reveal]").forEach(function (a) {
      a.title = "點看答案";
      a.addEventListener("click", function () { a.classList.toggle("shown"); });
    });
  }

  // 滴灌折疊
  function initDrip() {
    document.querySelectorAll("[data-drip]").forEach(function (btn) {
      var body = btn.parentElement.querySelector(".dripbody");
      btn.addEventListener("click", function () {
        if (!body) return;
        var hidden = body.hasAttribute("hidden");
        if (hidden) { body.removeAttribute("hidden"); btn.textContent = btn.getAttribute("data-close") || "▴"; }
        else { body.setAttribute("hidden", ""); btn.textContent = btn.getAttribute("data-open") || "▾"; }
      });
    });
  }

  // 結晶命名儀式
  function initRitual() {
    document.querySelectorAll("[data-revealgrid]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var blanks = document.querySelectorAll("td.blank");
        var k = 0;
        blanks.forEach(function (td) {
          setTimeout(function () {
            td.textContent = td.getAttribute("data-fill");
            td.classList.add("lit");
          }, (k++) * 180);
        });
        btn.style.display = "none";
      });
    });
  }

  // 課頁尾「✓ 完成本課」——手動點擊才寫 LS_DONE（撤掉訪問即打勾的假完成）
  function initDoneBtn() {
    var art = document.querySelector(".lesson[data-slug]");
    var btn = document.querySelector("[data-donebtn]");
    if (!art || !btn) return;
    var slug = art.getAttribute("data-slug");
    function sync() {
      var on = has(load(LS_DONE), slug);
      btn.textContent = on ? (btn.getAttribute("data-on") || "✓")
                           : (btn.getAttribute("data-off") || "✓");
      btn.classList.toggle("on", on);
    }
    sync();
    btn.addEventListener("click", function () {
      var done = load(LS_DONE);
      toggle(done, slug);
      save(LS_DONE, done);
      sync();
      learnPushSoon();
    });
  }

  // 落地頁完成標記
  function paintSpine() {
    var done = load(LS_DONE);
    document.querySelectorAll(".node[data-slug]").forEach(function (nd) {
      if (has(done, nd.getAttribute("data-slug"))) nd.classList.add("done");
    });
  }

  // ③ 帶走頁：複製 prompt
  function initCopy() {
    document.querySelectorAll("[data-copy]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var pre = btn.parentElement.querySelector(".prompttext");
        if (!pre) return;
        var txt = pre.textContent;
        var orig = btn.textContent;
        function ok() { btn.textContent = S("copyDone", "✓"); btn.classList.add("done");
          setTimeout(function () { btn.textContent = orig; btn.classList.remove("done"); }, 1600); }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(ok, function () { fallback(txt, ok); });
        } else { fallback(txt, ok); }
      });
    });
    function fallback(txt, ok) {
      var ta = document.createElement("textarea");
      ta.value = txt; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); ok(); } catch (e) {}
      ta.remove();
    }
  }

  // ③ Decoder Card：★篩選 + 搜索
  function initDecoder() {
    var filters = document.querySelectorAll("[data-filter]");
    var search = document.querySelector("[data-search]");
    var rules = document.querySelectorAll(".dcrule");
    var groups = document.querySelectorAll(".dcgroup");
    var mode = "all";
    function apply() {
      var q = (search && search.value || "").trim().toLowerCase();
      rules.forEach(function (r) {
        var starOk = mode === "all" || r.getAttribute("data-star") === "1";
        var txtOk = !q || r.textContent.toLowerCase().indexOf(q) !== -1;
        r.style.display = (starOk && txtOk) ? "" : "none";
      });
      groups.forEach(function (g) {
        var vis = g.querySelectorAll('.dcrule:not([style*="none"])').length;
        g.style.display = vis ? "" : "none";
      });
    }
    filters.forEach(function (b) {
      b.addEventListener("click", function () {
        mode = b.getAttribute("data-filter");
        filters.forEach(function (x) { x.classList.toggle("on", x === b); });
        apply();
      });
    });
    if (search) search.addEventListener("input", apply);
    if (filters[0]) filters[0].classList.add("on");
  }

  // 字橋矩陣：點格 → 細節面板
  function initAksara() {
    var detail = document.getElementById("akdetail");
    if (!detail) return;
    var srcPre = detail.getAttribute("data-src-pre") || "←";
    var thaiLbl = detail.getAttribute("data-thai-lbl") || "";
    var cells = document.querySelectorAll(".akcell");
    cells.forEach(function (c) {
      c.addEventListener("click", function () {
        cells.forEach(function (x) { x.classList.remove("sel"); });
        c.classList.add("sel");
        var dev = c.getAttribute("data-dev"), iast = c.getAttribute("data-iast"),
            thai = c.getAttribute("data-thai"), ipa = c.getAttribute("data-ipa"),
            ex = c.getAttribute("data-ex"), src = c.getAttribute("data-src"),
            audSrc = c.getAttribute("data-audio-src");
        var exHtml = ex ? ('<div class="akd-ex"><span class="exth">' + ex + '</span> '
            + '<span class="exsrc">' + srcPre + ' ' + src + '</span></div>') : "";
        // 有字母音檔才給眞 ▶；無則 noaud 不可點
        var playHtml = audSrc
          ? '<button class="play akd-play" data-audio data-src="' + audSrc + '">▶</button>'
          : '<span class="play akd-play noaud" title="' + S("noaud", "音頻製作中") + '">🔇</span>';
        // 書寫順序按鈕：僅 44 字母表內的單字符給（連聲頁 sdcell 無 data-dev，不給）
        var skHtml = (dev && dev.length === 1 && SK.chars.indexOf(dev) !== -1)
          ? '<button class="skopen" data-skopen aria-pressed="false">' + SK.penIcon +
            '<span>' + S("skBtn", "書寫順序") + '</span></button>'
          : "";
        detail.innerHTML =
          playHtml +
          '<div class="akd-dev">' + dev + '</div>' +
          '<div class="akd-info"><div class="akd-row1">' +
            '<span class="akd-iast">' + iast + '</span>' +
            '<span class="akd-thai">' + thai + '</span><span class="akd-thai-lbl">' + thaiLbl + '</span>' +
            '<span class="akd-ipa">[' + ipa + ']</span>' +
            skHtml +
          '</div>' + exHtml + '</div>';
        var pb = detail.querySelector("button[data-audio]");
        if (pb) bindAudio(pb);
        skAfterDetail(dev, detail.querySelector("[data-skopen]"));
      });
    });
  }

  // ── 書寫順序 Stroke order（字橋頁 akṣara 面板）────────────────────
  // 數據：assets/data/stroke-order.js（首次打開時懶加載；設 window.__STROKES，
  // 以天城體字符為鍵：{iast, viewBox, outline, strokes:[{d,w}]}）。
  // 筆畫中線取自 Wikimedia Commons「Devanagari stroke order」動圖
  // （JackPotte CC BY-SA 3.0；Opiaterein CC BY 3.0），配準到本站 Noto Sans
  // Devanagari 字形；筆順規則＝先寫字身、再豎筆、頂線（śirorekhā）最後
  // （Ruppel, Cambridge Introduction p.10；Goldman & Sutherland Goldman §2.2）。
  // 一次只動畫一個字母；prefers-reduced-motion 時退回靜態編號箭頭圖。
  var SK = {
    chars: "अआइईउऊऋएऐओऔकखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह",
    ns: "http://www.w3.org/2000/svg",
    penIcon: '<svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true"><path fill="currentColor" d="M3 17.25V21h3.75L17.8 9.94l-3.75-3.75L3 17.25zM20.7 7.04c.39-.39.39-1.02 0-1.41l-2.34-2.34a.996.996 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z"/></svg>',
    open: false, slow: false, stepping: false, reduced: false,
    raf: 0, timer: 0, idx: 0, char: null, parts: null, panel: null,
    glow: null, tip: null, badges: null, doneEl: null, countEl: null, pulse: null
  };

  function skStop() {
    if (SK.raf) { cancelAnimationFrame(SK.raf); SK.raf = 0; }
    if (SK.timer) { clearTimeout(SK.timer); SK.timer = 0; }
  }

  var skLoadQ = null;
  function skLoad(cb) {
    if (window.__STROKES) { cb(); return; }
    if (skLoadQ) { skLoadQ.push(cb); return; }
    skLoadQ = [cb];
    window.__strokesReady = function () {
      var q = skLoadQ; skLoadQ = null;
      q.forEach(function (f) { f(); });
    };
    var s = document.createElement("script");
    s.src = "assets/data/stroke-order.js";
    s.onerror = function () {
      skLoadQ = null;
      if (SK.panel) SK.panel.innerHTML =
        '<div class="sk-fail">' + S("skFail", "筆順數據未能加載") + '</div>';
    };
    document.head.appendChild(s);
  }

  function skEl(tag, attrs, parent) {
    var el = document.createElementNS(SK.ns, tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  }

  function skPanelEl() {
    if (SK.panel) return SK.panel;
    var detail = document.getElementById("akdetail");
    var p = document.createElement("div");
    p.className = "akstroke";
    p.hidden = true;
    detail.parentNode.insertBefore(p, detail.nextSibling);
    SK.panel = p;
    return p;
  }

  // 面板骨架 + SVG。strokes 的座標空間＝Noto 字形單位（y 向下），viewBox 已烤好。
  function skBuild(char) {
    skStop();
    SK.reduced = !!(window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    var p = skPanelEl();
    p.innerHTML = "";
    SK.char = char; SK.idx = 0; SK.parts = [];
    var entry = (window.__STROKES || {})[char];
    if (!entry) {
      p.innerHTML = '<div class="sk-fail">' + S("skFail", "筆順數據未能加載") + '</div>';
      return;
    }
    var vb = entry.viewBox.split(/\s+/).map(Number);
    var stage = document.createElement("div");
    stage.className = "sk-stage";
    p.appendChild(stage);
    var svg = skEl("svg", {
      viewBox: entry.viewBox, class: "sk-svg",
      height: 225, width: Math.max(90, Math.round(vb[2] / vb[3] * 225)),
      role: "img", "aria-label": entry.iast
    }, stage);
    var defs = skEl("defs", {}, svg);
    var clip = skEl("clipPath", { id: "sk-clip" }, defs);
    skEl("path", { d: entry.outline }, clip);
    var grad = skEl("radialGradient", { id: "sk-tipg" }, defs);
    skEl("stop", { offset: "0", "stop-color": "#f2c94c", "stop-opacity": ".9" }, grad);
    skEl("stop", { offset: ".4", "stop-color": "#d9a520", "stop-opacity": ".45" }, grad);
    skEl("stop", { offset: "1", "stop-color": "#b8860b", "stop-opacity": "0" }, grad);
    var filt = skEl("filter", { id: "sk-blur", x: "-40%", y: "-40%", width: "180%", height: "180%" }, defs);
    skEl("feGaussianBlur", { stdDeviation: "13" }, filt);

    // 頂線高度的「練習簿格線」——字母掛在線下，像印度學堂的格子本
    var last = entry.strokes[entry.strokes.length - 1];
    var hm = /M\s*(-?[\d.]+)[ ,]+(-?[\d.]+)/.exec(last.d);
    if (hm) {
      var gy = parseFloat(hm[2]);
      skEl("line", {
        x1: vb[0] + 8, y1: gy, x2: vb[0] + vb[2] - 8, y2: gy,
        stroke: "#d9b64a", "stroke-width": 4, "stroke-dasharray": "16 14", opacity: ".45"
      }, svg);
    }
    // ghost 目標字形浮水印
    skEl("path", { d: entry.outline, fill: "#23201b", opacity: ".09" }, svg);
    // 完成時的金色脈光
    SK.pulse = skEl("path", { d: entry.outline, fill: "#b8860b", opacity: "0" }, svg);
    // 完成後淡入的整字實墨層——保證最終字形完整鋒利（筆畫中線難免有毫釐之差）
    SK.fill = skEl("path", { d: entry.outline, fill: "#2b2620", opacity: "0", class: "sk-fill" }, svg);

    var g = skEl("g", { "clip-path": "url(#sk-clip)" }, svg);
    // 金色墨暈（跟着當前筆走，藏在墨跡下層）
    SK.glow = skEl("path", {
      fill: "none", stroke: "#d9a520", "stroke-linecap": "round",
      "stroke-linejoin": "round", filter: "url(#sk-blur)", opacity: "0"
    }, g);
    entry.strokes.forEach(function (s) {
      var ink = skEl("path", {
        d: s.d, fill: "none", stroke: "#2b2620", "stroke-width": s.w,
        "stroke-linecap": "round", "stroke-linejoin": "round"
      }, g);
      SK.parts.push({ d: s.d, w: s.w, ink: ink, len: 0 });
    });
    SK.badges = skEl("g", { class: "sk-badges", opacity: "0" }, svg);
    var tipg = skEl("g", { class: "sk-tipwrap", opacity: "0" }, svg);
    skEl("circle", { r: 95, fill: "url(#sk-tipg)" }, tipg);
    skEl("circle", { r: 20, fill: "#8a6508", opacity: ".85" }, tipg);
    SK.tip = tipg;

    // 控制列
    var bar = document.createElement("div");
    bar.className = "skbar";
    bar.innerHTML =
      '<button class="skbtn" data-sk-replay>↻ ' + S("skReplay", "重播") + '</button>' +
      '<button class="skbtn" data-sk-step>' + S("skStep", "逐筆") + '</button>' +
      '<button class="skbtn' + (SK.slow ? " on" : "") + '" data-sk-slow aria-pressed="' + SK.slow + '">' +
        S("skSlow", "慢速") + '</button>' +
      '<span class="skcount"></span><span class="skdone" hidden>' + S("skDone", "✓ 寫完了！") + '</span>';
    p.appendChild(bar);
    SK.countEl = bar.querySelector(".skcount");
    SK.doneEl = bar.querySelector(".skdone");

    // 長度只有掛進 DOM 後才能量——此時 panel 已在文檔裏
    SK.parts.forEach(function (pt) {
      pt.len = pt.ink.getTotalLength();
      pt.ink.setAttribute("stroke-dasharray", (pt.len + 2) + " " + (pt.len + 2));
      pt.ink.setAttribute("stroke-dashoffset", pt.len + 2);
    });

    bar.querySelector("[data-sk-replay]").addEventListener("click", function () {
      SK.stepping = false; skPlayAll();
    });
    bar.querySelector("[data-sk-step]").addEventListener("click", skStepOnce);
    var slowBtn = bar.querySelector("[data-sk-slow]");
    slowBtn.addEventListener("click", function () {
      SK.slow = !SK.slow;
      slowBtn.classList.toggle("on", SK.slow);
      slowBtn.setAttribute("aria-pressed", String(SK.slow));
      if (!SK.stepping) skPlayAll();
    });
    svg.addEventListener("click", function () {
      if (SK.stepping) skStepOnce();
      else skPlayAll();
    });

    if (SK.reduced) {
      bar.querySelector("[data-sk-replay]").hidden = true;
      bar.querySelector("[data-sk-step]").hidden = true;
      slowBtn.hidden = true;
      SK.countEl.textContent = S("skHint", "按編號順序書寫");
    }
  }

  function skBadgesBuild() {
    if (SK.badges.childNodes.length) return;
    SK.parts.forEach(function (pt, i) {
      var p0 = pt.ink.getPointAtLength(0);
      skEl("circle", { cx: p0.x, cy: p0.y, r: 46, fill: "#b8860b", opacity: ".92" }, SK.badges);
      var t = skEl("text", {
        x: p0.x, y: p0.y, fill: "#fff", "font-size": 62, "font-weight": 700,
        "text-anchor": "middle", dy: "0.35em",
        "font-family": "-apple-system,'Helvetica Neue',sans-serif"
      }, SK.badges);
      t.textContent = String(i + 1);
    });
  }

  function skArrowsBuild() {
    SK.parts.forEach(function (pt) {
      if (pt.len < 120) return;
      var a = pt.ink.getPointAtLength(pt.len * 0.52);
      var b = pt.ink.getPointAtLength(Math.min(pt.len, pt.len * 0.52 + 40));
      var ang = Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI;
      skEl("path", {
        d: "M -18 -30 L 40 0 L -18 30 Z", fill: "#b8860b", opacity: ".85",
        transform: "translate(" + a.x + " " + a.y + ") rotate(" + ang + ")"
      }, SK.badges);
    });
  }

  function skCounter(i) {
    if (SK.reduced) return;
    SK.countEl.textContent = S("skCount", "第 {i}/{n} 筆")
      .replace("{i}", i).replace("{n}", SK.parts.length);
  }

  function skReset(showAll) {
    skStop();
    SK.idx = 0;
    SK.parts.forEach(function (pt) {
      pt.ink.setAttribute("stroke-dashoffset", showAll ? 0 : pt.len + 2);
    });
    SK.glow.style.opacity = "0";
    SK.tip.style.opacity = "0";
    SK.fill.style.opacity = showAll ? "1" : "0";
    SK.badges.setAttribute("opacity", "0");
    SK.doneEl.hidden = true;
    if (!SK.reduced) SK.countEl.textContent = "";
  }

  function skAnimateStroke(i, done) {
    var pt = SK.parts[i];
    var dur = Math.max(480, Math.min(2100, pt.len * 1.55)) * (SK.slow ? 2.3 : 1);
    SK.glow.setAttribute("d", pt.d);
    SK.glow.setAttribute("stroke-width", Math.round(pt.w * 1.9));
    SK.glow.setAttribute("stroke-dasharray", (pt.len + 2) + " " + (pt.len + 2));
    SK.glow.setAttribute("stroke-dashoffset", pt.len + 2);
    SK.glow.style.opacity = ".4";
    SK.tip.style.opacity = "1";
    var t0 = performance.now();
    function fr(now) {
      var t = Math.min(1, (now - t0) / dur);
      var e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      var off = (pt.len + 2) * (1 - e);
      pt.ink.setAttribute("stroke-dashoffset", off);
      SK.glow.setAttribute("stroke-dashoffset", off);
      var pos = pt.ink.getPointAtLength(pt.len * e);
      SK.tip.setAttribute("transform", "translate(" + pos.x + " " + pos.y + ")");
      if (t < 1) { SK.raf = requestAnimationFrame(fr); }
      else { SK.raf = 0; done(); }
    }
    SK.raf = requestAnimationFrame(fr);
  }

  function skComplete() {
    SK.glow.style.opacity = "0";
    SK.tip.style.opacity = "0";
    SK.fill.style.opacity = "1";
    skBadgesBuild();
    SK.badges.setAttribute("opacity", "1");
    SK.doneEl.hidden = false;
    if (SK.pulse.animate) {
      SK.pulse.animate([{ opacity: 0 }, { opacity: 0.16 }, { opacity: 0 }],
        { duration: 900, easing: "ease-in-out" });
    }
  }

  function skPlayFrom(i) {
    if (i >= SK.parts.length) { skComplete(); return; }
    SK.idx = i;
    skCounter(i + 1);
    skAnimateStroke(i, function () {
      SK.timer = setTimeout(function () { skPlayFrom(i + 1); },
        SK.slow ? 460 : 290);
    });
  }

  function skStatic() {
    skReset(true);
    skBadgesBuild();
    skArrowsBuild();
    SK.badges.setAttribute("opacity", "1");
  }

  function skPlayAll() {
    if (!SK.parts || !SK.parts.length) return;
    SK.stepping = false;
    skReset(false);
    if (SK.reduced) { skStatic(); return; }
    skPlayFrom(0);
  }

  function skStepOnce() {
    if (!SK.parts || !SK.parts.length || SK.reduced) return;
    skStop();
    if (!SK.stepping || SK.idx >= SK.parts.length) {
      skReset(false);
      SK.stepping = true;
      SK.idx = 0;
    }
    var i = SK.idx;
    skCounter(i + 1);
    skAnimateStroke(i, function () {
      SK.idx = i + 1;
      if (SK.idx >= SK.parts.length) skComplete();
    });
  }

  function skOpenFor(char) {
    var p = skPanelEl();
    p.hidden = false;
    if (SK.char !== char || !p.firstChild || !window.__STROKES) {
      p.innerHTML = '<div class="sk-loading">…</div>';
      skLoad(function () { skBuild(char); skPlayAll(); });
    } else {
      skPlayAll();
    }
  }

  function skClose() {
    skStop();
    if (SK.panel) SK.panel.hidden = true;
  }

  // 每次細節面板重繪後同步：綁按鈕、若面板開着就切到新字母
  function skAfterDetail(dev, btn) {
    if (!btn) { skClose(); SK.open = false; return; }
    function paint() {
      btn.classList.toggle("on", SK.open);
      btn.setAttribute("aria-pressed", String(SK.open));
    }
    btn.addEventListener("click", function () {
      SK.open = !SK.open;
      paint();
      if (SK.open) skOpenFor(dev); else skClose();
    });
    paint();
    if (SK.open) skOpenFor(dev);
  }

  // 落地頁「設為本週」：localStorage paatha_week；選中週高亮、之後的週置灰（僅視覺，不鎖）
  function paintWeek() {   // 模塊級：初始化與雲同步拉取後都復用
    var cur = parseInt(localStorage.getItem(LS_WEEK) || "0", 10) || 0;
    document.querySelectorAll(".weekrow[data-week]").forEach(function (r) {
      var w = parseInt(r.getAttribute("data-week"), 10);
      r.classList.toggle("curweek", cur > 0 && w === cur);
      r.classList.toggle("dimweek", cur > 0 && w > cur);
    });
  }
  function initWeek() {
    var rows = document.querySelectorAll(".weekrow[data-week]");
    if (!rows.length) return;
    paintWeek();
    rows.forEach(function (r) {
      var lbl = r.querySelector(".wlabel");
      if (!lbl) return;
      function setWeek() {
        var w = r.getAttribute("data-week");
        var cur = localStorage.getItem(LS_WEEK);
        if (cur === w) localStorage.removeItem(LS_WEEK);   // 再點同一週 = 取消
        else localStorage.setItem(LS_WEEK, w);
        paintWeek();
        learnPushSoon();
      }
      lbl.addEventListener("click", setWeek);
      lbl.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setWeek(); }
      });
    });
  }

  // ══════════════════════════════════════════════════════════════════
  // 帳號接通 · 進度上雲 · 天城體/IAST 切換（2026-07 學生站與 kosa 主站打通）
  // 匿名：一切照舊純 localStorage；登錄：learn_data / prefs 跨設備雲同步。
  // 全部運行時注入頂欄，不改 138 個課頁 HTML；三語版共用本 app.js。
  // ══════════════════════════════════════════════════════════════════
  var WHO = { auth: false, name: null, admin: false };
  function uiLang() {
    var l = document.body.getAttribute("data-lang");
    return (l === "en" || l === "th") ? l : "zh";
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  var TXT = {
    home:     { zh: "← 梵典主站",    en: "← Main site",         th: "← เว็บหลัก" },
    login:    { zh: "登錄",         en: "Sign in",             th: "เข้าสู่ระบบ" },
    register: { zh: "用班級碼註冊",  en: "Register · class code", th: "ลงทะเบียน · รหัสชั้น" },
    me:       { zh: "我的進度",     en: "My progress",         th: "ความคืบหน้าของฉัน" },
    srs:      { zh: "生詞本",       en: "Word bank",           th: "คลังคำ" },
    drill:    { zh: "詞形操練",     en: "Drill",               th: "ฝึกผันรูป" },
    reader:   { zh: "解析閱讀",     en: "Reader",              th: "อ่านวิเคราะห์" },
    logout:   { zh: "登出",         en: "Log out",             th: "ออกจากระบบ" },
    script:   { zh: "文字",         en: "Script",              th: "อักษร" },
    both:     { zh: "雙",           en: "Both",                th: "ทั้งคู่" },
    deva:     { zh: "अ",            en: "अ",                   th: "अ" },
    iast:     { zh: "IAST",         en: "IAST",                th: "IAST" }
  };
  function T2(k) { var m = TXT[k]; return m ? (m[uiLang()] || m.zh) : k; }
  // 「我的進度」按語言樹的絕對路徑（課頁在 lesson/ 子目錄，相對鏈接會失效）
  function meHref() { var l = uiLang(); return l === "zh" ? "/learn/me.html" : "/learn/" + l + "/me.html"; }

  // ── 天城體 / IAST 切換：body class + CSS 隱藏成對行之一 ──
  var SCRIPT_KEY = "paatha_script";   // 'both' | 'deva' | 'iast'
  function getScript() { try { return localStorage.getItem(SCRIPT_KEY) || "both"; } catch (e) { return "both"; } }
  function applyScript(s) {
    document.body.classList.remove("script-deva", "script-iast");
    if (s === "deva") document.body.classList.add("script-deva");
    else if (s === "iast") document.body.classList.add("script-iast");
  }
  function setScript(s) {
    try { localStorage.setItem(SCRIPT_KEY, s); } catch (e) {}
    applyScript(s); paintScriptToggle(); prefsPushSoon();
  }

  // ── 服務器同步：learn_data（kosa/done/week）+ prefs（learnScript）──
  // 同步模型＝按時間戳「末寫勝」（整體 blob），非併集：
  //   進度是單一學生的可雙向操作狀態（認領/取消、完成/取消、設週/回退/清空），
  //   併集會令刪除永不生效（被舊設備復活）。故記本地最後改動時間 paatha_upd，
  //   pull 時與服務器 updated 比較：服務器較新→整體採納；本地較新（或相等）→推送本地。
  var LS_UPD = "paatha_upd";
  var _lt = null, _pt = null, _pulled = false;   // _pulled：首次 pull 解決前不推送，防慢網下本地覆蓋服務器
  function stampLocal() { try { localStorage.setItem(LS_UPD, String(Date.now())); } catch (e) {} }
  function localUpd() { return parseInt(localStorage.getItem(LS_UPD) || "0", 10) || 0; }
  function learnPushSoon() { stampLocal(); clearTimeout(_lt); _lt = setTimeout(learnPush, 3000); }
  function prefsPushSoon() { clearTimeout(_pt); _pt = setTimeout(prefsPush, 1500); }
  function uniq(a) { var s = {}, o = []; (a || []).forEach(function (x) { if (!s[x]) { s[x] = 1; o.push(x); } }); return o; }

  function learnPush() {
    if (!WHO.auth || !_pulled) return;
    var body = { data: {
      kosa: load(LS_KOSA), done: load(LS_DONE),
      week: parseInt(localStorage.getItem(LS_WEEK) || "0", 10) || 0
    }, updated: localUpd() || Date.now() };
    fetch("/api/learn/progress", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) }).catch(function () {});
  }
  function repaintProgress() {
    paintProg(); paintSpine(); paintWeek();
    document.querySelectorAll(".kcard[data-id]").forEach(function (card) {
      var on = has(load(LS_KOSA), card.getAttribute("data-id"));
      card.classList.toggle("claimed", on);
      var btn = card.querySelector("[data-claim]");
      if (btn) btn.innerHTML = kw(on ? (btn.getAttribute("data-on") || "✓")
                                      : (btn.getAttribute("data-off") || "+"));
    });
  }
  function prefsPush() {
    if (!WHO.auth) return;   // 先讀回服務器現有 prefs 再併入 learnScript，避免覆蓋主站 rdPref
    fetch("/api/prefs", { headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        var data = (d && d.data) || {};
        data.learnScript = getScript();
        fetch("/api/prefs", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ data: data, updated: Date.now() }) }).catch(function () {});
      }).catch(function () {});
  }
  function learnPull() {
    return fetch("/api/learn/progress", { headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw 0; return r.json(); })
      .then(function (d) {
        var remoteUpd = (d && d.updated) || 0;
        var lu = localUpd();
        var week = parseInt(localStorage.getItem(LS_WEEK) || "0", 10) || 0;
        var hasLocal = load(LS_KOSA).length || load(LS_DONE).length || week > 0;
        _pulled = true;
        if (d && d.data && remoteUpd > lu) {
          // 服務器較新 → 整體採納（取消認領/完成、回退/清空週都能正確傳播）
          var r = d.data;
          save(LS_KOSA, uniq(r.kosa || []));
          save(LS_DONE, uniq(r.done || []));
          if (r.week) localStorage.setItem(LS_WEEK, String(r.week));
          else localStorage.removeItem(LS_WEEK);
          try { localStorage.setItem(LS_UPD, String(remoteUpd)); } catch (e) {}
          repaintProgress();
          // 剛採納服務器版，不回推
        } else {
          repaintProgress();
          // 本地嚴格較新，或本地有遺留數據但無時間戳（舊版）→ 推上去令服務器對齊；
          // 本地與服務器同時間戳（已同步）則什麼都不做，避免每次翻頁重推。
          if (lu > remoteUpd || (hasLocal && lu === 0)) {
            if (!lu) stampLocal();
            learnPush();
          }
        }
        return true;
      }).catch(function () { _pulled = true; return false; });   // 拉取失敗（多半服務器不可達）亦放行後續推送
  }
  function prefsPull() {
    return fetch("/api/prefs", { headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw 0; return r.json(); })
      .then(function (d) {
        var data = (d && d.data) || {};
        var s = data.learnScript;
        if (!s && data.script) s = (data.script === "d" ? "deva" : (data.script === "t" ? "iast" : null));
        if (s) { try { localStorage.setItem(SCRIPT_KEY, s); } catch (e) {} }
        applyScript(getScript()); paintScriptToggle();
        return true;
      }).catch(function () { return false; });
  }

  // ── 頂欄注入：帳號條 + 文字切換 ──
  function buildBars() {
    var topbar = document.querySelector(".topbar");
    if (!topbar) return;
    var acct = document.getElementById("acctbar");
    if (acct) acct.remove();
    acct = document.createElement("nav");
    acct.id = "acctbar"; acct.className = "acctbar";
    var parts = [];
    // 回退主站（登錄與否都顯示，令學生站不再是死胡同）。指向主站 /dashboard 正式落地頁。
    // 用絕對規範地址：學生站也在子域 patha.asphodelus.me 上跑，相對路徑會停在子域而非回主站。
    parts.push('<a href="https://kosa.asphodelus.me/dashboard" class="acct-home">' + esc(T2("home")) + '</a>');
    if (WHO.auth) {
      parts.push('<a href="' + meHref() + '" class="acct-me">' + esc(T2("me")) + '</a>');
      parts.push('<a href="/static/reader/srs.html">' + esc(T2("srs")) + '</a>');
      parts.push('<a href="/static/reader/drill.html">' + esc(T2("drill")) + '</a>');
      parts.push('<a href="/reader">' + esc(T2("reader")) + '</a>');
      parts.push('<span class="acct-who">' + esc(WHO.name) + '</span>');
      parts.push('<a href="#" class="acct-out" data-logout>' + esc(T2("logout")) + '</a>');
    } else {
      parts.push('<a href="/login">' + esc(T2("login")) + '</a>');
      parts.push('<a href="/register" class="acct-reg">' + esc(T2("register")) + '</a>');
    }
    acct.innerHTML = parts.join('<span class="acct-sep">·</span>');
    topbar.appendChild(acct);
    var lo = acct.querySelector("[data-logout]");
    if (lo) lo.addEventListener("click", function (e) {
      e.preventDefault();
      var f = document.createElement("form"); f.method = "post"; f.action = "/logout";
      document.body.appendChild(f); f.submit();
    });
    injectScriptToggle(topbar);
  }
  function injectScriptToggle(topbar) {
    if (!document.querySelector(".deva")) return;   // 該頁無成對天城/IAST 行 → 不顯示
    var old = document.getElementById("scripttoggle");
    if (old) old.remove();
    var box = document.createElement("div");
    box.id = "scripttoggle"; box.className = "scripttoggle";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", T2("script"));
    box.innerHTML = '<span class="stog-lbl">' + esc(T2("script")) + '</span>' +
      ["both", "deva", "iast"].map(function (s) {
        return '<button type="button" data-script="' + s + '">' + esc(T2(s)) + '</button>';
      }).join("");
    topbar.appendChild(box);
    box.querySelectorAll("[data-script]").forEach(function (b) {
      b.addEventListener("click", function () { setScript(b.getAttribute("data-script")); });
    });
    paintScriptToggle();
  }
  function paintScriptToggle() {
    var cur = getScript();
    document.querySelectorAll("#scripttoggle [data-script]").forEach(function (b) {
      b.classList.toggle("on", b.getAttribute("data-script") === cur);
    });
  }

  function accountInit() {
    applyScript(getScript());   // 先按本地即時應用，避免刷新閃爍
    buildBars();
    fetch("/api/whoami", { headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (d) { WHO = d; buildBars(); }
        if (WHO.auth) { learnPull(); prefsPull(); }
      }).catch(function () {});
  }

  document.addEventListener("DOMContentLoaded", function () {
    paintProg();
    initAksara();
    initClaim(); initWords(); initTracks(); initAudio();
    initAnswers(); initDrip(); initRitual();
    initCopy(); initDecoder();
    initDoneBtn();
    paintSpine(); initWeek();
    accountInit();
  });
})();


/* 生詞本「選詞加入」組件（教材頁通用）——見 /static/reader/wordbank.js。
   選中任意詞 → 浮出「＋ 收生詞」→ 存入共享 SRS 生詞本（可手填中文釋義、登錄同步）。 */
(function () {
  var s = document.createElement("script");
  s.src = "/static/reader/wordbank.js";
  s.defer = true;
  document.head.appendChild(s);
})();
