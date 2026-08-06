# -*- coding: utf-8 -*-
"""
給語料庫加一個 deva_samhita 欄位——符合傳統排版連讀習慣的天城體。

問題：現有 deva 欄位是逐詞機械轉寫 iast（本身就是逐詞空格分寫的 sandhi-已生效 IAST）
得出的，所以在 sandhi 已經融合的詞界（如 pāṇḍavāḥ+ca+eva -> pāṇḍavāś caiva）保留了不
該有的空格。傳統排印慣例：前一詞若以輔音收尾 -> 跟下一詞連寫；若以母音/ṃ/ḥ收尾 ->
保留空格。這條規則是確定性的，不需要真的做 sandhi 分析（sandhi 早就在 iast 裏做完了）。

做法：在 IAST 層面按規則合併詞界（不在天城體字符層面直接砍空格，那樣會把 म् + अ
砍成 म्अ 而非正確連寫的 म），合併後整串重新轉寫成天城體，連字/母音符號自動正確。
順便把「/」換成標準 daṇḍa（।）+ 句末補 ॥。

不覆蓋原始 iast/deva/an 欄位——新增 deva_samhita（+ iast_samhita 供除錯／QC 用）。

QC：deva_samhita 轉回 IAST、跟原 iast 兩邊都去空格比對，必須逐字相等（否則說明轉寫
過程有資訊丟失，方案有問題，不能用）。
"""
import json
import re
from pathlib import Path

from aksharamukha import transliterate

VOWEL_OR_NASAL_END = set("aāiīuūṛṝḷḹeēoōṃḥAĀIĪUŪṚṜḶḸEĒOŌMH")  # 詞尾判斷用（含常見大小寫變體）


def ends_in_vowel_or_nasal(word: str) -> bool:
    """詞尾是母音、anusvāra(ṃ)、visarga(ḥ) -> True(該留空格)；輔音收尾 -> False(該連寫)。"""
    w = word.rstrip(".,;:!?\"'")
    if not w:
        return True
    last = w[-1]
    return last in VOWEL_OR_NASAL_END


def join_samhita(iast_text: str) -> str:
    """把 iast 逐詞空格分寫的字串，按輔音收尾就連寫的規則合併回連讀形式。
    daṇḍa（用 "/" 標記）視為硬邊界，兩側絕不合併，並統一換成正式符號。"""
    # 先把 "/" 兩側當作獨立小節處理，段內部才做詞界合併
    segments = re.split(r"\s*/\s*", iast_text.strip())
    out_segments = []
    for seg in segments:
        words = seg.split()
        if not words:
            continue
        joined = [words[0]]
        for w in words[1:]:
            prev = joined[-1]
            if not ends_in_vowel_or_nasal(prev):
                joined[-1] = prev + w  # 連寫：直接黏到前一個詞後面
            else:
                joined.append(w)       # 保留空格
        out_segments.append(" ".join(joined))
    # daṇḍa: 段落之間用單 daṇḍa 分隔，最後一段後補雙 daṇḍa（句末）
    return " । ".join(out_segments) + " ॥"


def round_trip_ok(deva_samhita: str, original_iast: str) -> bool:
    """deva_samhita 轉回 IAST，兩邊都去空格/daṇḍa/標點比對，必須逐字相等。"""
    back = transliterate.process("Devanagari", "IAST", deva_samhita)
    # Aksharamukha 把 daṇḍa/॥ 轉回 IAST 時會變成 "."/".."，一併剝掉
    strip_chars = re.compile(r"[\s।॥/.]+")
    a = strip_chars.sub("", back).lower()
    b = strip_chars.sub("", original_iast).lower()
    return a == b


def process_file(path: Path, text_field: str, out_field_prefix: str = ""):
    data = json.loads(path.read_text(encoding="utf-8"))
    is_list = isinstance(data, list)
    items = data if is_list else data.get("verses", data)

    total = ok = fail = 0
    fails = []
    for item in items:
        src = item.get(text_field)
        if not src:
            continue
        total += 1
        iast_samhita = join_samhita(src)
        deva_samhita = transliterate.process("IAST", "Devanagari", iast_samhita)
        item["iast_samhita"] = iast_samhita
        item["deva_samhita"] = deva_samhita
        if round_trip_ok(deva_samhita, src):
            ok += 1
        else:
            fail += 1
            fails.append((item.get("ref") or item.get("t", "")[:30], src, deva_samhita))

    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{path.name}: {total} 條，往返 QC 過 {ok}，失敗 {fail}")
    if fails:
        print("  失敗樣本（前 10 條）：")
        for ref, src, dv in fails[:10]:
            print(f"    [{ref}] iast={src!r}")
            print(f"           deva_samhita={dv!r}")
    return total, ok, fail


if __name__ == "__main__":
    GITA = Path("/Users/asphodelus/Claude/kosa-site/static/reader/gita_reader.json")
    process_file(GITA, "iast")
