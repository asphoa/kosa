# -*- coding: utf-8 -*-
"""260811 Task 1.4/1.5：回歸絆線（regression tripwire）——確保「prefix 解析
到底該不該過濾冒號後綴變體」這個坑（260810 修過一次：
app/openai_compat.py._resolve_model 曾經、templates/preferences.html
resolvePrefix()／static/reader/read.html rtResolvePrefix() 都曾各自維護一份
幾乎逐字重複的邏輯，只改了其中一兩處，另一處繼續踩雷）不會在未來某次改動
時，被人在 model_picker.js 之外重新加回一份「看起來很像、其實走鐘了」的
複製品。

做法：grep templates/ 與 static/ 底下所有檔案，找任何形如
`function <可選名稱>[Rr]esolve(Prefix|Model)` 的函式定義，只要出現在
static/reader/model_picker.js 之外的任何檔案，就判定失敗——不需要理解語意，
純粹是「這個名字形狀的函式只准存在一個地方」的機械檢查。

不掃 .py（Python 端已經沒有 prefix 解析邏輯了，_resolve_model 現在直接要求
呼叫端明確指定 model_id，見 tests/test_model_resolution.py 的 260811 改版
說明），也不掃 tests/ 本身（測試檔案裡出現同名字串是在描述/斷言，不是重新
定義一份實作）。"""
import pathlib
import re
import sys

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")

# 掃描範圍：templates/ 與 static/ 底下的 .html / .js（Jinja 模板與純 JS 都要看，
# 260810 之前那個 bug 正是分別藏在一個 .html 模板跟一個純 .js 檔案裡）。
SCAN_DIRS = ["templates", "static"]
SCAN_SUFFIXES = {".html", ".js"}

# 唯一允許定義這個形狀函式的地方——見 app/prompts.py／static/reader/model_picker.js
# 開頭的說明：Task 1.3 把 preferences.html 的 resolvePrefix() 與 read.html 的
# rtResolvePrefix() 收斂成這一份單一正本 kosaResolveModelPrefix()。
ALLOWED = SITE / "static" / "reader" / "model_picker.js"

# 抓「function [任意識別字首碼]resolve(Prefix|Model)(...)」，不分大小寫比對
# resolve 這個字（實際命名都是 camelCase：resolvePrefix/rtResolvePrefix/
# kosaResolveModelPrefix，這裡故意寫寬鬆一點，防的是「換個前綴名字繞過這個
# 檢查」這種形式主義的規避）。
PATTERN = re.compile(r"function\s+\w*[Rr]esolve(?:Prefix|Model)\w*\s*\(")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


offenders = []
scanned = 0
for d in SCAN_DIRS:
    base = SITE / d
    if not base.exists():
        continue
    for p in base.rglob("*"):
        if not p.is_file() or p.suffix not in SCAN_SUFFIXES:
            continue
        scanned += 1
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in PATTERN.finditer(text):
            if p.resolve() == ALLOWED.resolve():
                continue
            line_no = text.count("\n", 0, m.start()) + 1
            offenders.append(f"{p.relative_to(SITE)}:{line_no}: {m.group(0)}")

check(f"掃描了至少一個檔案（掃到 {scanned} 個 .html/.js）", scanned > 0, scanned)
check("model_picker.js 本身確實存在且定義了 kosaResolveModelPrefix（正面對照，防止 PATTERN 本身失效而永遠通過）",
      ALLOWED.exists() and bool(PATTERN.search(ALLOWED.read_text(encoding="utf-8"))),
      str(ALLOWED))
check("templates/ 與 static/ 裡沒有 model_picker.js 之外的 resolve(Prefix|Model) 函式定義",
      not offenders, "; ".join(offenders) if offenders else "")

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
    print("發現重複定義：")
    for o in offenders:
        print("  " + o)
sys.exit(1 if FAIL else 0)
