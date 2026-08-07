#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把膠囊庫中/泰/英三版（+ 說明/術語表）轉成 kosa-site capsule 板塊內容 + catalog。
源：Obsidian 000_Claude/30_梵語教學法/{膠囊庫,膠囊庫_TH,膠囊庫_EN}/
出：kosa-site/content/capsule/<slug>.{md,en.md,th.md} + content/capsule_catalog.json
"""
import json, re
from pathlib import Path

OB = Path("/Users/asphodelus/Documents/Obsidian/Asphodelus/000_Claude/30_梵語教學法")
SRC = {"zh": OB / "膠囊庫", "th": OB / "膠囊庫_TH", "en": OB / "膠囊庫_EN"}
OUT = Path(__file__).resolve().parent.parent / "content" / "capsule"
CATALOG = Path(__file__).resolve().parent.parent / "content" / "capsule_catalog.json"

# (中文文件 stem, slug, group) —— slug 用 ASCII 作 URL
MAP = [
    ("L00-揭密課", "L00", "lessons"),
    ("P01-第一類動詞現在式", "P01", "lessons"),
    ("P02-連聲與a詞幹", "P02", "lessons"),
    ("P03-第六類動詞", "P03", "lessons"),
    ("P04-i詞幹", "P04", "lessons"),
    ("P05-第四類動詞與u詞幹", "P05", "lessons"),
    ("P06-ya家族特殊根與中性u詞幹", "P06", "lessons"),
    ("P07-aya家族", "P07", "lessons"),
    ("P08-中動態", "P08", "lessons"),
    ("P09-陰性ā詞幹與前綴", "P09", "lessons"),
    ("P10-被動態", "P10", "lessons"),
    ("P11-未完成過去與ī詞幹陰性", "P11", "lessons"),
    ("結晶課一-W3", "J1", "lessons"),
    ("結晶課二-W5", "J2", "lessons"),
    ("結晶課三-W7", "J3", "lessons"),
    ("積木層研究-高頻即用塊", "blocks", "research"),
    ("眞人原句池-RSS-L1-6", "sentences", "research"),
    ("音變規則攤銷表", "decoder", "research"),
    ("README", "overview", "research"),
]
# 翻譯方法文檔（正文僅中文；標題三語都給，否則列表頁英/泰版會漏翻只剩中文）
METHOD = [
    ("260619-膠囊庫翻譯-泰英雙語-說明", "translation-notes", "method",
     "翻譯說明與校驗記錄", "Translation Notes & Verification Log", "หมายเหตุการแปลและบันทึกการตรวจสอบ"),
    ("260619-膠囊庫翻譯-術語表與凍結規則", "glossary", "method",
     "術語表與凍結規則", "Glossary & Term-Freeze Rules", "อภิธานศัพท์และกฎการตรึงศัพท์"),
]

GROUPS = {
    "lessons":  {"zh": "課程膠囊", "en": "Lesson Capsules", "th": "แคปซูลบทเรียน"},
    "research": {"zh": "研究與附錄", "en": "Research & Appendix", "th": "งานวิจัยและภาคผนวก"},
    "method":   {"zh": "翻譯方法", "en": "Translation Notes", "th": "วิธีการแปล"},
}

def fm_title(text: str):
    """只在開頭 frontmatter 塊內找 title，避免正文 title: 誤匹配。"""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            m = re.search(r"^title:\s*(.+?)\s*$", text[3:end], re.M)
            return m.group(1).strip() if m else None
    return None

OUT.mkdir(parents=True, exist_ok=True)
for f in OUT.glob("*.md"):
    f.unlink()

docs = []
for stem, slug, group in MAP:
    texts = {lang: (SRC[lang] / f"{stem}.md").read_text("utf-8") for lang in ("zh", "th", "en")}
    (OUT / f"{slug}.md").write_text(texts["zh"], "utf-8")
    (OUT / f"{slug}.th.md").write_text(texts["th"], "utf-8")
    (OUT / f"{slug}.en.md").write_text(texts["en"], "utf-8")
    docs.append({"slug": slug, "group": group,
                 "title": {l: fm_title(texts[l]) for l in ("zh", "en", "th")}})

for stem, slug, group, title_zh, title_en, title_th in METHOD:
    zh = (OB / f"{stem}.md").read_text("utf-8")
    (OUT / f"{slug}.md").write_text(zh, "utf-8")
    docs.append({"slug": slug, "group": group,
                 "title": {"zh": title_zh, "en": title_en, "th": title_th}})

CATALOG.write_text(json.dumps({"groups": GROUPS, "docs": docs}, ensure_ascii=False, indent=2), "utf-8")
print(f"生成 {len(docs)} 個 doc → {OUT}")
for d in docs:
    print(f"  {d['slug']:16} [{d['group']:8}] {d['title']['zh']}")
