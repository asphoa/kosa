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

/* srs-core.js — 生詞本 / FSRS 復習 / 服務器同步 / .apkg 導出 的共享模塊。
   依賴（按需）：ts-fsrs.umd.js（僅評分排期時）、sql-wasm.js + jszip + FileSaver（僅導出時）。
   存儲：localStorage（匿名單機）+ /api/srs 全量 blob 同步（登錄用戶，最後寫入勝 + 逐項合併）。 */
(function () {
  var K = { bank: 'srsv1.bank', cards: 'srsv1.cards', log: 'srsv1.log',
            dict: 'srsv1.dict', recent: 'srsv1.recent', upd: 'srsv1.updated' };
  function load(k, d) { try { var v = JSON.parse(localStorage.getItem(k)); return v == null ? d : v; } catch (e) { return d; } }
  function save(k, v) { localStorage.setItem(k, JSON.stringify(v)); localStorage.setItem(K.upd, String(Date.now())); }

  /* ---- 生詞本：[{lemma, form, morph, text, sent, ctx, gloss, dict, added}] ---- */
  var bank = {
    list: function () { return load(K.bank, []); },
    has: function (lemma) { return bank.list().some(function (e) { return e.lemma === lemma; }); },
    add: function (entry) {
      var l = bank.list();
      if (l.some(function (e) { return e.lemma === entry.lemma; })) return false;
      if (l.length >= 8000) return false;
      entry.added = Date.now();
      l.push(entry); save(K.bank, l); sync.schedulePush(); return true;
    },
    remove: function (lemma) {
      save(K.bank, bank.list().filter(function (e) { return e.lemma !== lemma; }));
      var c = load(K.cards, {}); delete c[lemma]; save(K.cards, c);
      sync.schedulePush();
    },
    clear: function () { save(K.bank, []); save(K.cards, {}); sync.schedulePush(); },
    count: function () { return bank.list().length; }
  };

  /* ---- FSRS 卡片狀態 ---- */
  var _eng = null;
  function engine() {
    if (!window.FSRS) return null;
    if (!_eng) _eng = FSRS.fsrs(FSRS.generatorParameters({ enable_fuzz: true }));
    return _eng;
  }
  function revive(c) {
    var o = {}; for (var k in c) o[k] = c[k];
    o.due = new Date(c.due);
    if (c.last_review) o.last_review = new Date(c.last_review);
    return o;
  }
  function today() { var d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  var cards = {
    all: function () { return load(K.cards, {}); },
    get: function (lemma) { var c = cards.all()[lemma]; return c ? revive(c) : null; },
    rate: function (lemma, rating) {           // rating: 1=Again 2=Hard 3=Good 4=Easy
      var f = engine(); if (!f) return null;
      var now = new Date();
      var c = cards.get(lemma) || FSRS.createEmptyCard(now);
      var next = f.next(c, now, rating).card;
      var all = cards.all(); all[lemma] = next; save(K.cards, all);
      var lg = load(K.log, {}); lg[today()] = (lg[today()] || 0) + 1; save(K.log, lg);
      sync.schedulePush();
      return next;
    },
    preview: function (lemma) {                // {1:'<1m',2:'10m',3:'1d',4:'4d'}
      var f = engine(); if (!f) return {};
      var now = new Date(), c = cards.get(lemma) || FSRS.createEmptyCard(now), out = {};
      [1, 2, 3, 4].forEach(function (r) {
        out[r] = human(f.next(c, now, r).card.due - now);
      });
      return out;
    },
    queue: function () {                       // 到期復習 + 新卡（未評過分的生詞）
      var now = Date.now(), all = cards.all(), q = [];
      bank.list().forEach(function (e) {
        var c = all[e.lemma];
        if (!c) q.push({ entry: e, state: 'new' });
        else if (new Date(c.due).getTime() <= now) q.push({ entry: e, state: 'due' });
      });
      q.sort(function (a, b) { return (a.state === 'due' ? 0 : 1) - (b.state === 'due' ? 0 : 1); });
      return q;
    },
    dueCount: function () { return cards.queue().length; },
    log: function () { return load(K.log, {}); }
  };
  function human(ms) {
    if (ms < 3600e3) return '<' + Math.max(1, Math.round(ms / 60e3)) + 'm';
    if (ms < 129600e3) return Math.round(ms / 3600e3) + 'h';
    var d = Math.round(ms / 86400e3);
    return d < 30 ? d + 'd' : (d < 365 ? (d / 30).toFixed(1) + 'mo' : (d / 365).toFixed(1) + 'y');
  }

  /* ---- 偏好 ---- */
  var prefs = {
    dict: function (v) { if (v !== undefined) save(K.dict, v); return load(K.dict, 'mw'); },
    dicts: function (v) {     // 多選詞典（閱讀庫浮卡用）；至少一本
      if (v !== undefined && Array.isArray(v) && v.length) save('srsv1.dicts', v);
      var d = load('srsv1.dicts', null);
      return Array.isArray(d) && d.length ? d : [prefs.dict()];
    },
    recent: function (id) {
      var r = load(K.recent, []);
      if (id) { r = [id].concat(r.filter(function (x) { return x !== id; })).slice(0, 8); save(K.recent, r); }
      return r;
    }
  };

  /* ---- 服務器同步（登錄用戶；匿名靜默跳過）---- */
  var sync = {
    state: 'local',
    _t: null,
    schedulePush: function () { clearTimeout(sync._t); sync._t = setTimeout(function () { sync.push(); }, 4000); },
    pull: function () {
      return fetch('/api/srs', { headers: { Accept: 'application/json' } })
        .then(function (r) { if (!r.ok) throw 0; return r.json(); })
        .then(function (d) {
          sync.state = 'synced';
          if (d && d.data) sync.merge(d.data);
          return true;
        }).catch(function () { sync.state = 'local'; return false; });
    },
    push: function () {
      var body = { data: { bank: bank.list(), cards: cards.all(), log: cards.log() }, updated: Date.now() };
      return fetch('/api/srs', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) })
        .then(function (r) { sync.state = r.ok ? 'synced' : 'local'; return r.ok; })
        .catch(function () { sync.state = 'local'; return false; });
    },
    merge: function (remote) {
      var lb = bank.list(), seen = {};
      lb.forEach(function (e) { seen[e.lemma] = 1; });
      (remote.bank || []).forEach(function (e) { if (!seen[e.lemma]) lb.push(e); });
      save(K.bank, lb);
      var lc = cards.all(), rc = remote.cards || {};
      for (var lem in rc) {
        var a = lc[lem], b = rc[lem];
        if (!a || (b.reps || 0) > (a.reps || 0) ||
            ((b.reps || 0) === (a.reps || 0) && new Date(b.due) > new Date(a.due))) lc[lem] = b;
      }
      save(K.cards, lc);
      var ll = cards.log(), rl = remote.log || {};
      for (var d in rl) ll[d] = Math.max(ll[d] || 0, rl[d]);
      save(K.log, ll);
    }
  };

  /* ---- .apkg 導出（自製最小生成器；Anki 庫 schema ver.11）---- */
  var APKG_SCHEMA = "CREATE TABLE col (id integer primary key, crt integer not null, mod integer not null, scm integer not null, ver integer not null, dty integer not null, usn integer not null, ls integer not null, conf text not null, models text not null, decks text not null, dconf text not null, tags text not null);" +
    "CREATE TABLE notes (id integer primary key, guid text not null, mid integer not null, mod integer not null, usn integer not null, tags text not null, flds text not null, sfld text not null, csum integer not null, flags integer not null, data text not null);" +
    "CREATE TABLE cards (id integer primary key, nid integer not null, did integer not null, ord integer not null, mod integer not null, usn integer not null, type integer not null, queue integer not null, due integer not null, ivl integer not null, factor integer not null, reps integer not null, lapses integer not null, left integer not null, odue integer not null, odid integer not null, flags integer not null, data text not null);" +
    "CREATE TABLE revlog (id integer primary key, cid integer not null, usn integer not null, ease integer not null, ivl integer not null, lastIvl integer not null, factor integer not null, time integer not null, type integer not null);" +
    "CREATE TABLE graves (usn integer not null, oid integer not null, type integer not null);" +
    "CREATE INDEX ix_notes_usn on notes (usn); CREATE INDEX ix_cards_usn on cards (usn);" +
    "CREATE INDEX ix_revlog_usn on revlog (usn); CREATE INDEX ix_cards_nid on cards (nid);" +
    "CREATE INDEX ix_cards_sched on cards (did, queue, due); CREATE INDEX ix_revlog_cid on revlog (cid);" +
    "CREATE INDEX ix_notes_csum on notes (csum);";
  function sha1int(s) {
    return crypto.subtle.digest('SHA-1', new TextEncoder().encode(s)).then(function (buf) {
      var h = '', v = new Uint8Array(buf);
      for (var i = 0; i < 4; i++) h += v[i].toString(16).padStart(2, '0');
      return parseInt(h, 16);
    });
  }
  function stripHtml(s) { var d = document.createElement('div'); d.innerHTML = s; return d.textContent || ''; }
  function exportApkg(deckName, notes, filename, libPath) {
    /* notes: [{front, back}]（HTML 字符串） */
    libPath = libPath || 'lib/';
    return initSqlJs({ locateFile: function (f) { return libPath + f; } }).then(function (SQL) {
      var db = new SQL.Database();
      db.run(APKG_SCHEMA);
      var nowMs = Date.now(), nowSec = Math.floor(nowMs / 1000);
      var mid = nowMs, did = nowMs + 1, cmid = nowMs + 2;
      var model = {
        id: mid, name: 'Sanskrit Reader', type: 0, mod: nowSec, usn: -1, sortf: 0, did: did,
        tmpls: [{ name: 'Card 1', ord: 0, qfmt: '{{Front}}',
                  afmt: '{{FrontSide}}<hr id=answer>{{Back}}', bqfmt: '', bafmt: '', did: null }],
        flds: [{ name: 'Front', ord: 0, sticky: false, rtl: false, font: 'Arial', size: 20, media: [] },
               { name: 'Back', ord: 1, sticky: false, rtl: false, font: 'Arial', size: 20, media: [] }],
        css: ".card{font-family:'Noto Serif',Georgia,serif;font-size:22px;text-align:center;color:#2b2722;background:#faf7f0}" +
             ".morph{display:inline-block;background:#f0e6d6;color:#5c3e24;font-size:14px;padding:2px 10px;border-radius:99px;margin:6px 0}" +
             ".gloss{font-size:16px;text-align:left;margin-top:10px;line-height:1.6}" +
             ".ctx{font-size:15px;font-style:italic;color:#6f675b;margin-top:10px}.src{font-size:12px;color:#8a8175;margin-top:6px}",
        latexPre: "\\documentclass[12pt]{article}\n\\special{papersize=3in,5in}\n\\usepackage[utf8]{inputenc}\n\\usepackage{amssymb,amsmath}\n\\pagestyle{empty}\n\\setlength{\\parindent}{0in}\n\\begin{document}\n",
        latexPost: "\\end{document}", latexsvg: false, req: [[0, 'any', [0]]]
      };
      /* 句子填空（cloze）模型：Text 含 {{c1::…}}，Back 為補充說明 */
      var clozeModel = {
        id: cmid, name: 'Sanskrit Cloze', type: 1, mod: nowSec, usn: -1, sortf: 0, did: did,
        tmpls: [{ name: 'Cloze', ord: 0, qfmt: '{{cloze:Text}}',
                  afmt: '{{cloze:Text}}<hr id=answer>{{Back}}', bqfmt: '', bafmt: '', did: null }],
        flds: [{ name: 'Text', ord: 0, sticky: false, rtl: false, font: 'Arial', size: 20, media: [] },
               { name: 'Back', ord: 1, sticky: false, rtl: false, font: 'Arial', size: 20, media: [] }],
        css: model.css + " .cloze{font-weight:bold;color:#7a5230}",
        latexPre: model.latexPre, latexPost: model.latexPost, latexsvg: false, req: [[0, 'any', [0]]]
      };
      var deckDefaults = { mod: nowSec, usn: -1, lrnToday: [0, 0], revToday: [0, 0], newToday: [0, 0],
        timeToday: [0, 0], collapsed: false, browserCollapsed: false, desc: '', dyn: 0, conf: 1,
        extendNew: 10, extendRev: 50 };
      var decks = {};
      decks['1'] = Object.assign({ id: 1, name: 'Default' }, deckDefaults);
      decks[String(did)] = Object.assign({ id: did, name: deckName }, deckDefaults);
      var conf = { nextPos: 1, estTimes: true, activeDecks: [1], sortType: 'noteFld', timeLim: 0,
        sortBackwards: false, addToCur: true, curDeck: 1, newBury: true, newSpread: 0,
        dueCounts: true, curModel: String(mid), collapseTime: 1200 };
      var dconf = { '1': { id: 1, name: 'Default', autoplay: true, timer: 0, replayq: true, mod: 0, usn: 0, maxTaken: 60,
        new: { bury: true, delays: [1, 10], initialFactor: 2500, ints: [1, 4, 7], order: 1, perDay: 20, separate: true },
        lapse: { delays: [10], leechAction: 0, leechFails: 8, minInt: 1, mult: 0 },
        rev: { bury: true, ease4: 1.3, fuzz: 0.05, ivlFct: 1, maxIvl: 36500, minSpace: 1, perDay: 100 } } };
      db.run('INSERT INTO col VALUES (1,?,?,?,11,0,0,0,?,?,?,?,?)',
        [nowSec, nowMs, nowMs, JSON.stringify(conf),
         JSON.stringify((function () { var m = {}; m[String(mid)] = model; m[String(cmid)] = clozeModel; return m; })()),
         JSON.stringify(decks), JSON.stringify(dconf), '{}']);
      var chain = Promise.resolve();
      notes.forEach(function (n, i) {
        chain = chain.then(function () {
          var isCloze = !!n.cloze;
          var first = isCloze ? n.cloze : n.front;
          var sfld = stripHtml(first);
          return sha1int(sfld).then(function (csum) {
            var nid = nowMs + 100 + i * 2, cid = nid + 1;
            var guid = nid.toString(36) + Math.random().toString(36).slice(2, 10);
            db.run('INSERT INTO notes VALUES (?,?,?,?,-1,"",?,?,?,0,"")',
              [nid, guid, isCloze ? cmid : mid, nowSec, first + '\x1f' + (n.back || ''), sfld, csum]);
            db.run('INSERT INTO cards VALUES (?,?,?,0,?,-1,0,0,?,0,0,0,0,0,0,0,0,"")',
              [cid, nid, did, nowSec, i + 1]);
          });
        });
      });
      return chain.then(function () {
        var data = db.export(); db.close();
        var zip = new JSZip();
        zip.file('collection.anki2', data);
        zip.file('media', '{}');
        return zip.generateAsync({ type: 'blob' });
      }).then(function (blob) { saveAs(blob, filename + '.apkg'); return notes.length; });
    });
  }

  /* ---- 全站導航條（靜態頁共用；菜單結構與 base.html 的分組下拉完全對齊，260803 隨 base.html
     的導航重構同步改版——之前是各自維護一份跟 base.html 同步但沒有分組的平鋪清單，
     260803 那次重構只改了 base.html，這裡忘了跟著改，被抓出來了。）---- */
  var NAV_TOP = {   // 登錄後：不分組、常駐可見的項目（進度已經是品牌連結，這裡不重複）
    zh: [], en: [], th: []
  };
  var NAV_GROUPS = [   // 分組下拉，順序/內容對齊 base.html 的 文獻與研究工具/學習練習/關於本站
    { key: 'research',
      label: { zh: '文獻與研究工具', en: 'Library & Research', th: 'คลังเอกสารและเครื่องมือวิจัย' },
      items: {
        zh: [['文獻庫','/library'],['詞典庫','/dictionaries'],['解析閱讀','/reader'],['語義檢索','/search'],
             ['Vidyut 斷詞','/vidyut'],['泰梵借詞','/loanwords'],['吠陀','/vedic'],['佛典','/buddhist'],['文法','/grammar'],['工具介紹','/tools']],
        en: [['Library','/library'],['Dictionaries','/dictionaries'],['Reader','/reader'],['Search','/search'],
             ['Vidyut','/vidyut'],['Thai–Skt','/loanwords'],['Vedic','/vedic'],['Buddhist','/buddhist'],['Grammar','/grammar'],['Study Tools','/tools']],
        th: [['คลังเอกสาร','/library'],['พจนานุกรม','/dictionaries'],['อ่านวิเคราะห์','/reader'],['ค้นหา','/search'],
             ['Vidyut','/vidyut'],['คำยืมสันสกฤต','/loanwords'],['พระเวท','/vedic'],['คัมภีร์พุทธ','/buddhist'],['ไวยากรณ์','/grammar'],['เครื่องมือศึกษา','/tools']]
      } },
    { key: 'learn',
      label: { zh: '學習練習', en: 'Learn & Practice', th: 'เรียนและฝึกฝน' },
      items: {
        zh: [['梵語學堂','/learn/'],['口語梵語課','/spoken'],['膠囊庫','/capsule'],['閱讀庫','/static/reader/'],
             ['生詞本','/static/reader/srs.html'],['詞形操練','/static/reader/drill.html']],
        en: [['Learn','/learn/en/'],['Spoken Sanskrit','/spoken'],['Capsules','/capsule'],['Reading Library','/static/reader/'],
             ['Word bank','/static/reader/srs.html'],['Drill','/static/reader/drill.html']],
        th: [['เรียนสันสกฤต','/learn/th/'],['สันสกฤตภาษาพูด','/spoken'],['บทเรียน','/capsule'],['ห้องอ่าน','/static/reader/'],
             ['คลังคำ','/static/reader/srs.html'],['ฝึกผันรูป','/static/reader/drill.html']]
      } },
    { key: 'about',
      label: { zh: '關於本站', en: 'About This Site', th: 'เกี่ยวกับเว็บนี้' },
      items: {
        zh: [['成果','/achievements'],['成本','/cost'],['進行中','/roadmap'],['理念','/about'],['留言板','/contact'],['AI','/ai-demo']],
        en: [['Achievements','/achievements'],['Cost','/cost'],['Roadmap','/roadmap'],['About','/about'],['Contact','/contact'],['AI','/ai-demo']],
        th: [['ผลงาน','/achievements'],['ต้นทุน','/cost'],['แผนงาน','/roadmap'],['แนวคิด','/about'],['กระดานข้อความ','/contact'],['AI','/ai-demo']]
      } }
  ];
  var NAV_ANON = {  // 未登錄菜單（同 base.html else 分支；AI 展示頁 260803 起需要登入，不放在這裡）
    zh: [['梵語學堂','/learn/'],['工具介紹','/tools'],['閱讀庫','/static/reader/'],['生詞本','/static/reader/srs.html'],['引用與致謝','/credits'],['登錄','/login'],['註冊','/register']],
    en: [['Learn','/learn/en/'],['Study Tools','/tools'],['Reading Library','/static/reader/'],['Word bank','/static/reader/srs.html'],['Cite & Credits','/credits'],['Sign in','/login'],['Register','/register']],
    th: [['เรียนสันสกฤต','/learn/th/'],['เครื่องมือศึกษา','/tools'],['ห้องอ่าน','/static/reader/'],['คลังคำ','/static/reader/srs.html'],['การอ้างอิงและกิตติกรรม','/credits'],['เข้าสู่ระบบ','/login'],['ลงทะเบียน','/register']]
  };
  var NAV_ADMIN_GROUP = {
    label: { zh: '管理', en: 'Admin', th: 'จัดการ' },
    items: {
      zh: [['管理','/admin/'],['內容狀態','/reports/content'],['參考書','/refs']],
      en: [['Admin','/admin/'],['Content status','/reports/content'],['Reference','/refs']],
      th: [['จัดการ','/admin/'],['สถานะเนื้อหา','/reports/content'],['หนังสืออ้างอิง','/refs']]
    }
  };
  var NAV_MYCONTENT = { zh: '我的內容', en: 'My Content', th: 'เนื้อหาของฉัน' };
  var NAV_MESSAGES = { zh: '訊息', en: 'Messages', th: 'ข้อความ' };
  var NAV_PREFS = { zh: '偏好設置', en: 'Preferences', th: 'ตั้งค่า' };
  var NAV_LOGOUT = { zh: '登出', en: 'Log out', th: 'ออกจากระบบ' };
  function whoCached() { return load('srsv1.who', { auth: false, admin: false, name: null, unread: 0 }); }
  function whoRefresh(cb) {
    fetch('/api/whoami', { headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw 0; return r.json(); })
      .then(function (d) {
        var old = JSON.stringify(whoCached());
        localStorage.setItem('srsv1.who', JSON.stringify(d));
        if (JSON.stringify(d) !== old && cb) cb(d);
      }).catch(function () {});
  }
  var LANGS = [['zh','中文'],['en','EN'],['th','ไทย']];
  function langCookie(v) {
    if (v !== undefined) { document.cookie = 'lang=' + v + ';path=/;max-age=31536000;SameSite=Lax'; return v; }
    var m = document.cookie.match(/(?:^|;\s*)lang=(zh|en|th)/);
    return m ? m[1] : null;
  }
  function navbar(ui, activeHref, onLang) {
    if (!document.getElementById('srsnav-css')) {
      var st = document.createElement('style');
      st.id = 'srsnav-css';
      st.textContent =
        '#srsnav{font-family:"Noto Sans","Noto Sans KR",-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang TC",sans-serif}' +
        /* 語言切換併入 sticky 導航條右側（不再單佔頂部一條） */
        '#srsnav .snv-lang{margin-left:auto;display:flex;gap:.2rem;align-items:baseline;font-size:.82rem}' +
        '#srsnav .snv-lang a{color:#8A6D3B;text-decoration:none;padding:.12rem .55rem;border-radius:.4rem;line-height:1.4;cursor:pointer}' +
        '#srsnav .snv-lang a:hover{background:rgba(138,109,59,.12)}' +
        '#srsnav .snv-lang a.on{background:#6E2B2B;color:#fff}' +
        /* 頂欄 = site.css .site-header 同款 */
        '#srsnav .snv-hd{border-bottom:1px solid #E2D7C0;background:linear-gradient(180deg,#FFFDF7,#FBF6EB);position:sticky;top:0;z-index:50}' +
        '#srsnav .snv-bar{max-width:1120px;margin:0 auto;padding:.7rem 1.5rem;display:flex;align-items:baseline;gap:1.4rem;flex-wrap:wrap;row-gap:.15rem}' +
        '#srsnav .snv-brand{text-decoration:none;white-space:nowrap}' +
        '#srsnav .snv-logo{font-size:1.35rem;font-weight:700;letter-spacing:.02em;color:#2E2A23;font-family:"Noto Serif",Georgia,serif}' +
        '#srsnav .snv-sub{font-size:.82rem;color:#7A715F;margin-left:.6rem}' +
        '#srsnav nav{flex-basis:100%;display:flex;align-items:baseline;gap:.85rem;flex-wrap:wrap;row-gap:.15rem}' +
        '#srsnav nav a{text-decoration:none;font-size:.9rem;white-space:nowrap;color:#4A4337;cursor:pointer}' +
        '#srsnav nav a.on{color:#6E2B2B;font-weight:600}' +
        '#srsnav .snv-who{font-size:.9rem;color:#7A715F;white-space:nowrap}' +
        '#srsnav .snv-out{font-size:.85rem;color:#7A715F}' +
        '@media (max-width:1279px){#srsnav .snv-who{display:none}}' +
        '@media (max-width:1080px){#srsnav .snv-sub{display:none}}' +
        /* 分組下拉：跟 site.css 的 .nav-group 同一套寫法(padding-top 撐留白，不用
           margin-top，避免滑鼠從按鈕移到選單途中掉進死區、選單提前收起的 bug）。*/
        '#srsnav .snv-group{position:relative}' +
        '#srsnav .snv-toggle{background:none;border:0;padding:0;margin:0;cursor:pointer;font:inherit;font-size:.9rem;color:#4A4337}' +
        '#srsnav .snv-toggle::after{content:" ▾";font-size:.75em;opacity:.7}' +
        '#srsnav .snv-toggle.on{color:#6E2B2B;font-weight:600}' +
        '#srsnav .snv-dd{display:none;position:absolute;top:100%;left:0;padding-top:.5rem;min-width:180px;z-index:20}' +
        '#srsnav .snv-dd-inner{background:#FFFDF7;border:1px solid #E2D7C0;border-radius:10px;' +
          'box-shadow:0 1px 2px rgba(60,46,24,.06),0 6px 18px rgba(60,46,24,.06);padding:.5rem 0}' +
        '#srsnav .snv-dd a{display:block;padding:.38rem 1rem;font-size:.88rem}' +
        '#srsnav .snv-dd a:hover{background:#FBF6EB}' +
        '#srsnav .snv-group:hover .snv-dd,#srsnav .snv-group:focus-within .snv-dd,#srsnav .snv-group.open .snv-dd{display:block}' +
        '#srsnav .snv-badge{margin-left:.3rem;padding:.05rem .4rem;font-size:.68rem;border-radius:99px;background:#f6ecd5;color:#8a6d1a;border:1px solid #ecd9ad}';
      document.head.appendChild(st);
    }
    var old = document.getElementById('srsnav');
    if (old) old.remove();
    var root = document.createElement('div');
    root.id = 'srsnav';
    var lb = document.createElement('div');
    lb.className = 'snv-lang';
    LANGS.forEach(function (L) {
      var a = document.createElement('a');
      a.textContent = L[1];
      if (L[0] === ui) a.className = 'on';
      a.onclick = function (e) { e.preventDefault(); langCookie(L[0]); if (onLang) onLang(L[0]); };
      lb.appendChild(a);
    });
    var hd = document.createElement('div');
    hd.className = 'snv-hd';
    var bar = document.createElement('div');
    bar.className = 'snv-bar';
    var brand = document.createElement('a');
    brand.href = '/dashboard';
    brand.className = 'snv-brand';
    brand.innerHTML = '<span class="snv-logo">Kosa</span><span class="snv-sub">वाणी · 梵典語料庫</span>';
    bar.appendChild(brand);
    bar.appendChild(lb);
    var nav = document.createElement('nav');
    var who = whoCached();

    function mkLink(label, href) {
      var a = document.createElement('a');
      a.href = href; a.textContent = label;
      if (href === activeHref) a.className = 'on';
      return a;
    }
    function mkGroup(groupDef, itemsByLang) {
      var anyOn = itemsByLang.some(function (it) { return it[1] === activeHref; });
      var g = document.createElement('div');
      g.className = 'snv-group';
      var btn = document.createElement('button');
      btn.type = 'button'; btn.className = 'snv-toggle' + (anyOn ? ' on' : '');
      btn.textContent = groupDef.label[ui] || groupDef.label.zh;
      var dd = document.createElement('div');
      dd.className = 'snv-dd';
      var inner = document.createElement('div');
      inner.className = 'snv-dd-inner';
      itemsByLang.forEach(function (it) { inner.appendChild(mkLink(it[0], it[1])); });
      dd.appendChild(inner);
      g.appendChild(btn); g.appendChild(dd);
      btn.addEventListener('click', function (e) {
        var wasOpen = g.classList.contains('open');
        document.querySelectorAll('#srsnav .snv-group.open').forEach(function (o) { o.classList.remove('open'); });
        if (!wasOpen) { g.classList.add('open'); e.stopPropagation(); }
      });
      return g;
    }

    if (who.auth) {
      NAV_GROUPS.forEach(function (grp) {
        nav.appendChild(mkGroup(grp, grp.items[ui] || grp.items.zh));
      });
      if (who.admin) {
        nav.appendChild(mkGroup(NAV_ADMIN_GROUP, NAV_ADMIN_GROUP.items[ui] || NAV_ADMIN_GROUP.items.zh));
      }
      nav.appendChild(mkLink(NAV_MYCONTENT[ui] || NAV_MYCONTENT.zh, '/me'));
      var msgLink = mkLink(NAV_MESSAGES[ui] || NAV_MESSAGES.zh, '/messages');
      if (who.unread) {
        var b = document.createElement('span');
        b.className = 'snv-badge'; b.textContent = who.unread;
        msgLink.appendChild(b);
      }
      nav.appendChild(msgLink);
      var pf = document.createElement('a');
      pf.href = '/preferences'; pf.textContent = '⚙';
      pf.title = NAV_PREFS[ui] || NAV_PREFS.zh;
      nav.appendChild(pf);
      if (who.name) {
        var w = document.createElement('span');
        w.className = 'snv-who'; w.textContent = who.name;
        nav.appendChild(w);
      }
      var lo = document.createElement('a');
      lo.className = 'snv-out'; lo.textContent = NAV_LOGOUT[ui] || NAV_LOGOUT.zh;
      lo.onclick = function (e) {
        e.preventDefault();
        var f = document.createElement('form');
        f.method = 'post'; f.action = '/logout';
        document.body.appendChild(f); f.submit();
      };
      nav.appendChild(lo);
    } else {
      var items = NAV_ANON[ui] || NAV_ANON.zh;
      items.forEach(function (it) { nav.appendChild(mkLink(it[0], it[1])); });
    }
    document.addEventListener('click', function () {
      document.querySelectorAll('#srsnav .snv-group.open').forEach(function (o) { o.classList.remove('open'); });
    });
    bar.appendChild(nav);
    hd.appendChild(bar);
    root.appendChild(hd);
    document.body.insertBefore(root, document.body.firstChild);
    whoRefresh(function () { navbar(ui, activeHref, onLang); });
  }

  window.SRS = { bank: bank, cards: cards, prefs: prefs, sync: sync, exportApkg: exportApkg,
                 human: human, navbar: navbar, langCookie: langCookie };
})();
