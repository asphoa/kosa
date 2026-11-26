/* 260810 Task 1.3 / 260811 Task 1.4 補強：驗共用模型選擇器
   static/reader/model_picker.js 的 kosaResolveModelPrefix()——260810 早些時候
   修好的 :batch 排除邏輯（見 templates/preferences.html 舊有的
   resolvePrefix()／static/reader/read.html 舊有的 rtResolvePrefix()）已經
   收斂成這一份單一正本。

   260811 附註（Task 1.4「拿掉 tiering/推薦機制」交接時的判斷）：原本規劃要另開
   一支 tests/test_model_resolution_parity.py，比對 Python 端與 JS 端的
   prefix-resolution 邏輯是否選出同一個模型。Task 1.4 把 app/openai_compat.py
   的 _resolve_model() 改成「沒給 model_id 就是使用者錯誤（ValueError）」，
   刪掉了它原本「沒指定就用前綴在目錄裡自動挑一個」那段邏輯——這意味著
   Python 端現在**沒有**前綴解析邏輯了，前綴解析只剩 kosaResolveModelPrefix
   這一份 JS 實作（read.html 的 RT_QUICKADD_BASE 快速加入清單還在用）。沒有
   對側可比對，「兩邊選出同一個模型」這個 parity 斷言無從成立，硬寫一支
   parity 測試只會變成「JS 測自己」的重複測試。改成把這份既有測試寫得更
   詳盡（更多變體組合、邊界情況），涵蓋 test_model_resolution_parity.py
   原本想涵蓋的案例廣度，只是不跟任何 Python 函式比對。

   跟舊版測試的差異：舊版分別從 preferences.html／read.html 用正則截出各自
   內嵌的函式定義再 eval（那時候是兩份幾乎逐字重複的模板內嵌 JS）。現在
   model_picker.js 是一個獨立的、不含 Jinja 語法的純 script 檔案，直接讀檔
   eval 整個檔案即可——測的是真的出貨檔案，不是複製貼上的影子副本。 */
const fs = require('fs');
const path = require('path');
const SITE = '/Users/asphodelus/Claude/kosa-site';

let pass = 0, fail = 0;
const check = (name, cond, detail) => {
  if (cond) { pass++; console.log(`  PASS  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
  else { fail++; console.log(`  !! FAIL  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
};

const win = {};
global.window = win;
global.fetch = async () => ({ ok: true, json: async () => ({ models: [], sync: {} }) });
eval(fs.readFileSync(path.join(SITE, 'static/reader/model_picker.js'), 'utf8'));

if (typeof win.kosaResolveModelPrefix !== 'function') {
  console.log('!! FAIL  static/reader/model_picker.js 沒有導出 kosaResolveModelPrefix');
  process.exit(1);
}

const models = [
  { id: 'deepseek/deepseek-v4-pro' },
  { id: 'deepseek/deepseek-v4-pro:free' },
  { id: 'openai/gpt-5.6-terra' },
  { id: 'openai/gpt-5.6-terra:batch' },
  // 260811 補：同一模型疊多個變體後綴的情形（:free 之外還有 :thinking），
  // 排除規則是「id 含冒號」，跟變體種類無關，理應一視同仁全部排除。
  { id: 'anthropic/claude-sonnet-5', name: 'Claude Sonnet 5' },
  { id: 'anthropic/claude-sonnet-5:thinking', name: 'Claude Sonnet 5 (thinking)' },
  { id: 'anthropic/claude-sonnet-5:extended', name: 'Claude Sonnet 5 (extended)' },
];

console.log('── kosaResolveModelPrefix() 排除任何冒號後綴變體 ───');
let r = win.kosaResolveModelPrefix(models, 'openai/gpt-5.6-terra');
check('不誤選 :batch 變體', r && r.id !== 'openai/gpt-5.6-terra:batch', r && r.id);
check('正確選中一般版', r && r.id === 'openai/gpt-5.6-terra', r && r.id);

r = win.kosaResolveModelPrefix(models, 'deepseek/deepseek-v4-pro');
check(':free 變體存在時，自動選型仍挑一般版（不是 :free）',
      r && r.id === 'deepseek/deepseek-v4-pro', r && r.id);

r = win.kosaResolveModelPrefix(models, 'nonexistent/prefix');
check('查無匹配回 null', r === null, r);

console.log('\n── 260811 補：更多變體組合與邊界情況 ───');
r = win.kosaResolveModelPrefix(models, 'anthropic/claude-sonnet-5');
check('同一模型疊 :thinking + :extended 兩個變體，仍只選一般版',
      r && r.id === 'anthropic/claude-sonnet-5', r && r.id);

// 只有變體、沒有一般版可選的情況——理應回 null，不該退而求其次選一個帶冒號的。
const onlyVariants = [
  { id: 'mistralai/mistral-large:free' },
  { id: 'mistralai/mistral-large:extended' },
];
r = win.kosaResolveModelPrefix(onlyVariants, 'mistralai/mistral-large');
check('只有變體、沒有一般版可選 → 回 null（不退而求其次選帶冒號的）', r === null, r);

// 空目錄（例如冷啟動還沒同步過）。
r = win.kosaResolveModelPrefix([], 'openai/gpt-5');
check('空模型清單 → 回 null', r === null, r);

// 前綴匹配是子字串起點匹配，不是完整 id 相等——確認長前綴選中最長字母序的那個。
const multiMatch = [
  { id: 'openai/gpt-5-a' }, { id: 'openai/gpt-5-b' }, { id: 'openai/gpt-5-c' },
];
r = win.kosaResolveModelPrefix(multiMatch, 'openai/gpt-5');
check('多個一般版候選時取字母序最後一個（慣例：具名新版通常排序較後）',
      r && r.id === 'openai/gpt-5-c', r && r.id);

console.log('\n── preferences.html／read.html 都不再各自定義同名函式（單一正本）──');
const prefSrc = fs.readFileSync(path.join(SITE, 'templates/preferences.html'), 'utf8');
check('preferences.html 已刪除自己的 resolvePrefix() 定義',
      !/function resolvePrefix\(/.test(prefSrc));
check('preferences.html 引入了 model_picker.js', /model_picker\.js/.test(prefSrc));
// 260811 Task 1.4 附註：preferences.html 刪除 RECOMMENDED_CARDS（策展推薦卡）
// 後，選模型只剩「主力模型狀態行 + 全量可搜尋清單」，不再需要前綴解析——
// 所以這裡不再斷言它一定呼叫 kosaResolveModelPrefix(，只斷言它沒有重新定義
// 一份自己的（重複定義才是這支測試真正要防的事，見 test_no_duplicate_resolvers.py）。

const readSrc = fs.readFileSync(path.join(SITE, 'static/reader/read.html'), 'utf8');
check('read.html 已刪除自己的 rtResolvePrefix() 定義',
      !/function rtResolvePrefix\(/.test(readSrc));
check('read.html 呼叫 kosaResolveModelPrefix(（RT_QUICKADD_BASE 快速加入仍在用）',
      /kosaResolveModelPrefix\(/.test(readSrc));
check('read.html 引入了 model_picker.js', /<script src="model_picker\.js">/.test(readSrc));

console.log('\n' + '='.repeat(66));
console.log(`通過 ${pass}　失敗 ${fail}`);
process.exit(fail ? 1 : 0);
