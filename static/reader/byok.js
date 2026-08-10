/* 260805a §3.2：BYOK 引擎解析＋OpenRouter 直呼共用模組。
   read.html 與 preferences.html 共用——解析權必須在前端做（見文件 §3.1）：
   金鑰只存在單一瀏覽器的 localStorage，「解析到 or:claude」這個結論只有在
   有金鑰的那臺設備上才可執行；伺服器讀 user_prefs blob 解析出的結果對一臺
   沒連過 OpenRouter 的設備是廢紙。

   三個函式，全部從既有程式碼提煉（preferences.html 的 translateWithOwnKey），
   不發明新輪子。*/
(function (global) {
  var OR_KEY = 'kosa_or_key';
  var PREF_KEY = 'rdPref';

  function getAiEngines() {
    try { return (JSON.parse(localStorage.getItem(PREF_KEY)) || {}).aiEngines || {}; }
    catch (e) { return {}; }
  }

  // ① 解析鏈：功能專屬 → 用戶主力 → 無引擎。含設備局部性回退（見 §3.1）。
  // explicitSpec：自訂動作場景——action.engine_spec 優先於 aiEngines[fn]。
  // 260810：站方 site:gemini／用戶自帶 own:gemini 兩條路徑整條退役刪除（站方
  // 金鑰已吊銷，見 app/retired.py）——本函式不再有「回退到站方引擎」這個
  // 分支，只剩 or:*（OpenRouter BYOK）能真的解析出引擎；解析不出來一律回
  // path:'none'，由呼叫端自行決定要顯示什麼措辭（見下方各呼叫端，各自
  // tailored 的錯誤文案，不共用一個通用渲染函式）。
  //
  // 260810：正規化——resolvePrefix()／_resolve_model() 修好前，已經有 spec
  // 被誤存成 or:X:batch（OpenRouter 的 Batch API 變體，本站同步呼叫端打不通，
  // 見同日的 :batch 誤選修復）。伺服器端資料庫可以跑一次性腳本修，但這裡存的
  // 是瀏覽器 localStorage，沒有任何伺服器端遷移能碰到它——只能在讀取的當下
  // 順手修掉，下次寫回時就是乾淨值。同一招用來吃掉已經存在 localStorage 裡的
  // own:gemini／site:gemini 舊值（伺服器端 scripts/retire_gemini_engine_specs.py
  // 修的是資料庫，同樣碰不到瀏覽器 localStorage）——正規化成 null，落到
  // 「沒指定」分支，不是留著一個保證失敗的值。
  function normalizeSpec(spec) {
    if (typeof spec === 'string' && /^or:.+:batch$/.test(spec)) {
      return spec.slice(0, -6);  // 去掉尾巴的 ':batch'
    }
    if (spec === 'own:gemini' || spec === 'site:gemini') return null;
    return spec;
  }

  function kosaResolveEngine(fn, explicitSpec) {
    var engines = getAiEngines();
    var spec = normalizeSpec(explicitSpec || engines[fn] || engines.default || null);
    if (!spec) return { path: 'none', reason: 'no_engine' };
    if (spec.indexOf('or:') === 0) {
      var key = localStorage.getItem(OR_KEY);
      if (!key) return { path: 'none', reason: 'no_key_this_device' };  // 這臺瀏覽器沒金鑰
      return { path: 'or', model: spec.slice(3), key: key };
    }
    return { path: 'none', reason: 'no_engine' };  // ds:* 等未實作前綴同樣無法解析
  }

  // ② 站內 JSON POST 小封裝——text-first parse，同一坑同一藥（見
  // preferences.html translateWithOwnKey 的既有教訓：直接 .json() 在本站自己
  // 回傳非 JSON（CSRF/登入牆/500 錯誤頁都是 HTML）時，會拋出沒有診斷價值的
  // "Unexpected token '<'"）。
  async function kosaFetchJson(url, body) {
    var res = await fetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    var raw = await res.text();
    var data;
    try { data = JSON.parse(raw); }
    catch (e) { throw new Error('站內請求失敗 HTTP ' + res.status + '：' + raw.slice(0, 150)); }
    if (!res.ok) throw new Error(data.message || data.error || ('HTTP ' + res.status));
    return data;
  }

  /* ── 260808：截斷偵測（三處同一個盲點，這是其中一處）──────────────────
     原本 ③④ 兩個函式都只問「reply 是不是空的」，非空就 return，從不看
     finish_reason。於是回覆撞到 max_tokens 上限被腰斬成半句話時，這半句
     會一路暢通地被 commit 進 discussions.db，永久留在學生的討論記錄裡，
     而且長得跟一則正常回覆一模一樣——沒有任何一個環節看得出它不完整。

     兩種回應形狀，兩套欄位名：
       · OpenAI／OpenRouter：choices[0].finish_reason === 'length'
         （OpenRouter 另外會透傳上游原始值 native_finish_reason，Gemini 系
         上游經 OR 時那裡會是 'MAX_TOKENS'——兩個都查，因為不同供應商填哪個
         欄位並不一致）
       · Gemini 原生：candidates[0].finishReason === 'MAX_TOKENS'

     ⚠ 缺席不算截斷：欄位沒填（舊 API／某些代理／串流未完成）時一律當正常，
     寧可漏報也不誤報——誤報會把好回覆擋掉，那只是換一種靜默失敗。 */
  var TRUNC_OPENAI = { 'length': 1, 'max_tokens': 1 };  // 小寫比對

  // ⚠ 必須跟 app/llm_chat.py 的 TRUNCATION_SENTINEL / TRUNCATION_NOTICE 逐字一致
  // ——伺服器 commit 端點用哨兵反查正文，防的是「日後新增 commit 呼叫點忘了帶
  // truncated 旗標」。改措辭要兩邊一起改；只改一邊的後果是反查失效（退回只信
  // 旗標），不是功能壞掉。
  var KOSA_TRUNC_SENTINEL = '⚠️ 回覆在此被模型的輸出長度上限截斷';
  var KOSA_TRUNC_NOTICE = '\n\n' + KOSA_TRUNC_SENTINEL + '，以上內容並不完整。'
    + '／Reply was cut off at the model\'s output-length limit — the text above is incomplete.';

  function markTruncated(text) {
    if (text.indexOf(KOSA_TRUNC_SENTINEL) !== -1) return text;  // 不重複附
    return text + KOSA_TRUNC_NOTICE;
  }

  // ③ OpenRouter 呼叫——同樣的 text-first parse 紀律。
  async function kosaCallOpenRouter(prep, key) {
    var res = await fetch(prep.url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key },
      body: JSON.stringify(prep.body),
    });
    var raw = await res.text();
    var data;
    try { data = JSON.parse(raw); }
    catch (e) { throw new Error('HTTP ' + res.status + '，回應不是 JSON：' + raw.slice(0, 150)); }
    if (!res.ok) throw new Error((data.error && (data.error.message || data.error)) || ('HTTP ' + res.status));
    var choice = (data.choices && data.choices[0]) || null;
    var reply = choice && choice.message && choice.message.content;
    if (!reply) throw new Error('回應沒有可用內容');
    var fr = String((choice && choice.finish_reason) || '').toLowerCase();
    var nfr = String((choice && choice.native_finish_reason) || '').toLowerCase();
    var truncated = !!(TRUNC_OPENAI[fr] || TRUNC_OPENAI[nfr]);
    var text = reply.trim();
    if (truncated) text = markTruncated(text);
    return {
      text: text, model: prep.model, usage: data.usage,
      truncated: truncated, finishReason: fr || nfr || '',
    };
  }

  // 260810：④ kosaCallGemini／⑤ kosaCallGeminiTTS／pcmB64ToWavB64／
  // kosaGetGeminiKey 已刪除——自帶 Gemini 免費層金鑰（own:gemini）整條路徑
  // 退役，雲端朗讀的 BYOK Gemini 分支一併拿掉；read.html 的 speakText() 現在
  // 只剩瀏覽器原生 speechSynthesis 一條路（見該檔案）。

  global.kosaResolveEngine = kosaResolveEngine;
  global.kosaFetchJson = kosaFetchJson;
  global.kosaCallOpenRouter = kosaCallOpenRouter;
  global.kosaGetAiEngines = getAiEngines;
  global.kosaTruncSentinel = KOSA_TRUNC_SENTINEL;  // 供 read.html 判別重載回來的舊訊息
})(window);
