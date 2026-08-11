/* 針對 windowManager.cascadePos() 的純邏輯單元測試——跟 tests/test_resolve_prefix_js.js
   同一種正則截取真實出貨函式、再 eval 進 Node 的手法。只驗算式本身
   （錯落位移、cpBar 開啟時的起點位移、換行 wrap），不碰 DOM/網路。 */
const fs = require('fs');
const SITE = '/Users/asphodelus/Claude/kosa-site';
const html = fs.readFileSync(SITE + '/static/reader/read.html', 'utf8');

const m = html.match(/function cascadePos\(\)\{[\s\S]*?\n  \}/);
if (!m) { console.log('!! FAIL 找不到 cascadePos() 函式定義——read.html 結構可能已變'); process.exit(1); }

let pass = 0, fail = 0;
const check = (name, cond, detail) => {
  if (cond) { pass++; console.log(`  PASS  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
  else { fail++; console.log(`  !! FAIL  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
};

function makeCascadePos(innerWidth, innerHeight, cpBarOpen) {
  global.document = { getElementById: id => id === 'cpBar' ? { classList: { contains: () => cpBarOpen } } : null };
  global.window = { innerWidth, innerHeight };
  // 用跟 windowManager IIFE 一樣的結構：cascadeN 是外層閉包變數，
  // 每呼叫一次遞增，這是真正要驗的「跨呼叫累積狀態」行為。
  const factory = new Function(`
    let cascadeN = 0;
    ${m[0]}
    return cascadePos;
  `);
  return factory();
}

console.log('── 桌面寬度、cpBar 關閉：連續開 5 扇窗，錯落位移遞增 ──');
{
  const cascadePos = makeCascadePos(1400, 900, false);
  const positions = [0,1,2,3,4].map(() => cascadePos());
  const w = Math.min(400, 1400 * 0.92), h = Math.min(900 * 0.72, 640);
  for (let i = 0; i < 5; i++) {
    const expectRight = 16 + i * 28, expectBottom = 16 + i * 28;
    const expectLeft = Math.max(8, 1400 - w - expectRight);
    const expectTop = Math.max(8, 900 - h - expectBottom);
    check(`第 ${i+1} 扇窗 left===${expectLeft}`, positions[i].left === expectLeft, positions[i].left);
    check(`第 ${i+1} 扇窗 top===${expectTop}`, positions[i].top === expectTop, positions[i].top);
  }
  check('確實逐次右移/上移（不是每次都疊在原地）',
    positions[1].left < positions[0].left && positions[1].top < positions[0].top,
    `pos0=${JSON.stringify(positions[0])} pos1=${JSON.stringify(positions[1])}`);
}

console.log('\n── wrap=8：開第 9 扇窗應該繞回跟第 1 扇窗同一個錯落位移 ──');
{
  const cascadePos = makeCascadePos(1400, 900, false);
  const first = [];
  for (let i = 0; i < 9; i++) first.push(cascadePos());
  check('第 9 扇（index 8）跟第 1 扇（index 0）位移相同（8 % 8 === 0）',
    first[8].left === first[0].left && first[8].top === first[0].top,
    `pos0=${JSON.stringify(first[0])} pos8=${JSON.stringify(first[8])}`);
}

console.log('\n── cpBar 開啟時，起點從 16px 往上挪到 72px（避免新窗一出生就被批次播放器擋住）──');
{
  const closed = makeCascadePos(1400, 900, false)();
  const open = makeCascadePos(1400, 900, true)();
  check('cpBar 開啟時第一扇窗的 top 比關閉時更靠上（top 值更小）',
    open.top < closed.top, `closed.top=${closed.top} open.top=${open.top}`);
  const h = Math.min(900 * 0.72, 640);
  check('cpBar 關閉：bottom 錨點是 16px', closed.top === 900 - h - 16);
  check('cpBar 開啟：bottom 錨點是 72px', open.top === 900 - h - 72);
}

console.log('\n── 極窄視窗：不會算出負的/超出邊界的座標（Math.max(8,...) 守門）──');
{
  const cascadePos = makeCascadePos(300, 500, false);
  const pos = cascadePos();
  check('left >= 8', pos.left >= 8, pos.left);
  check('top >= 8', pos.top >= 8, pos.top);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
