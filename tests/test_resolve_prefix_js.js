/* 260810：驗兩份同一個坑的 resolvePrefix 變體排除 :batch——
   templates/preferences.html 的 resolvePrefix()，跟 static/reader/read.html
   的 rtResolvePrefix()（圓桌快速加入清單用，實測就是這份選中了那個打不通
   的 GPT 席位，比 Fable 交接文件原本點名的兩處還多一個）。

   兩份都活在含 {{ }} Jinja 語法的模板檔案裡，沒辦法像 test_byok_js.js 那樣
   直接 eval 整個檔案。改用正則從**實際出貨的**原始碼裡截出函式定義再 eval
   ——測的是真檔案裡那份，不是複製貼上的影子副本，模板裡的函式簽名或行為
   一改，這裡就會跟著抓到。 */
const fs = require('fs');
const path = require('path');
const SITE = '/Users/asphodelus/Claude/kosa-site';

let pass = 0, fail = 0;
const check = (name, cond, detail) => {
  if (cond) { pass++; console.log(`  PASS  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
  else { fail++; console.log(`  !! FAIL  ${name}${detail !== undefined ? '   [' + detail + ']' : ''}`); }
};

const src = fs.readFileSync(path.join(SITE, 'templates/preferences.html'), 'utf8');
const m = src.match(/function resolvePrefix\(models, prefix\) \{[\s\S]*?\n\}/);
if (!m) { console.log('!! FAIL  在 preferences.html 裡找不到 resolvePrefix() 定義'); process.exit(1); }
eval(m[0]);

const models = [
  { id: 'deepseek/deepseek-v4-pro' },
  { id: 'deepseek/deepseek-v4-pro:free' },
  { id: 'openai/gpt-5.6-terra' },
  { id: 'openai/gpt-5.6-terra:batch' },
];

console.log('── resolvePrefix() 排除任何冒號後綴變體（推薦卡自動選型場景）───');
let r = resolvePrefix(models, 'openai/gpt-5.6-terra');
check('不誤選 :batch 變體', r && r.id !== 'openai/gpt-5.6-terra:batch', r && r.id);
check('正確選中一般版', r && r.id === 'openai/gpt-5.6-terra', r && r.id);

r = resolvePrefix(models, 'deepseek/deepseek-v4-pro');
check(':free 變體存在時，自動選型仍挑一般版（不是 :free）',
      r && r.id === 'deepseek/deepseek-v4-pro', r && r.id);

r = resolvePrefix(models, 'nonexistent/prefix');
check('查無匹配回 null', r === null, r);

console.log('\n── rtResolvePrefix()（read.html 圓桌快速加入）同樣排除 :batch ──');
const rtSrc = fs.readFileSync(path.join(SITE, 'static/reader/read.html'), 'utf8');
const rtM = rtSrc.match(/function rtResolvePrefix\(models,prefix\)\{[\s\S]*?\n\}/);
if (!rtM) { console.log('!! FAIL  在 read.html 裡找不到 rtResolvePrefix() 定義'); process.exit(1); }
eval(rtM[0]);

r = rtResolvePrefix(models, 'openai/gpt-5.6-terra');
check('圓桌快速加入：不誤選 :batch 變體（就是原本抓到的那個壞 GPT 席位）',
      r && r.id !== 'openai/gpt-5.6-terra:batch', r && r.id);
check('圓桌快速加入：正確選中一般版', r && r.id === 'openai/gpt-5.6-terra', r && r.id);

console.log('\n' + '='.repeat(66));
console.log(`通過 ${pass}　失敗 ${fail}`);
process.exit(fail ? 1 : 0);
