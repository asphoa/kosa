/* 階段2b：在 Node 裡載入**實際出貨的** static/reader/byok.js，用階段1 抓回來的
   真實 API 回應當 fetch 的回覆，驗 kosaCallOpenRouter 的截斷偵測，以及
   kosaResolveEngine 的解析鏈。

   只 stub fetch（傳輸），被測的判斷邏輯是檔案裡真正那份。

   260810 Task 1.1 改版：kosaCallGemini／kosaCallGeminiTTS／kosaGetGeminiKey
   已隨 own:gemini（自帶 Gemini 免費層金鑰）整條路徑一起從 byok.js 刪除（見
   app/retired.py），這支測試對應拿掉那兩段的驗證，改為驗證
   kosaResolveEngine() 的新契約：解析不出引擎時一律回 {path:'none',
   reason:'no_engine'|'no_key_this_device'}，不再有 {path:'site'} 這個回退
   分支。 */
const fs = require('fs');
const path = require('path');
const SP = __dirname;
const SITE = '/Users/asphodelus/Claude/kosa-site';

const real = n => JSON.parse(fs.readFileSync(path.join(SP, 'fixtures', n), 'utf8'));
const OR_TRUNC = real('real_openrouter_truncated.json');
const OR_OK    = real('real_openrouter_complete.json');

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

  console.log('\n── 不誤報 ────────────────────────────────────────────');
  NEXT = { choices: [{ message: { content: 'hi' } }] };                 // 沒有 finish_reason
  r = await win.kosaCallOpenRouter(prep, 'k');
  check('OpenRouter finish_reason 缺席 → 不判截斷', r.truncated === false);
  NEXT = { choices: [{ message: { content: 'hi' }, finish_reason: 'stop' }] };
  r = await win.kosaCallOpenRouter(prep, 'k');
  check("finish_reason='stop' → 不判截斷", r.truncated === false);
  NEXT = { choices: [{ message: { content: 'hi' }, finish_reason: 'content_filter' }] };
  r = await win.kosaCallOpenRouter(prep, 'k');
  check("finish_reason='content_filter' → 不判截斷（那是別的失敗）", r.truncated === false);

  console.log('\n── 260810：kosaCallGemini／kosaCallGeminiTTS／kosaGetGeminiKey 已刪除 ──');
  check('window.kosaCallGemini 不再導出', typeof win.kosaCallGemini === 'undefined');
  check('window.kosaCallGeminiTTS 不再導出', typeof win.kosaCallGeminiTTS === 'undefined');
  check('window.kosaGetGeminiKey 不再導出', typeof win.kosaGetGeminiKey === 'undefined');

  console.log('\n── kosaResolveEngine：新契約——沒有引擎時一律 path:\'none\' ──');
  const store = {};
  global.localStorage = {
    getItem: k => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = v; },
  };

  // 260810：正規化已存在 localStorage 裡的壞 :batch spec（既有行為不受影響）。
  store['kosa_or_key'] = 'test-or-key';
  store['rdPref'] = JSON.stringify({ aiEngines: { default: 'or:openai/gpt-5.6-terra:batch' } });
  let eng = win.kosaResolveEngine('general');
  check('壞 spec 正規化：path===or', eng.path === 'or', JSON.stringify(eng));
  check('壞 spec 正規化：model 不帶 :batch', eng.model === 'openai/gpt-5.6-terra', eng.model);

  store['rdPref'] = JSON.stringify({ aiEngines: { default: 'or:openai/gpt-5.6-terra:free' } });
  eng = win.kosaResolveEngine('general');
  check('正常變體（:free）不受影響', eng.model === 'openai/gpt-5.6-terra:free', eng.model);

  // 260810：own:gemini／site:gemini 舊值（伺服器端腳本碰不到瀏覽器
  // localStorage，只能在讀取當下正規化掉）→ 落到「沒指定引擎」分支。
  store['rdPref'] = JSON.stringify({ aiEngines: { default: 'own:gemini' } });
  eng = win.kosaResolveEngine('general');
  check("localStorage 裡的舊 'own:gemini' → path:'none'", eng.path === 'none', JSON.stringify(eng));
  check("reason==='no_engine'", eng.reason === 'no_engine', eng.reason);

  store['rdPref'] = JSON.stringify({ aiEngines: { default: 'site:gemini' } });
  eng = win.kosaResolveEngine('general');
  check("localStorage 裡的舊 'site:gemini' → path:'none'", eng.path === 'none', JSON.stringify(eng));

  // 沒設定任何引擎（沒接過 OpenRouter，也沒選過模型）。
  store['rdPref'] = JSON.stringify({});
  eng = win.kosaResolveEngine('general');
  check("完全沒設定 → path:'none' reason:'no_engine'",
        eng.path === 'none' && eng.reason === 'no_engine', JSON.stringify(eng));

  // 選了 OpenRouter 模型，但這台瀏覽器沒接 OpenRouter 金鑰（設備局部性）。
  store['rdPref'] = JSON.stringify({ aiEngines: { default: 'or:anthropic/claude-sonnet' } });
  store['kosa_or_key'] = null;
  eng = win.kosaResolveEngine('general');
  check("選了 or:* 但這台裝置沒金鑰 → path:'none' reason:'no_key_this_device'",
        eng.path === 'none' && eng.reason === 'no_key_this_device', JSON.stringify(eng));

  console.log('\n' + '='.repeat(60));
  console.log(`通過 ${pass}　失敗 ${fail}`);
  process.exit(fail ? 1 : 0);
})();
