/* 針對 windowManager 的「已開著的窗直接 focus，不重複開」邏輯做純邏輯測試——
   跟 tests/test_resolve_prefix_js.js 同一種正則截取真實出貨函式再 eval 的手法。
   真正的 windowManager 只有一個外部依賴：createDiscussWindow()（會 clone 真實
   DOM）——這裡把它換成一個輕量假 inst（只帶 restack()/focus()/flashHighlight()
   真正會摸到的那幾個 .el 屬性），這樣測的仍是「真的出貨」的 windowManager 本體
   （all/openVerse/openScope/focus/restack 邏輯一字不改），只是把它唯一的 DOM
   依賴换成測試替身,不是把 windowManager 自己的邏輯重寫一遍。 */
const fs = require('fs');
const SITE = '/Users/asphodelus/Claude/kosa-site';
const html = fs.readFileSync(SITE + '/static/reader/read.html', 'utf8');

const m = html.match(/const windowManager=\(function\(\)\{[\s\S]*?\n\}\)\(\);/);
if (!m) { console.log('!! FAIL 找不到 windowManager 定義——read.html 結構可能已變'); process.exit(1); }

let pass = 0, fail = 0;
const check = (name, cond, detail) => {
  if (cond) { pass++; console.log(`  PASS  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
  else { fail++; console.log(`  !! FAIL  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
};

function makeFakeEl() {
  return {
    style: {},
    classList: { toggle(){}, add(){}, remove(){}, contains: () => false },
    querySelector: () => null,
    offsetWidth: 400,
  };
}
let spawnCount = 0;
global.document = { getElementById: () => null };
global.window = { innerWidth: 1400, innerHeight: 900 };
// 真正的 createDiscussWindow() 會 clone 真實 DOM——這裡換成輕量假物件，
// 這是這支測試唯一「不是原始碼」的地方，其餘（all/openVerse/openScope/
// focus/restack/cascadePos）全部是從 read.html 截出來的真實程式碼。
global.createDiscussWindow = () => {
  spawnCount++;
  const inst = { el: makeFakeEl(), kind: null, bookId: null, sentI: null, scope: null, scopeLabel: null };
  // 260811b 真實行為：inst.openVerse(vi) 內部設 inst.bookId=TID（模組層級全域，
  // 讀「目前閱讀器載入哪本書」），不是吃 windowManager.openVerse(bookId,vi) 的
  // bookId 參數——這裡用同一個閉包變數模擬 TID，讓假替身跟真實耦合關係一致
  // （見下方 global.TID 賦值：所有呼叫點都是傳目前 TID 進來，兩者理應永遠相等）。
  inst.openVerse = (vi) => { inst.kind = 'verse'; inst.bookId = global.TID; inst.sentI = vi; };
  inst.openScope = (scope, items, label) => {
    inst.kind = 'scope'; inst.scope = scope; inst.scopeLabel = label;
    inst.bookId = (items[0] && items[0].book_id) || '';
  };
  inst.applyI18n = () => {};
  inst.close = () => {};
  return inst;
};

const windowManager = eval('(' + m[0].replace('const windowManager=', '').replace(/;\s*$/, '') + ')');

// 260811b：所有真實呼叫點（verse 討論按鈕的點擊處理）都是
// windowManager.openVerse(TID, vi)——bookId 參數本來就等於當時的全域 TID
// （目前閱讀器載入哪本書；UI 上沒有「開別本書某句」這種入口）。這裡用
// global.TID 模擬,每次呼叫前先設成跟傳進去的 bookId 一致,如實反映這個
// 呼叫慣例,不是幫真實程式碼掩蓋問題。
console.log('── openVerse：同一本書同一句，第二次呼叫應該 focus 既有窗，不新開 ──');
{
  global.TID = 'bhagavad_gita';
  const w1 = windowManager.openVerse('bhagavad_gita', 5);
  check('第一次呼叫真的建立了一扇新窗', spawnCount === 1, spawnCount);
  const w2 = windowManager.openVerse('bhagavad_gita', 5);
  check('第二次呼叫同一句，回傳同一個實例（不是新建）', w1 === w2);
  check('第二次呼叫沒有再建新窗（spawnCount 仍是 1）', spawnCount === 1, spawnCount);
}

console.log('\n── openVerse：不同句，應該各自開一扇 ──');
{
  const before = spawnCount;
  const w3 = windowManager.openVerse('bhagavad_gita', 6);
  check('不同句號 → 真的新開一扇', spawnCount === before + 1, spawnCount);
  const w1again = windowManager.openVerse('bhagavad_gita', 5);
  check('原本第 5 句那扇窗還在，不受影響', w1again.sentI === 5);
}

console.log('\n── openVerse：同一句號、不同書，不該被誤判成同一扇 ──');
{
  const before = spawnCount;
  global.TID = 'another_book';
  windowManager.openVerse('another_book', 5);
  check('bookId 不同 → 視為不同窗，真的新開一扇', spawnCount === before + 1, spawnCount);
}

console.log('\n── openScope：同 scope + 同 book + 同 label 視為同一扇 ──');
{
  const before = spawnCount;
  const s1 = windowManager.openScope('chapter', [{kind:'canon',book_id:'bhagavad_gita',s:0,n:10,label:'第一章'}], '第一章', '第一章');
  check('第一次呼叫真的建立了一扇新窗', spawnCount === before + 1, spawnCount);
  const s2 = windowManager.openScope('chapter', [{kind:'canon',book_id:'bhagavad_gita',s:0,n:10,label:'第一章'}], '第一章', '第一章');
  check('相同 scope/book/label 第二次呼叫 → focus 既有窗，不新開', s1 === s2 && spawnCount === before + 1, spawnCount);
  const s3 = windowManager.openScope('chapter', [{kind:'canon',book_id:'bhagavad_gita',s:10,n:10,label:'第二章'}], '第二章', '第二章');
  check('不同 label（第二章）→ 視為不同窗，真的新開', s3 !== s1 && spawnCount === before + 2, spawnCount);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
