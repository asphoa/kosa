/* pāṭha 梵語學堂 — 學生前台交互（第一階段，純前端，localStorage）
   功能：kośa 認領+進度 / 詞點擊（佔位，學期一靜態）/ 故事連聲軌切換 /
        構句答案揭示 / 滴灌折疊 / 結晶命名儀式 / 落地頁完成標記。 */
(function () {
  "use strict";
  var LS_KOSA = "paatha_kosa_v1";
  var LS_DONE = "paatha_done_v1";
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
    var due = document.getElementById("due");
    if (due) due.textContent = Math.min(kosa.length, Math.ceil(kosa.length / 3)); // 示意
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
      });
    });
  }

  // 詞點擊（第一階段：顯示詞形，查詞功能標明待接 Heritage）
  function initWords() {
    var pop;
    function close() { if (pop) { pop.remove(); pop = null; } }
    document.addEventListener("click", function (e) {
      var w = e.target.closest(".w");
      if (!w) { if (!e.target.closest(".wpop")) close(); return; }
      close();
      pop = document.createElement("div");
      pop.className = "wpop";
      pop.innerHTML = '<b>' + w.getAttribute("data-w") + '</b>' +
        '<span>' + S("wpop", "查詞 · 待接 Heritage") + '</span>';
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
  function initAudio() {
    document.querySelectorAll("[data-audio]").forEach(function (b) {
      b.addEventListener("click", function () {
        var src = b.getAttribute("data-src");
        var wasPlaying = (curBtn === b);
        stopCur();
        if (wasPlaying) return;                 // 再點同一個 = 停
        if (!src) {                             // 無音頻：佔位動畫
          b.textContent = "♪";
          setTimeout(function () { b.textContent = "▶"; }, 700);
          return;
        }
        var a = new Audio(src);
        curAudio = a; curBtn = b; b.textContent = "❚❚";
        a.addEventListener("ended", stopCur);
        a.addEventListener("error", stopCur);
        a.play().catch(function () { stopCur(); });
      });
    });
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

  // 單課頁訪問即記「完成」（示意；真實應按學習行為）
  function markDone() {
    var art = document.querySelector(".lesson[data-slug]");
    if (!art) return;
    var slug = art.getAttribute("data-slug");
    var done = load(LS_DONE);
    if (!has(done, slug)) { done.push(slug); save(LS_DONE, done); }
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
            ex = c.getAttribute("data-ex"), src = c.getAttribute("data-src");
        var exHtml = ex ? ('<div class="akd-ex"><span class="exth">' + ex + '</span> '
            + '<span class="exsrc">' + srcPre + ' ' + src + '</span></div>') : "";
        detail.innerHTML =
          '<button class="play akd-play" data-audio>▶</button>' +
          '<div class="akd-dev">' + dev + '</div>' +
          '<div class="akd-info"><div class="akd-row1">' +
            '<span class="akd-iast">' + iast + '</span>' +
            '<span class="akd-thai">' + thai + '</span><span class="akd-thai-lbl">' + thaiLbl + '</span>' +
            '<span class="akd-ipa">[' + ipa + ']</span>' +
          '</div>' + exHtml + '</div>';
        var pb = detail.querySelector("[data-audio]");
        if (pb) pb.addEventListener("click", function () {
          pb.textContent = "♪"; setTimeout(function () { pb.textContent = "▶"; }, 600);
        });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    paintProg();
    initAksara();
    initClaim(); initWords(); initTracks(); initAudio();
    initAnswers(); initDrip(); initRitual();
    initCopy(); initDecoder();
    if (document.querySelector(".lesson")) markDone();
    paintSpine();
  });
})();
