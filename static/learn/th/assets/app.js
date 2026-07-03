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
        detail.innerHTML =
          playHtml +
          '<div class="akd-dev">' + dev + '</div>' +
          '<div class="akd-info"><div class="akd-row1">' +
            '<span class="akd-iast">' + iast + '</span>' +
            '<span class="akd-thai">' + thai + '</span><span class="akd-thai-lbl">' + thaiLbl + '</span>' +
            '<span class="akd-ipa">[' + ipa + ']</span>' +
          '</div>' + exHtml + '</div>';
        var pb = detail.querySelector("button[data-audio]");
        if (pb) bindAudio(pb);
      });
    });
  }

  // 落地頁「設為本週」：localStorage paatha_week；選中週高亮、之後的週置灰（僅視覺，不鎖）
  function initWeek() {
    var rows = document.querySelectorAll(".weekrow[data-week]");
    if (!rows.length) return;
    function paint() {
      var cur = parseInt(localStorage.getItem(LS_WEEK) || "0", 10) || 0;
      rows.forEach(function (r) {
        var w = parseInt(r.getAttribute("data-week"), 10);
        r.classList.toggle("curweek", cur > 0 && w === cur);
        r.classList.toggle("dimweek", cur > 0 && w > cur);
      });
    }
    paint();
    rows.forEach(function (r) {
      var lbl = r.querySelector(".wlabel");
      if (!lbl) return;
      function setWeek() {
        var w = r.getAttribute("data-week");
        var cur = localStorage.getItem(LS_WEEK);
        if (cur === w) localStorage.removeItem(LS_WEEK);   // 再點同一週 = 取消
        else localStorage.setItem(LS_WEEK, w);
        paint();
      }
      lbl.addEventListener("click", setWeek);
      lbl.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setWeek(); }
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    paintProg();
    initAksara();
    initClaim(); initWords(); initTracks(); initAudio();
    initAnswers(); initDrip(); initRitual();
    initCopy(); initDecoder();
    initDoneBtn();
    paintSpine(); initWeek();
  });
})();
