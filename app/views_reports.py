"""內容狀態報表（creator／admin 專屬）。

`/reports/content`：把站上全部內容按版權狀態分三類呈現——
① 有問題（已鎖定）② 完全沒問題 ③ 我們自己生成的，外加 ④ 未分類。

**動態生成，不是靜態快照。** 每次請求都重新掃描站上實際存在的內容
（`content.list_dicts()` / `list_books()` / `list_html_books()`、膠囊庫編目），
再逐項對照 `app/inventory.py` 的版權清冊。所以：

- 新上架一本書 → 本頁自動多一行；
- 下架 → 自動少一行；
- 上架了但忘了寫進清冊 → 落進「④ 未分類」區，明着提醒去補判，
  而不是靜悄悄地按「沒問題」處理。

最後一條是這個設計的重點：一份手工維護的靜態清單，漏掉的東西看不出來；
動態對照能把「漏掉」本身變成可見的一行。

⚠ 2026-08-07 補「⑤ 磁碟與清冊落差」的緣由：清冊 fail-closed 修復後，
`content.list_books()` 也改成「先編目才上架」，於是上面四區的資料源本身已經被
編目過濾過一輪——「④ 未分類」現在只照得到「編目了但沒判版權」的，照不到
「連編目都沒有」的。後者反而是更該提醒的那一半（新 OCR 產線落一批書進
CONTENT_ROOT，兩邊都沒登記，於是兩邊都不顯示）。第⑤區因此**繞開
content 層的列表函式，直接 iterdir() 掃 CONTENT_ROOT / DICT_ROOT**，實作在
`inventory.disk_vs_register()`。純診斷，不參與任何存取決策。

權限：`roles.admin_only`——匿名訪客也吃 404（不跳登錄頁），與在版權內容的
待遇一致。不在這裏另做任何身份判斷。
"""
import json

from flask import Blueprint, render_template, g

from . import config, content, inventory
from .roles import admin_only

bp = Blueprint("reports", __name__)


# 分組展示順序：(group_key, i18n 標籤鍵)
_GROUPS = [
    ("dicts",     "rep_g_dicts"),
    ("books",     "rep_g_books"),
    ("html",      "rep_g_html"),
    ("refs",      "rep_g_refs"),
    ("capsule",   "rep_g_capsule"),
    ("resources", "rep_g_resources"),
]


def _row(name, slug, entry):
    return {
        "name": name,
        "slug": slug,
        "basis": entry["basis"],
        "caveat": entry.get("caveat"),
        "status": entry["status"],
    }


def _capsule_rows():
    """膠囊庫：從 capsule_catalog.json 現讀，新增課目自動出現。全部＝我們的原創教材。"""
    path = config.CONTENT_DIR / "capsule_catalog.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        cat = json.load(f)
    lang = g.get("lang", "zh")
    rows = []
    for d in cat.get("docs", []):
        title = d["title"].get(lang) or d["title"].get("zh") or d["slug"]
        gname = (cat.get("groups", {}).get(d.get("group"), {}) or {}).get("zh", d.get("group", ""))
        rows.append(_row(
            title, d["slug"],
            inventory.entry(inventory.AI,
                         f"膠囊庫原創教材（{gname}）——我們自撰、AI 協助三語化，"
                         f"你持版權，依 CC BY-NC-SA 4.0 發布。")))
    return rows


def _collect():
    """掃站上實際內容 → 按 status 分桶。返回 {status: {group_key: [row,…]}}。"""
    buckets = {s: {} for s in
               (inventory.RESTRICTED, inventory.CLEAR, inventory.AI, inventory.UNCLASSIFIED)}

    def put(group, row, force_status=None):
        st = force_status or row["status"]
        buckets[st].setdefault(group, []).append(row)

    # ── 詞典（掃 DICT_ROOT；admin 身份下 list_dicts 不過濾受限項）──
    for d in content.list_dicts():
        put("dicts", _row(d["title"], d["slug"], inventory.lookup("dict", d["slug"])))

    # ── OCR 整書（掃 CONTENT_ROOT）──
    for b in content.list_books():
        put("books", _row(b["title"], b["slug"], inventory.lookup("book", b["slug"])))

    # ── HTML 學習版 ──
    for b in content.list_html_books():
        put("html", _row(b["title"], b["slug"], inventory.lookup("html_book", b["slug"])))

    # ── /refs 語義檢索語料：整個板塊已鎖，故 10 本全列進「已鎖定」區，
    #    每本仍顯示自己的依據（其中 4 本本身已 PD，是隨板塊鎖的）。──
    for slug, entry in inventory.REFS_BOOKS.items():
        put("refs", _row(slug.replace("_", " "), slug, entry),
            force_status=inventory.RESTRICTED)

    # ── 膠囊庫教材 ──
    for row in _capsule_rows():
        put("capsule", row)

    # ── 非 slug 的資源與數據層（第三方許可、自製資產）──
    for r in inventory.RESOURCES:
        put("resources", _row(r["name"], r["key"], r))

    return buckets


@bp.route("/reports/content")
@admin_only
def content_status():
    buckets = _collect()

    # ⑤ 磁碟與清冊落差：上面四區的資料來自 content.list_*()，那些函式 2026-08-07 起
    #    只回「已編目」的項目，所以未編目的東西在上面四區裏是**看不見**的（連「④ 未分類」
    #    也照不到——那一區只能照到「編目了但沒判版權」的）。這一區直接掃原始目錄補上。
    gaps = inventory.disk_vs_register()
    gap_total = sum(len(g["gaps"]) for g in gaps)

    # 分組按固定順序整理，順便統計。
    ordered = {}
    counts = {}
    for status, groups in buckets.items():
        ordered[status] = [(gk, lk, groups[gk]) for gk, lk in _GROUPS if groups.get(gk)]
        counts[status] = sum(len(rows) for rows in groups.values())

    caveats = sum(1 for groups in buckets.values()
                  for rows in groups.values() for r in rows if r["caveat"])

    return render_template(
        "reports_content.html",
        ordered=ordered, counts=counts, caveats=caveats,
        gaps=gaps, gap_total=gap_total,
        S=inventory,   # 模板裏用 S.RESTRICTED / S.CLEAR / S.AI / S.UNCLASSIFIED
    )
