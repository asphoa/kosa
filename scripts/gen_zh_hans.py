"""生成簡體中文（zh-Hans）內容——批量、可重跑，用 OpenCC tw2sp 轉換。

轉換三處：
  1. app/i18n.py 的 STRINGS/STATUS 兩個字典 → 生成 app/i18n_hans.py
  2. content/*.json 裡任何形如 {"zh": "...", "en"/"th": ...} 的字典 → 就地補 "hans" 鍵
  3. content/**/*.md（排除 .en.md / .th.md / .hans.md）→ 產生對應 .hans.md

安全檢查：每次轉換都比對「去掉 CJK 表意文字後的殘餘字元序列」轉換前後是否
逐字元相同——IAST 變音符號、拉丁字母、泰文都不該被動，不同就直接報錯中止，
不吞掉、不繼續跑。

人工校訂：content/hans_overrides.json，格式 {"strings:<key>": "校正文字",
"json:<檔名>:<路徑>": "...", "md:<檔名>": "整篇覆蓋文字"}。每次重跑都是先用
OpenCC 從 zh 重新生成，再套用 overrides 蓋過去——這樣校訂內容不會被下次重跑
洗掉，也不會因為忘記重跑而讓 overrides 跟 zh 原文脫節。

用法：
    .venv/bin/python scripts/gen_zh_hans.py            # 全部跑一次
    .venv/bin/python scripts/gen_zh_hans.py --dry-run  # 只跑安全檢查，不寫檔
"""
import json
import re
import sys
from pathlib import Path

import opencc

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
CONTENT = ROOT / "content"
OVERRIDES_PATH = CONTENT / "hans_overrides.json"

_converter = opencc.OpenCC("tw2sp")

# ---- 260814 全站抽查後彙整：OpenCC tw2sp 詞庫本身判斷錯的替換 ----
# 不是繁簡/兩岸用詞差異，是它自己把詞換錯意思了。八個平行子代理逐篇核對全站
# 內容（39 篇長文＋576 條 UI 字串＋86 條分類目錄）後彙整出以下清單，每一條都
# 確認過：(a) 全站範圍內沒有反例（沒有任何地方「錯詞」才是真正想要的意思），
# (b) 修正後的詞在原文語境裡都說得通。踩到新的一個就往這裡加，不要指望
# OpenCC 自己修。

# 單向替換：輸出裡只要出現「錯詞」，一律換回「正確詞」。
_KNOWN_BAD_SUBSTITUTIONS = {
    "内核": "核心",       # 核心（重點／中心）被換成內核（kernel），全站無一處真的在講作業系統核心
    "模拟": "类比",       # 類比（analogy）被換成模擬（simulate），站上沒有另一處在講模擬
    "本母": "字母",       # 字母（letters）被換成本母（佛學術語 mātṛkā），跟上下文（泰文/梵文字母對應）無關
    "本典": "字典",       # 字典被換成本典（非詞）
    "缺省": "预设",       # 預設當動詞用（不預設⋯）被換成缺省（名詞「默認值」），詞性不合
    "高端": "进阶",       # 進階（advanced）被換成高端（premium/high-end），語域從教學升級跳成商業
    "进程": "程序",       # 程序（application）被換成進程（OS process），僅出現在 GoldenDict 相關內容，語境明確是「軟體」
    "注销": "登出",       # 登出（log out）被換成註銷，在當代中文 UI 裏強烈暗示「刪除帳號」，風險等級不同
    "强调制位": "强调变位",  # 分詞錯誤：「強調」+「變位」被錯拆成「強調」+「調變」（調變＝modulation）
    "粘贴去": "贴上去",     # 分詞錯誤：「貼上去」被拆成「貼上」+「去」時，「上」被吞掉
    "专着": "专著",        # 「著」在「專著」（monograph）裏該轉成「著」，tw2sp 誤判成語氣助詞「着」
    "文档夹": "文件夹",     # 複合詞「文档夹」不是詞，資料夾一律該是「文件夹」
    "智能": "智慧",        # 智慧（prajñā/paññā 的正確譯法）被換成智能（AI 意義的「智能」），站上沒有另一處在講 AI 智能
}
_BAD_SUB_RE = re.compile("|".join(re.escape(k) for k in _KNOWN_BAD_SUBSTITUTIONS))


def _fix_known_bad_substitutions(text: str) -> str:
    return _BAD_SUB_RE.sub(lambda m: _KNOWN_BAD_SUBSTITUTIONS[m.group(0)], text)


# 保護詞：這幾個詞的每個字在繁簡之間字形完全相同（批/次/量 三字兩岸同形），
# 本來就不該被 tw2sp 的詞庫替換動到——但它會雙向亂換（「批次」→「批量」、
# 「批量」→「批次」都各自實測踩到過），單向替換規則在這裡互相矛盾、修不了。
# 做法：轉換前先把這些詞挖成佔位符，轉換完再原樣貼回去，OpenCC 全程碰不到它們。
_PROTECTED_EXACT = ("批次", "批量")


def _protect_exact_terms(text: str) -> tuple[str, dict]:
    """轉換前把保護詞換成 Unicode 私用區字元（U+E000 起）——一般文本不會出現
    這個區段，OpenCC 的轉換表也不含它，能在轉換過程全身而退。"""
    slots = {}
    for i, term in enumerate(_PROTECTED_EXACT):
        if term in text:
            placeholder = chr(0xE000 + i)
            slots[placeholder] = term
            text = text.replace(term, placeholder)
    return text, slots


def _restore_protected_terms(text: str, slots: dict) -> str:
    for placeholder, term in slots.items():
        text = text.replace(placeholder, term)
    return text

# CJK 表意文字（含擴展區），用來做轉換前後的非 CJK 字元一致性檢查
_CJK_RE = re.compile(
    r"[㐀-䶿一-鿿豈-﫿"
    r"\U00020000-\U0002EBEF\U0002F800-\U0002FA1F]"
)


def convert(text: str) -> str:
    if not text:
        return text
    protected_text, slots = _protect_exact_terms(text)
    out = _converter.convert(protected_text)
    out = _restore_protected_terms(out, slots)
    out = _fix_known_bad_substitutions(out)
    before_non_cjk = _CJK_RE.sub("", text)
    after_non_cjk = _CJK_RE.sub("", out)
    if before_non_cjk != after_non_cjk:
        raise RuntimeError(
            "OpenCC 動到了非 CJK 字元，安全檢查未通過，中止：\n"
            f"  轉換前非CJK殘餘：{before_non_cjk!r}\n"
            f"  轉換後非CJK殘餘：{after_non_cjk!r}\n"
            f"  原文：{text!r}"
        )
    return out


def load_overrides() -> dict:
    if OVERRIDES_PATH.exists():
        return json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    return {}


# ---------- 1. STRINGS/STATUS ----------

def gen_strings(overrides: dict, dry_run: bool) -> int:
    sys.path.insert(0, str(ROOT))
    # 直接讀原始碼取 STRINGS/STATUS 字面量，不透過 import app.i18n——
    # 避免拉進 Flask app 的其他依賴，也避免受它自己 merge hans 的邏輯干擾。
    import importlib.util
    spec = importlib.util.spec_from_file_location("_kosa_i18n_raw", APP / "i18n.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    strings, status = mod.STRINGS, mod.STATUS

    count = 0
    hans_strings, hans_status = {}, {}
    for key, m in strings.items():
        zh = m.get("zh")
        if not isinstance(zh, str):
            continue
        override = overrides.get(f"strings:{key}")
        hans_strings[key] = override if override is not None else convert(zh)
        count += 1
    for key, m in status.items():
        zh = m.get("zh")
        if not isinstance(zh, str):
            continue
        override = overrides.get(f"status:{key}")
        hans_status[key] = override if override is not None else convert(zh)
        count += 1

    if not dry_run:
        out_path = APP / "i18n_hans.py"
        lines = [
            '"""簡體中文（zh-Hans）翻譯資料——由 scripts/gen_zh_hans.py 自動生成，不要手改。',
            "重新生成請跑那支腳本；人工校訂放 content/hans_overrides.json，不要改這個檔案。",
            '"""',
            "",
            "STRINGS_HANS = " + _pyrepr_dict(hans_strings),
            "",
            "STATUS_HANS = " + _pyrepr_dict(hans_status),
            "",
        ]
        out_path.write_text("\n".join(lines), encoding="utf-8")
    return count


def _pyrepr_dict(d: dict) -> str:
    items = ",\n    ".join(f"{k!r}: {v!r}" for k, v in d.items())
    return "{\n    " + items + ",\n}"


# ---------- 2. content/*.json ----------

def gen_json_catalogs(overrides: dict, dry_run: bool) -> int:
    count = 0
    for path in sorted(CONTENT.glob("*.json")):
        if path.name == "hans_overrides.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        changed = _walk_and_convert(data, overrides, f"json:{path.name}")
        count += changed
        if changed and not dry_run:
            path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    return count


def _walk_and_convert(obj, overrides: dict, path_prefix: str, json_path: str = "") -> int:
    count = 0
    if isinstance(obj, dict):
        zh = obj.get("zh")
        if isinstance(zh, str) and ("en" in obj or "th" in obj) and "hans" not in obj:
            override_key = f"{path_prefix}:{json_path}"
            override = overrides.get(override_key)
            obj["hans"] = override if override is not None else convert(zh)
            count += 1
        for k, v in obj.items():
            count += _walk_and_convert(v, overrides, path_prefix, f"{json_path}.{k}" if json_path else k)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            count += _walk_and_convert(item, overrides, path_prefix, f"{json_path}[{i}]")
    return count


# ---------- 3. content/**/*.md ----------

def gen_markdown(overrides: dict, dry_run: bool) -> int:
    count = 0
    for path in sorted(CONTENT.rglob("*.md")):
        name = path.name
        if name.endswith(".en.md") or name.endswith(".th.md") or name.endswith(".hans.md"):
            continue
        text = path.read_text(encoding="utf-8")
        override_key = f"md:{path.relative_to(CONTENT).as_posix()}"
        override = overrides.get(override_key)
        hans_text = override if override is not None else convert(text)
        count += 1
        if not dry_run:
            hans_path = path.with_name(path.stem + ".hans.md")
            hans_path.write_text(hans_text, encoding="utf-8")
    return count


def main():
    dry_run = "--dry-run" in sys.argv
    overrides = load_overrides()
    print(f"覆寫檔：{OVERRIDES_PATH} ({'存在，' + str(len(overrides)) + ' 條' if overrides else '尚不存在，全部用 OpenCC 生成'})")

    n1 = gen_strings(overrides, dry_run)
    print(f"STRINGS/STATUS：{n1} 條{'（僅檢查）' if dry_run else ' → app/i18n_hans.py'}")

    n2 = gen_json_catalogs(overrides, dry_run)
    print(f"content/*.json：{n2} 條{'（僅檢查）' if dry_run else ' 已補 hans 鍵'}")

    n3 = gen_markdown(overrides, dry_run)
    print(f"content/**/*.md：{n3} 篇{'（僅檢查）' if dry_run else ' → 已寫出 .hans.md'}")

    print("安全檢查全數通過（非 CJK 字元序列轉換前後逐字元一致）。" if not dry_run else "dry-run 完成，未寫入任何檔案。")


if __name__ == "__main__":
    main()
