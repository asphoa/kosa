#!/usr/bin/env python3
"""印出 Kale《A Higher Sanskrit Grammar》(7th ed. 1931) 指定 § 區段的英文原文。

資料來源：
  - 全書 OCR markdown（Tesseract eng+san，英文正文品質良好；
    內嵌天城體僅 75-85% 準確 —— 不可信，IAST 一律回 content/kale 既有欄位）
    /Volumes/Zeit/Claude/ocr/06_completed/Higher_Sanskrit_Grammar_MR_Kale/
  - § → PDF 頁碼索引（逐頁頁眉 OCR + LIS 骨幹插値，967 節）
    /Users/asphodelus/Claude/kale-thai/section_index.json

以「頁範圍」定位而非「§ 標記正則」——因為 OCR 把 § 認成 इ / I / $ / 8 等多種形,
正則會漏。頁碼索引是獨立來源，比正文標記可靠。

用法:
    python3 scripts/kale_section_source.py 19          # 單節
    python3 scripts/kale_section_source.py 164 165     # 區間
    python3 scripts/kale_section_source.py "§711-§726" # 直接吃 kale_ref 字串
"""
import json
import re
import sys
from pathlib import Path

MD = Path("/Volumes/Zeit/Claude/ocr/06_completed/"
          "Higher_Sanskrit_Grammar_MR_Kale/"
          "Higher_Sanskrit_Grammar_MR_Kale_complete.md")
IDX = Path("/Users/asphodelus/Claude/kale-thai/section_index.json")

# 頁碼索引的實測誤差：對 204 個可直接定位的節做比對，
#   0 頁 97 例、-1 頁 67 例、-2 頁 15 例，尾巴到 -6 頁（集中在 §15-§19 章首壓縮處）。
# 誤差幾乎全是「索引偏大、真正的節在更前面」，故前面補得多、後面補得少。
PAD_BEFORE = 7
PAD_AFTER = 2


def load_index():
    d = json.loads(IDX.read_text(encoding="utf-8"))
    return {int(k): v for k, v in d["section_to_pdf_page"].items()}


def parse_refs(argv):
    """把 argv 解析成 § 號清單。吃 '19' / '164 165' / '§711-§726' / '§47'。"""
    nums = []
    for a in argv:
        nums += [int(x) for x in re.findall(r"\d+", a)]
    if not nums:
        raise SystemExit("未給出 § 號")
    return nums


def page_range(idx, nums):
    lo_sec, hi_sec = min(nums), max(nums)
    known = sorted(idx)
    # 找 <= lo_sec 的最大已知節，和 >= hi_sec 的最小已知節
    lo_candidates = [s for s in known if s <= lo_sec]
    hi_candidates = [s for s in known if s >= hi_sec]
    lo_page = idx[lo_candidates[-1]] if lo_candidates else idx[known[0]]
    hi_page = idx[hi_candidates[0]] if hi_candidates else idx[known[-1]]
    return max(1, lo_page - PAD_BEFORE), hi_page + PAD_AFTER


def extract(p_start, p_end):
    text = MD.read_text(encoding="utf-8")
    marks = [(int(m.group(1)), m.start())
             for m in re.finditer(r"<!-- page (\d+) -->", text)]
    pos = {n: i for n, i in marks}
    start = pos.get(p_start)
    if start is None:
        start = min((i for n, i in marks if n >= p_start), default=0)
    after = [i for n, i in marks if n > p_end]
    end = after[0] if after else len(text)
    return text[start:end]


def main():
    nums = parse_refs(sys.argv[1:])
    idx = load_index()
    p1, p2 = page_range(idx, nums)
    print(f"=== Kale, A Higher Sanskrit Grammar (7th ed. 1931) ===")
    print(f"=== §{min(nums)}-§{max(nums)}  ->  PDF pages {p1}-{p2} ===")
    print("=== OCR: English body reliable; embedded Devanagari NOT reliable ===\n")
    print(extract(p1, p2))


if __name__ == "__main__":
    main()
