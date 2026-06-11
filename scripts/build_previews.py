#!/usr/bin/env python3
"""
為每本詞典抽取 `nara`（短 a）的 entry HTML，存成靜態預覽片段。

對 dict_catalog 裡每本詞典：
  - 打開 mdx_source/<slug>/source.txt（MDict 文本格式，塊以單獨一行 `</>` 分隔）
  - 找 headword 行 == 'nara' 且含 <div class="entry"> 的眞·條目塊（homonym 合並）
  - 找不到時 fallback：取文件裡第一個眞·條目塊，並記錄它的 headword
  - 抽出的 HTML 片段（去掉 <link dict.css> 行）存到 corpus-site/static/preview/<slug>.html
  - 輸出 corpus-site/static/preview/_manifest.json（每本：word / is_nara / found）

用法：python3 scripts/build_previews.py
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent                       # corpus-site/
CATALOG = BASE / "content" / "dict_catalog.json"
SRC_ROOT = Path.home() / "Claude/Dictionaries/mdx_source"
OUT_DIR = BASE / "static" / "preview"

TARGET = "nara"                          # 統一預覽詞（短 a）
ENTRY_MARK = '<div class="entry"'        # 眞·條目（非 @@@LINK 重定向）的標誌
LINK_LINE = re.compile(r'^\s*<link\b.*dict\.css.*?/>\s*$', re.I)


def iter_blocks(path: Path):
    """流式產出 (headword, [body_lines])。塊以單獨一行 '</>' 分隔。"""
    headword = None
    body = []
    seen_head = False
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.rstrip("\n")
            if s == "</>":
                if headword is not None:
                    yield headword, body
                headword, body, seen_head = None, [], False
                continue
            if not seen_head:
                # 塊的第一行是 headword（MDict 鍵）
                headword = s
                seen_head = True
            else:
                body.append(s)
        if headword is not None and (body or seen_head):
            yield headword, body


def clean_body(body_lines):
    """去掉 <link dict.css> 行，返回拼好的 HTML（保留 <div class="entry">）。"""
    keep = [ln for ln in body_lines if not LINK_LINE.match(ln)]
    return "\n".join(keep).strip()


def extract(slug: str):
    src = SRC_ROOT / slug / "source.txt"
    if not src.exists():
        return None  # 沒源碼

    nara_blocks = []
    first_entry = None  # (headword, html) fallback
    for headword, body in iter_blocks(src):
        joined = "\n".join(body)
        if ENTRY_MARK not in joined:
            continue  # 跳過 @@@LINK 重定向塊
        if first_entry is None:
            first_entry = (headword, clean_body(body))
        if headword == TARGET:
            nara_blocks.append(clean_body(body))

    if nara_blocks:
        return {"word": TARGET, "is_nara": True, "found": True,
                "html": "\n".join(nara_blocks)}
    if first_entry:
        return {"word": first_entry[0], "is_nara": False, "found": True,
                "html": first_entry[1]}
    return {"word": None, "is_nara": False, "found": False, "html": ""}


def main():
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    slugs = list(catalog["dicts"].keys())
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    manifest = {}
    for i, slug in enumerate(slugs, 1):
        res = extract(slug)
        if res is None:
            print(f"[{i:>2}/{len(slugs)}] {slug:<42} ⚠ 無 source.txt")
            manifest[slug] = {"word": None, "is_nara": False, "found": False}
            continue
        (OUT_DIR / f"{slug}.html").write_text(res["html"], encoding="utf-8")
        manifest[slug] = {"word": res["word"], "is_nara": res["is_nara"],
                          "found": res["found"]}
        tag = "nara" if res["is_nara"] else f"fallback={res['word']}"
        print(f"[{i:>2}/{len(slugs)}] {slug:<42} {tag}")

    (OUT_DIR / "_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    n_nara = sum(1 for v in manifest.values() if v.get("is_nara"))
    print(f"\n完成：{len(slugs)} 本，{n_nara} 本有 nara 詞頭，"
          f"{len(slugs)-n_nara} 本用 fallback。manifest 已寫。")


if __name__ == "__main__":
    main()
