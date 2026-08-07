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
  function kosaResolveEngine(fn, explicitSpec) {
    var engines = getAiEngines();
    var spec = explicitSpec || engines[fn] || engines.default || null;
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
    var um = data.usageMetadata || {};
    return {
      text: reply.trim(), model: prep.model,
      usage: { prompt_tokens: um.promptTokenCount || 0, completion_tokens: um.candidatesTokenCount || 0 },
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
    return pcmB64ToWavB64(inline.data);
  }

  global.kosaResolveEngine = kosaResolveEngine;
  global.kosaFetchJson = kosaFetchJson;
  global.kosaCallOpenRouter = kosaCallOpenRouter;
  global.kosaCallGemini = kosaCallGemini;
  global.kosaCallGeminiTTS = kosaCallGeminiTTS;
  global.kosaGetAiEngines = getAiEngines;
  global.kosaGetGeminiKey = function () { return localStorage.getItem(GEMINI_KEY); };
})(window);
