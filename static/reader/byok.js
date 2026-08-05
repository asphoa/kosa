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

  // ① 解析鏈：功能專屬 → 用戶主力 → 站方。含設備局部性回退（見 §3.1）。
  // explicitSpec：自訂動作場景——action.engine_spec 優先於 aiEngines[fn]。
  function kosaResolveEngine(fn, explicitSpec) {
    var engines = getAiEngines();
    var spec = explicitSpec || engines[fn] || engines.default || null;
    if (!spec || spec === 'site:gemini') return { path: 'site' };
    if (spec.indexOf('or:') === 0) {
      var key = localStorage.getItem(OR_KEY);
      if (!key) return { path: 'site', fallback: spec };  // 這臺瀏覽器沒金鑰 → 回退
      return { path: 'or', model: spec.slice(3), key: key };
    }
    return { path: 'site', fallback: spec };  // ds:* 等未實作前綴同樣回退站方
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
    var reply = data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content;
    if (!reply) throw new Error('回應沒有可用內容');
    return { text: reply.trim(), model: prep.model, usage: data.usage };
  }

  global.kosaResolveEngine = kosaResolveEngine;
  global.kosaFetchJson = kosaFetchJson;
  global.kosaCallOpenRouter = kosaCallOpenRouter;
  global.kosaGetAiEngines = getAiEngines;
})(window);
