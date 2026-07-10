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
        css: ".card{font-family:'Gentium Plus',Georgia,serif;font-size:22px;text-align:center;color:#2b2722;background:#faf7f0}" +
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

  /* ---- 全站導航條（靜態頁共用；菜單與 base.html 按登錄態完全一致）---- */
  var NAV = {   // 登錄後菜單（與 base.html nav 完全同序同標籤，2026-06-22 補齊 搜索/參考/教材/成果/成本/進行中；07-03 補 ⚙偏好設置）
    zh: [['進度','/dashboard'],['文獻庫','/library'],['閱讀庫','/static/reader/'],['詞典庫','/dictionaries'],
         ['解析閱讀','/reader'],['語義檢索','/search'],['吠陀','/vedic'],['佛典','/buddhist'],['文法','/grammar'],['參考書','/refs'],['生詞本','/static/reader/srs.html'],
         ['詞形操練','/static/reader/drill.html'],['泰梵借詞','/loanwords'],['教材','/capsule'],['成果','/achievements'],
         ['成本','/cost'],['進行中','/roadmap'],['理念','/about']],
    en: [['Progress','/dashboard'],['Library','/library'],['Reading Library','/static/reader/'],['Dictionaries','/dictionaries'],
         ['Reader','/reader'],['Search','/search'],['Vedic','/vedic'],['Buddhist','/buddhist'],['Grammar','/grammar'],['Reference','/refs'],['Word bank','/static/reader/srs.html'],
         ['Drill','/static/reader/drill.html'],['Thai–Skt','/loanwords'],['Lessons','/capsule'],['Achievements','/achievements'],
         ['Cost','/cost'],['Roadmap','/roadmap'],['About','/about']],
    th: [['ความคืบหน้า','/dashboard'],['คลังเอกสาร','/library'],['ห้องอ่าน','/static/reader/'],['พจนานุกรม','/dictionaries'],
         ['อ่านวิเคราะห์','/reader'],['ค้นหา','/search'],['พระเวท','/vedic'],['คัมภีร์พุทธ','/buddhist'],['ไวยากรณ์','/grammar'],['หนังสืออ้างอิง','/refs'],['คลังคำ','/static/reader/srs.html'],
         ['ฝึกผันรูป','/static/reader/drill.html'],['คำยืมสันสกฤต','/loanwords'],['บทเรียน','/capsule'],['ผลงาน','/achievements'],
         ['ต้นทุน','/cost'],['แผนงาน','/roadmap'],['แนวคิด','/about']]
  };
  var NAV_ANON = {  // 未登錄菜單（同 base.html else 分支）
    zh: [['閱讀庫','/static/reader/'],['生詞本','/static/reader/srs.html'],['引用與致謝','/credits'],['登錄','/login'],['註冊','/register']],
    en: [['Reading Library','/static/reader/'],['Word bank','/static/reader/srs.html'],['Cite & Credits','/credits'],['Sign in','/login'],['Register','/register']],
    th: [['ห้องอ่าน','/static/reader/'],['คลังคำ','/static/reader/srs.html'],['การอ้างอิงและกิตติกรรม','/credits'],['เข้าสู่ระบบ','/login'],['ลงทะเบียน','/register']]
  };
  var NAV_ADMIN = { zh: '管理', en: 'Admin', th: 'จัดการ' };
  var NAV_PREFS = { zh: '偏好設置', en: 'Preferences', th: 'ตั้งค่า' };
  var NAV_LOGOUT = { zh: '登出', en: 'Log out', th: 'ออกจากระบบ' };
  function whoCached() { return load('srsv1.who', { auth: false, admin: false, name: null }); }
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
        '#srsnav{font-family:"Inter",-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}' +
        /* 語言切換併入 sticky 導航條右側（不再單佔頂部一條） */
        '#srsnav .snv-lang{margin-left:auto;display:flex;gap:.2rem;align-items:baseline;font-size:.82rem}' +
        '#srsnav .snv-lang a{color:#8A6D3B;text-decoration:none;padding:.12rem .55rem;border-radius:.4rem;line-height:1.4;cursor:pointer}' +
        '#srsnav .snv-lang a:hover{background:rgba(138,109,59,.12)}' +
        '#srsnav .snv-lang a.on{background:#6E2B2B;color:#fff}' +
        /* 頂欄 = site.css .site-header 同款 */
        '#srsnav .snv-hd{border-bottom:1px solid #E2D7C0;background:linear-gradient(180deg,#FFFDF7,#FBF6EB);position:sticky;top:0;z-index:50}' +
        '#srsnav .snv-bar{max-width:1120px;margin:0 auto;padding:.7rem 1.5rem;display:flex;align-items:baseline;gap:1.4rem;flex-wrap:wrap;row-gap:.15rem}' +
        '#srsnav .snv-brand{text-decoration:none;white-space:nowrap}' +
        '#srsnav .snv-logo{font-size:1.35rem;font-weight:700;letter-spacing:.02em;color:#2E2A23;font-family:"Gentium Plus",Georgia,serif}' +
        '#srsnav .snv-sub{font-size:.82rem;color:#7A715F;margin-left:.6rem}' +
        '#srsnav nav{flex-basis:100%;display:flex;align-items:baseline;gap:.85rem;flex-wrap:wrap;row-gap:.15rem}' +
        '#srsnav nav a{text-decoration:none;font-size:.9rem;white-space:nowrap;color:#4A4337;cursor:pointer}' +
        '#srsnav nav a.on{color:#6E2B2B;font-weight:600}' +
        '#srsnav .snv-who{font-size:.9rem;color:#7A715F;white-space:nowrap}' +
        '#srsnav .snv-out{font-size:.85rem;color:#7A715F}' +
        '@media (max-width:1279px){#srsnav .snv-who{display:none}}' +
        '@media (max-width:1080px){#srsnav .snv-sub{display:none}}';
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
    brand.innerHTML = '<span class="snv-logo">Sanskrit Corpus</span><span class="snv-sub">वाणी · 梵典語料庫</span>';
    bar.appendChild(brand);
    bar.appendChild(lb);
    var nav = document.createElement('nav');
    var who = whoCached();
    var items = (who.auth ? NAV : NAV_ANON)[ui] || (who.auth ? NAV : NAV_ANON).zh;
    items.forEach(function (it) {
      var a = document.createElement('a');
      a.href = it[1]; a.textContent = it[0];
      if (it[1] === activeHref) a.className = 'on';
      nav.appendChild(a);
    });
    if (who.auth) {
      if (who.admin) {
        var ad = document.createElement('a');
        ad.href = '/admin/'; ad.textContent = NAV_ADMIN[ui] || NAV_ADMIN.zh;
        nav.appendChild(ad);
      }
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
    }
    bar.appendChild(nav);
    hd.appendChild(bar);
    root.appendChild(hd);
    document.body.insertBefore(root, document.body.firstChild);
    whoRefresh(function () { navbar(ui, activeHref, onLang); });
  }

  window.SRS = { bank: bank, cards: cards, prefs: prefs, sync: sync, exportApkg: exportApkg,
                 human: human, navbar: navbar, langCookie: langCookie };
})();
