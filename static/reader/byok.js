/* 260805a §3.2：BYOK 引擎解析＋OpenRouter 直呼共用模組。
   read.html 與 preferences.html 共用——解析權必須在前端做（見文件 §3.1）：
   金鑰只存在單一瀏覽器的 localStorage，「解析到 or:claude」這個結論只有在
   有金鑰的那臺設備上才可執行；伺服器讀 user_prefs blob 解析出的結果對一臺
   沒連過 OpenRouter 的設備是廢紙。

   三個函式，全部從既有程式碼提煉（preferences.html 的 translateWithOwnKey），
   不發明新輪子。*/
(function (global) {
  var OR_KEY = 'kosa_or_key';
  var GEMINI_KEY = 'kosa_gemini_key';  // 260805c：自帶 Gemini 免費層金鑰
  var PREF_KEY = 'rdPref';

  function getAiEngines() {
    try { return (JSON.parse(localStorage.getItem(PREF_KEY)) || {}).aiEngines || {}; }
    catch (e) { return {}; }
  }

  // ① 解析鏈：功能專屬 → 用戶主力 → 站方。含設備局部性回退（見 §3.1）。
  // explicitSpec：自訂動作場景——action.engine_spec 優先於 aiEngines[fn]。
  // 260805c：spec 現在有三種——site:gemini／own:gemini（用戶自己的 Gemini
  // 免費層）／or:<model>（OpenRouter）。own:gemini 沒鑰匙時的回退跟 or:*
  // 同一套邏輯（設備局部性——這台瀏覽器沒連過，就落到站方免費層，不報錯）。
  // 260810：正規化——resolvePrefix()／_resolve_model() 修好前，已經有 spec
  // 被誤存成 or:X:batch（OpenRouter 的 Batch API 變體，本站同步呼叫端打不通，
  // 見同日的 :batch 誤選修復）。伺服器端資料庫可以跑一次性腳本修，但這裡存的
  // 是瀏覽器 localStorage，沒有任何伺服器端遷移能碰到它——只能在讀取的當下
  // 順手修掉，下次寫回時就是乾淨值。
  function normalizeSpec(spec) {
    if (typeof spec === 'string' && /^or:.+:batch$/.test(spec)) {
      return spec.slice(0, -6);  // 去掉尾巴的 ':batch'
    }
    return spec;
  }

  function kosaResolveEngine(fn, explicitSpec) {
    var engines = getAiEngines();
    var spec = normalizeSpec(explicitSpec || engines[fn] || engines.default || null);
    if (!spec || spec === 'site:gemini') return { path: 'site' };
    if (spec === 'own:gemini') {
      var gkey = localStorage.getItem(GEMINI_KEY);
      if (!gkey) return { path: 'site', fallback: spec };
      return { path: 'own', key: gkey };
    }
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

  // ④ 260805c：自帶 Gemini 免費層金鑰呼叫——prep.url 是 gemini_client.BASE_URL
  // （不含 key），這裡在瀏覽器端把用戶自己的金鑰用 ?key= 帶上去。回應形狀跟
  // OpenRouter 完全不同（Gemini 原生 generateContent），但回傳給呼叫端的介面
  // 刻意跟 kosaCallOpenRouter 對齊（{text, model, usage:{prompt_tokens,
  // completion_tokens}}），這樣 read.html 的 commit 呼叫不用為兩條路徑分岔寫法。
  async function kosaCallGemini(prep, key) {
    var res = await fetch(prep.url + '?key=' + encodeURIComponent(key), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(prep.body),
    });
    var raw = await res.text();
    var data;
    try { data = JSON.parse(raw); }
    catch (e) { throw new Error('HTTP ' + res.status + '，回應不是 JSON：' + raw.slice(0, 150)); }
    if (!res.ok) {
      throw new Error((data.error && (data.error.message || data.error)) || ('HTTP ' + res.status));
    }
    var cand = (data.candidates || [])[0];
    var reply = cand && cand.content && cand.content.parts && cand.content.parts[0] && cand.content.parts[0].text;
    if (!reply) {
      var reason = (cand && cand.finishReason) || 'unknown';
      throw new Error('Gemini 未返回可用回覆（finishReason=' + reason + '）');
    }
    // ⚠ 上面那句 finishReason 只在「回覆是空的」時才被讀到——成功分支從來不看它。
    // 這裡補上（見本檔案 ③ 上方的說明）。
    var gfr = String((cand && cand.finishReason) || '').toUpperCase();
    var truncated = (gfr === 'MAX_TOKENS');
    var text = reply.trim();
    if (truncated) text = markTruncated(text);
    var um = data.usageMetadata || {};
    return {
      text: text, model: prep.model,
      usage: { prompt_tokens: um.promptTokenCount || 0, completion_tokens: um.candidatesTokenCount || 0 },
      truncated: truncated, finishReason: gfr,
    };
  }

  // ⑤ 260807:雲端朗讀改 BYOK——prep.url 是 gemini_client.TTS_URL(不含
  // key),同 kosaCallGemini 的模式在瀏覽器端帶用戶自己的金鑰。跟文字回覆不同,
  // TTS 回應是裸 PCM(24kHz/16bit/單聲道)base64,瀏覽器 <audio> 不能直接播,
  // 原本 gemini_client._pcm_to_wav 那段「包 WAV 檔頭」邏輯搬到這裡用 JS 重寫
  // ——沒有現成函式庫,44 bytes 的 RIFF/WAVE 檔頭手動組,不是新發明,是照 WAV
  // 格式規格抄的定值。
  function pcmB64ToWavB64(pcmB64, sampleRate, channels, bytesPerSample) {
    sampleRate = sampleRate || 24000; channels = channels || 1; bytesPerSample = bytesPerSample || 2;
    var pcmBinary = atob(pcmB64);
    var pcmLen = pcmBinary.length;
    var pcmBytes = new Uint8Array(pcmLen);
    for (var i = 0; i < pcmLen; i++) pcmBytes[i] = pcmBinary.charCodeAt(i);
    var blockAlign = channels * bytesPerSample;
    var byteRate = sampleRate * blockAlign;
    var buf = new ArrayBuffer(44 + pcmLen);
    var view = new DataView(buf);
    function writeStr(off, s) { for (var j = 0; j < s.length; j++) view.setUint8(off + j, s.charCodeAt(j)); }
    writeStr(0, 'RIFF'); view.setUint32(4, 36 + pcmLen, true); writeStr(8, 'WAVE');
    writeStr(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, channels, true); view.setUint32(24, sampleRate, true);
    view.setUint32(28, byteRate, true); view.setUint16(32, blockAlign, true); view.setUint16(34, bytesPerSample * 8, true);
    writeStr(36, 'data'); view.setUint32(40, pcmLen, true);
    new Uint8Array(buf, 44).set(pcmBytes);
    var wavBytes = new Uint8Array(buf);
    var binary = ''; for (var k = 0; k < wavBytes.length; k++) binary += String.fromCharCode(wavBytes[k]);
    return btoa(binary);
  }

  async function kosaCallGeminiTTS(prep, key) {
    var res = await fetch(prep.url + '?key=' + encodeURIComponent(key), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(prep.body),
    });
    var raw = await res.text();
    var data;
    try { data = JSON.parse(raw); }
    catch (e) { throw new Error('HTTP ' + res.status + '，回應不是 JSON：' + raw.slice(0, 150)); }
    if (!res.ok) {
      throw new Error((data.error && (data.error.message || data.error)) || ('HTTP ' + res.status));
    }
    var cand = (data.candidates || [])[0];
    var inline = cand && cand.content && cand.content.parts && cand.content.parts[0] && cand.content.parts[0].inlineData;
    if (!inline || !inline.data) {
      var reason = (cand && cand.finishReason) || 'unknown';
      throw new Error('Gemini 未返回可用音頻（finishReason=' + reason + '）');
    }
    // 音頻沒辦法「在結尾附一行警告」——一段唸到一半斷掉的梵語聽起來就只是唸完了。
    // 所以 TTS 這條**拒收**（同 gemini_client.synthesize_speech）：拋錯讓 read.html
    // 的 speakText() 退回瀏覽器原生朗讀，換一個容器，不把殘檔冒充成正常音頻。
    if (String((cand && cand.finishReason) || '').toUpperCase() === 'MAX_TOKENS') {
      throw new Error('朗讀音頻被輸出長度上限截斷（finishReason=MAX_TOKENS），已改用瀏覽器內建朗讀');
    }
    return pcmB64ToWavB64(inline.data);
  }

  global.kosaResolveEngine = kosaResolveEngine;
  global.kosaFetchJson = kosaFetchJson;
  global.kosaCallOpenRouter = kosaCallOpenRouter;
  global.kosaCallGemini = kosaCallGemini;
  global.kosaCallGeminiTTS = kosaCallGeminiTTS;
  global.kosaGetAiEngines = getAiEngines;
  global.kosaTruncSentinel = KOSA_TRUNC_SENTINEL;  // 供 read.html 判別重載回來的舊訊息
  global.kosaGetGeminiKey = function () { return localStorage.getItem(GEMINI_KEY); };
})(window);
