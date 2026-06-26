# -*- coding: utf-8 -*-
"""
為 static/reader/audio/<book>/ 生成 manifest.json。
read.html 加載時 fetch 此清單；某 verse index 有對應 wav → 顯示 ▶ 按鈕。

當前範圍：Bhagavadgītā 第 2 章 71 節（wav 名 "2-1.wav" … "2-72.wav"）。
擴展時加新書/章僅需追加新的 manifest，read.html 不必改。
"""
import json
from pathlib import Path

READER_ROOT = Path("/Users/asphodelus/Claude/corpus-site/static/reader")

def build_bg_chapter2():
    """從 gita_reader.json 推 BhG 第 2 章 index→wav 映射。"""
    with open(READER_ROOT / "gita_reader.json") as f:
        gita = json.load(f)
    # gita_reader 與 data/Bhagavadgītā.json 一一同序（已驗 675/675 IAST 全等）
    # 故 gita_reader 的 list index = read.html 渲染的 data-i

    verses = {}
    for i, v in enumerate(gita):
        if v.get("ch") != 2:
            continue
        ref = v["ref"]            # 如 "2.47"
        wav = ref.replace(".", "-") + ".wav"  # "2-47.wav"
        verses[str(i)] = wav

    manifest = {
        "book": "Bhagavadgītā",
        "version": "v1-2026-06-14",
        "verses": verses,
    }
    out_dir = READER_ROOT / "audio" / "Bhagavadgītā"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "manifest.json"
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    print(f"寫 {out_path}：{len(verses)} 節 (index {min(int(k) for k in verses)}..{max(int(k) for k in verses)})")
    return out_path

if __name__ == "__main__":
    build_bg_chapter2()
