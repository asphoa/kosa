#!/usr/bin/env python3
"""重烤 reader 的 .gloss.json —— 保留詞典 body 的 HTML/CDSL 語義標籤（原烘焙器 strip() 把標籤全刪了）。

只重寫 <id>.gloss.json，不碰句子 .json / .byt5.json / .chapters.json / audio。
詞元集來自各 reader .json 裏的 w[].l，與原 build_corpus.py 的詞元集一致（同源 DCS 金標）。
dict.sqlite 的 body 列完整保留原始標籤，故無需重建數據庫。

用法：
  python3 rebake_gloss_html.py            # 全部 272 部
  python3 rebake_gloss_html.py Nala       # 只跑指定文件（試跑）
"""
import json, glob, os, re, sqlite3, sys, shutil

RD = "/Users/asphodelus/Claude/kosa-site/static/reader/data"
DB = "/Users/asphodelus/Claude/Dictionaries/data/dict.sqlite"

# 短鍵 → dict.sqlite 的 dict 全名（與 build_corpus.py / read.html 的 DICTS 完全一致）
# 260804：apte（Apte 1957，在版權，app/inventory.py 列為 RESTRICTED）移出——這份
# .gloss.json 是無登入門檻的靜態預計算包，不能烤進版權詞典。見 read.html 同步移除。
DICTS = [
    ('mw',     'monier_williams_1899'),
    ('mac',    'macdonell_practical_1893'),
    ('her_en', 'huet_heritage_aligned_en'),
    ('her_th', 'huet_heritage_aligned_th'),
    ('cap',    'cappeller_english_1891'),
]

CAP = 12000   # 每部詞典釋義 HTML 上限（六部皆簡明詞典，極少觸發）

def richbody(h: str) -> str:
    """清理但保留語義標籤，供 innerHTML 渲染。"""
    h = h.replace('¦', '')                         # CDSL 頭詞分隔符，去掉
    h = re.sub(r'<lbinfo\b[^>]*/?>', '', h)         # Apte 的隱藏元數據標記
    # Heritage 的 cgi-decl 外鏈（inria.fr 變格表，URL 極長且海量重複）→ 只留性數文字，改 lex 樣式
    h = re.sub(r'<a\b[^>]*class="cgi-decl"[^>]*>(.*?)</a>', r'<span class="lex">\1</span>', h, flags=re.S)
    h = re.sub(r'\s*href="entry://[^"]*"', '', h)   # 站內死鏈 entry:// → 去 href（保留 .xref 樣式、不再導航）
    h = re.sub(r'\s+(?:rel|target)="[^"]*"', '', h) # 清掉殘留的 rel/target 屬性
    h = re.sub(r'[ \t]*\n[ \t]*', ' ', h)           # 換行併為空格（HTML 內聯無意義）
    h = re.sub(r'  +', ' ', h).strip()
    return h

def gloss_html(lm: str, con) -> dict:
    e = {}
    for k, d in DICTS:
        rows = con.execute(
            'SELECT body FROM entries WHERE dict=? AND canonical_key=? LIMIT 8', (d, lm)
        ).fetchall()
        rows += con.execute(
            'SELECT body FROM entries WHERE dict=? AND canonical_key GLOB ? LIMIT 6', (d, lm + '_[0-9]')
        ).fetchall()
        if not rows:
            continue
        parts = [richbody(r[0]) for r in rows if r[0]]
        parts = [p for p in parts if p]
        if not parts:
            continue
        g = ' <span class="gsep">｜</span> '.join(parts)
        if len(g) > CAP:                            # 安全截斷：切到最後一個 '>' 避免斷在標籤中間
            cut = g.rfind('>', 0, CAP)
            g = g[:cut + 1] if cut > 0 else g[:CAP]
        e[k] = g
    return e

def reader_files():
    out = []
    for f in sorted(glob.glob(f"{RD}/*.json")):
        b = os.path.basename(f)
        if b.endswith(('.gloss.json', '.byt5.json', '.chapters.json')) or 'manifest' in b:
            continue
        out.append(f)
    return out

def lemmas_of(path: str):
    data = json.load(open(path, encoding='utf-8'))
    if not isinstance(data, list):
        return []
    s = set()
    for v in data:
        for w in v.get('w', []):
            lm = w.get('l')
            if lm:
                s.add(lm)
    return sorted(s)

def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    files = reader_files()
    if only:
        files = [f for f in files if os.path.basename(f)[:-5] == only or only in os.path.basename(f)]
        if not files:
            print(f"未找到匹配 {only!r} 的 reader 文件"); return

    # 備份現有 gloss.json（只在全量時；試跑不備份）
    if not only:
        bak = f"{RD}/_gloss_backup_260708"
        os.makedirs(bak, exist_ok=True)
        n = 0
        for g in glob.glob(f"{RD}/*.gloss.json"):
            dst = os.path.join(bak, os.path.basename(g))
            if not os.path.exists(dst):
                shutil.copy2(g, dst); n += 1
        print(f"已備份 {n} 個舊 gloss.json → {bak}")

    con = sqlite3.connect(DB)
    grand_lem = grand_hit = 0
    for i, f in enumerate(files, 1):
        tid = os.path.basename(f)[:-5]
        lems = lemmas_of(f)
        gl = {}
        for lm in lems:
            e = gloss_html(lm, con)
            if e:
                gl[lm] = e
        out = f"{RD}/{tid}.gloss.json"
        json.dump(gl, open(out, 'w', encoding='utf-8'), ensure_ascii=False)
        grand_lem += len(lems); grand_hit += len(gl)
        print(f"[{i}/{len(files)}] {tid}: 詞元 {len(lems)}, 有釋義 {len(gl)}  → {os.path.basename(out)}")
    con.close()
    print(f"完成：{len(files)} 部；累計詞元 {grand_lem}，命中釋義 {grand_hit}")

if __name__ == '__main__':
    main()
