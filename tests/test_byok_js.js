/* 階段2b：在 Node 裡載入**實際出貨的** static/reader/byok.js，用階段1 抓回來的
   真實 API 回應當 fetch 的回覆，驗 kosaCallOpenRouter / kosaCallGemini /
   kosaCallGeminiTTS 三個函式的截斷偵測。

   只 stub fetch（傳輸），被測的判斷邏輯是檔案裡真正那份。 */
const fs = require('fs');
const path = require('path');
const SP = __dirname;
const SITE = '/Users/asphodelus/Claude/kosa-site';

const real = n => JSON.parse(fs.readFileSync(path.join(SP, 'fixtures', n), 'utf8'));
const OR_TRUNC = real('real_openrouter_truncated.json');
const OR_OK    = real('real_openrouter_complete.json');
const GEM_TRUNC = real('real_gemini_truncated.json');
const GEM_OK    = real('real_gemini_complete.json');

let pass = 0, fail = 0;
const check = (name, cond, detail) => {
  if (cond) { pass++; console.log(`  PASS  ${name}${detail ? '   [' + detail + ']' : ''}`); }
  else { fail++; console.log(`  !! FAIL  ${name}${detail ? '   [' + detail + ']' : ''}`); }
};

// ── 載入被測檔案 ─────────────────────────────────────────────────────
const win = {};
global.window = win;
global.localStorage = { getItem: () => null, setItem: () => {} };
let NEXT = null;
global.fetch = async () => ({
  ok: true, status: 200, text: async () => JSON.stringify(NEXT),
});
eval(fs.readFileSync(path.join(SITE, 'static/reader/byok.js'), 'utf8'));

const prep = { url: 'https://x/', model: 'test-model', body: {} };

(async () => {
  console.log('\n── kosaCallOpenRouter（真實 finish_reason=' +
    JSON.stringify(OR_TRUNC.choices[0].finish_reason) + '）───────────');
  NEXT = OR_TRUNC;
  let r = await win.kosaCallOpenRouter(prep, 'k');
  check('截斷 → truncated===true', r.truncated === true, 'finishReason=' + r.finishReason);
  check('截斷 → 正文附警告', r.text.indexOf(win.kosaTruncSentinel) !== -1);
  check('截斷 → 原內容保留', r.text.length > 60, r.text.length + ' chars');
  console.log(`        存進 DB 的樣子：…${JSON.stringify(r.text.slice(-90))}`);

  NEXT = OR_OK;
  r = await win.kosaCallOpenRouter(prep, 'k');
  const orOkFr = OR_OK.choices[0].finish_reason;
  check(`對照組（finish_reason=${JSON.stringify(orOkFr)}）→ truncated===${orOkFr === 'length'}`,
    r.truncated === (orOkFr === 'length'), '見下方註記');

  console.log('\n── kosaCallGemini（真實 finishReason=' +
    JSON.stringify(GEM_TRUNC.candidates[0].finishReason) + '）─────────────');
  NEXT = GEM_TRUNC;
  r = await win.kosaCallGemini(prep, 'k');
  check('截斷 → truncated===true', r.truncated === true, 'finishReason=' + r.finishReason);
  check('截斷 → 正文附警告', r.text.indexOf(win.kosaTruncSentinel) !== -1);

  NEXT = GEM_OK;
  r = await win.kosaCallGemini(prep, 'k');
  check('正常（STOP）→ truncated===false', r.truncated === false);
  check('正常 → 不加警告', r.text.indexOf(win.kosaTruncSentinel) === -1);

  console.log('\n── 不誤報 ────────────────────────────────────────────');
  NEXT = { candidates: [{ content: { parts: [{ text: 'hi' }] } }] };   // 沒有 finishReason
  r = await win.kosaCallGemini(prep, 'k');
  check('Gemini finishReason 缺席 → 不判截斷', r.truncated === false);
  NEXT = { choices: [{ message: { content: 'hi' } }] };                 // 沒有 finish_reason
  r = await win.kosaCallOpenRouter(prep, 'k');
  check('OpenRouter finish_reason 缺席 → 不判截斷', r.truncated === false);
  NEXT = { choices: [{ message: { content: 'hi' }, finish_reason: 'stop' }] };
  r = await win.kosaCallOpenRouter(prep, 'k');
  check("finish_reason='stop' → 不判截斷", r.truncated === false);
  NEXT = { choices: [{ message: { content: 'hi' }, finish_reason: 'content_filter' }] };
  r = await win.kosaCallOpenRouter(prep, 'k');
  check("finish_reason='content_filter' → 不判截斷（那是別的失敗）", r.truncated === false);

  console.log('\n── TTS：截斷音頻必須拒收（無法在音頻裡塞警告）───────────');
  NEXT = { candidates: [{ finishReason: 'MAX_TOKENS',
    content: { parts: [{ inlineData: { data: 'AAAA' } }] } }] };
  let threw = null;
  try { await win.kosaCallGeminiTTS(prep, 'k'); } catch (e) { threw = e; }
  check('截斷音頻 → 拋錯（退回瀏覽器朗讀）', threw !== null, threw && threw.message.slice(0, 50));
  NEXT = { candidates: [{ finishReason: 'STOP',
    content: { parts: [{ inlineData: { data: 'AAAA' } }] } }] };
  threw = null;
  try { await win.kosaCallGeminiTTS(prep, 'k'); } catch (e) { threw = e; }
  check('正常音頻 → 不拋錯', threw === null, threw && threw.message);

  console.log('\n── kosaResolveEngine：正規化已存在 localStorage 裡的壞 :batch spec ──');
  // 260810：resolvePrefix() 修好前，已經有人選到 or:X:batch 存進 localStorage
  // 的 aiEngines——伺服器端腳本碰不到瀏覽器的 localStorage，只能在讀取當下
  // 順手修掉（見 byok.js 的 normalizeSpec()）。
  const store = {};
  global.localStorage = {
    getItem: k => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = v; },
  };
  store['kosa_or_key'] = 'test-or-key';
  store['rdPref'] = JSON.stringify({ aiEngines: { default: 'or:openai/gpt-5.6-terra:batch' } });
  let eng = win.kosaResolveEngine('general');
  check('壞 spec 正規化：path===or', eng.path === 'or', JSON.stringify(eng));
  check('壞 spec 正規化：model 不帶 :batch', eng.model === 'openai/gpt-5.6-terra', eng.model);

  store['rdPref'] = JSON.stringify({ aiEngines: { default: 'or:openai/gpt-5.6-terra:free' } });
  eng = win.kosaResolveEngine('general');
  check('正常變體（:free）不受影響', eng.model === 'openai/gpt-5.6-terra:free', eng.model);

  console.log('\n' + '='.repeat(60));
  console.log(`通過 ${pass}　失敗 ${fail}`);
  process.exit(fail ? 1 : 0);
})();
