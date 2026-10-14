"""眞實發票台賬——成本頁「花了多少錢」那一側的唯一數據來源。

每筆記錄都能對應到 content/invoices/<vendor>/<file> 底下的一份原始 PDF。
金額、日期均取自發票本身（pdftotext 核對過），不是估算。
"""

# 供應商分類色——260821 用 dataviz 驗證器（OKLab CVD 模擬）重校過：
# 亮度帶 L 0.43–0.77、彩度 C≥0.10、相鄰對 CVD ΔE≥8、常視力 ΔE≥15、對底色 ≥3:1 全過。
# 相鄰性以 STACK_ORDER 為準；改色或改順序後須重跑驗證器，不要憑眼睛調。
VENDOR_COLORS = {
    "anthropic": "#AE4340",   # 磚紅（承站方主色紅棕色相）
    "deepseek": "#2E6FB8",    # 藍
    "openrouter": "#B48230",  # 赭金
    "ovh": "#256E3F",         # 深綠
    "perplexity": "#8A70D6",  # 紫
}

# 堆疊圖／圖例的固定順序。刻意不按金額排：金額會隨時間變動，
# 若順序跟着變，色段會跳位、相鄰色對的 CVD 驗證也會失效。
STACK_ORDER = ["anthropic", "deepseek", "openrouter", "ovh", "perplexity"]

VENDORS = {
    "anthropic": {
        "name": "Anthropic",
        "note": {
            "zh": "Claude Pro／Max 訂閱（按月）",
            "en": "Claude Pro / Max subscription (monthly)",
            "th": "การสมัครสมาชิก Claude Pro/Max (รายเดือน)",
        },
        "currency": "USD",
        "billing": "monthly",
        "invoices": [
            {"id": "BK4EELCO-0001", "date": "2026-04-23", "amount": 21.40,
             "desc": {"zh": "Claude Pro 月費", "en": "Claude Pro", "th": "Claude Pro รายเดือน"},
             "file": "Invoice-BK4EELCO-0001.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0002", "date": "2026-05-14", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0002.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0003", "date": "2026-05-18", "amount": 210.34,
             "desc": {"zh": "升級為 Max 方案（含未用 Pro 餘額折抵）",
                      "en": "Upgrade to Max plan (net of unused Pro credit)",
                      "th": "อัปเกรดเป็นแผน Max (หักส่วนที่เหลือของ Pro)"},
             "file": "Invoice-BK4EELCO-0003.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0004", "date": "2026-06-18", "amount": 214.00,
             "desc": {"zh": "Max 方案月費", "en": "Max plan monthly", "th": "แผน Max รายเดือน"},
             "file": "Invoice-BK4EELCO-0004.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0005", "date": "2026-07-09", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0005.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0006", "date": "2026-07-09", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0006.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0007", "date": "2026-07-12", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0007.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0008", "date": "2026-07-18", "amount": 214.00,
             "desc": {"zh": "Max 方案月費", "en": "Max plan monthly", "th": "แผน Max รายเดือน"},
             "file": "Invoice-BK4EELCO-0008.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "BK4EELCO-0009", "date": "2026-08-18", "amount": 214.00,
             "desc": {"zh": "Max 方案月費", "en": "Max plan monthly", "th": "แผน Max รายเดือน"},
             "file": "Invoice-BK4EELCO-0009.pdf", "settled": False, "payer": "Asphodelus"},
        ],
    },
    "ovh": {
        "name": "OVHcloud",
        "note": {
            "zh": "RISE-1 專屬伺服器（按月）",
            "en": "RISE-1 dedicated server (monthly)",
            "th": "เซิร์ฟเวอร์เฉพาะ RISE-1 (รายเดือน)",
        },
        "currency": "USD",
        "billing": "monthly",
        "invoices": [
            {"id": "ASIA408142", "date": "2026-07-31", "amount": 89.00,
             "desc": {"zh": "RISE-1 伺服器租用", "en": "RISE-1 server rental", "th": "ค่าเช่าเซิร์ฟเวอร์ RISE-1"},
             "file": "Invoice_ASIA408142.pdf", "settled": False, "payer": "Asphodelus"},
        ],
    },
    "deepseek": {
        "name": "DeepSeek",
        "note": {
            "zh": "API 按量計費（翻譯異源校對）",
            "en": "Pay-as-you-go API (cross-check proofreading)",
            "th": "API แบบจ่ายตามการใช้งาน (ตรวจทานข้ามแหล่ง)",
        },
        "currency": "CNY",
        "fx_to_usd": 7.1,
        "billing": "metered",
        "invoices": [
            {"id": "26332000006657722296", "date": "2026-08-02", "amount": 690.00,
             "desc": {"zh": "技術服務費（電子發票）", "en": "Technical service fee (e-fapiao)",
                      "th": "ค่าบริการทางเทคนิค (ใบกำกับภาษีอิเล็กทรอนิกส์)"},
             "file": "20260802_个人_26332000006657722296_690.00.pdf", "settled": False, "payer": "Asphodelus"},
        ],
    },
    "openrouter": {
        "name": "OpenRouter",
        "note": {
            "zh": "API 額度儲值",
            "en": "API credit top-up",
            "th": "เติมเครดิต API",
        },
        "currency": "USD",
        "billing": "metered",
        "invoices": [
            {"id": "5SL6RUPC-0003", "date": "2026-04-16", "amount": 5.83,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0003.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "5SL6RUPC-0002", "date": "2026-07-03", "amount": 5.80,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0002.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "5SL6RUPC-0005", "date": "2026-07-19", "amount": 10.80,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0005.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "5SL6RUPC-0004", "date": "2026-08-02", "amount": 21.10,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0004.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "5SL6RUPC-0006", "date": "2026-08-07", "amount": 10.80,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0006.pdf", "settled": False, "payer": "Asphodelus"},
            {"id": "5SL6RUPC-0007", "date": "2026-08-14", "amount": 10.80,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0007.pdf", "settled": False, "payer": "Asphodelus"},
        ],
    },
    "perplexity": {
        "name": "Perplexity",
        "note": {
            "zh": "Perplexity Pro 訂閱（年繳，含教育折扣）",
            "en": "Perplexity Pro subscription (annual, education discount)",
            "th": "การสมัครสมาชิก Perplexity Pro (รายปี, ส่วนลดการศึกษา)",
        },
        "currency": "USD",
        "billing": "annual",
        "invoices": [
            {"id": "IWRBRG75-0002", "date": "2026-05-08", "amount": 108.88,
             "desc": {"zh": "Perplexity Pro 年費（原價$200，教育折扣5折，含紐約州稅）",
                      "en": "Perplexity Pro annual (list $200, 50% education discount, incl. NY tax)",
                      "th": "Perplexity Pro รายปี (ราคาปกติ $200, ส่วนลดการศึกษา 50%, รวมภาษี NY)"},
             "file": "Invoice-IWRBRG75-0002.pdf", "settled": False, "payer": "Asphodelus"},
        ],
    },
}

# 加新供應商時容易忘記同步 STACK_ORDER，導致 monthly_series() 在 by_vendor[key] 炸 KeyError——
# 啟動時就炸比頁面 500 早，而且不會靜默漏掉某家供應商的月度數據。
assert set(STACK_ORDER) == set(VENDORS), \
    f"STACK_ORDER 與 VENDORS 不同步：{set(STACK_ORDER) ^ set(VENDORS)}"


def vendor_total_usd(key: str) -> float:
    v = VENDORS[key]
    fx = v.get("fx_to_usd", 1.0)
    return round(sum(inv["amount"] for inv in v["invoices"]) / fx, 2)


def grand_total_usd() -> float:
    return round(sum(vendor_total_usd(k) for k in VENDORS), 2)


def vendor_summary():
    """成本頁「供應商構成」合併表用：每家一行，含佔比、計費型態與月度等效（run_rate 併入）。"""
    grand = grand_total_usd()
    rr = {r["key"]: r for r in run_rate()["per_vendor"]}
    rows = []
    for key, v in VENDORS.items():
        total = vendor_total_usd(key)
        rows.append({
            "key": key,
            "name": v["name"],
            "note": v["note"],
            "color": VENDOR_COLORS.get(key, "#999"),
            "billing": v.get("billing", "metered"),
            "n_invoices": len(v["invoices"]),
            "total_usd": total,
            "currency": v["currency"],
            "native_total": round(sum(inv["amount"] for inv in v["invoices"]), 2),
            "pct_of_total": round(total / grand * 100, 1) if grand else 0,
            "monthly_equiv": rr[key]["monthly_equiv"] if key in rr else None,
            "basis": rr[key]["basis"] if key in rr else None,
        })
    rows.sort(key=lambda r: r["total_usd"], reverse=True)
    return rows


def _month_key(date_str: str) -> str:
    return date_str[:7]


def _months_between(start_key: str, end_key: str) -> int:
    """兩個 'YYYY-MM' 之間相隔幾個月（含頭尾），start 不晚於 end。"""
    y1, m1 = (int(x) for x in start_key.split("-"))
    y2, m2 = (int(x) for x in end_key.split("-"))
    return (y2 - y1) * 12 + (m2 - m1) + 1


def _all_invoices():
    """展平成單一列表，每筆帶上 vendor_key 與已換算 USD 金額。"""
    out = []
    for key, v in VENDORS.items():
        fx = v.get("fx_to_usd", 1.0)
        for inv in v["invoices"]:
            out.append({
                "vendor_key": key,
                "vendor_name": v["name"],
                "date": inv["date"],
                "amount_usd": round(inv["amount"] / fx, 2),
            })
    out.sort(key=lambda i: i["date"])
    return out


PAYER_OPTIONS = ["Asphodelus", "Fund"]


def _ledger_overrides():
    """讀 cost_ledger_status 表：{invoice_id: {"settled": bool, "payer": str}}。

    這張表只存「哪些發票被改過」，不是每筆發票都有一列——沒改過的用
    cost_data.py 裡寫死的預設值（settled=False, payer="Asphodelus"），
    改過一次才會在這裡出現一列並從此蓋過預設值。
    """
    from . import db
    conn = db.get_db()
    try:
        rows = conn.execute("SELECT invoice_id, settled, payer FROM cost_ledger_status").fetchall()
    finally:
        conn.close()
    return {r["invoice_id"]: {"settled": bool(r["settled"]), "payer": r["payer"]} for r in rows}


def set_ledger_status(invoice_id: str, settled: bool, payer: str) -> None:
    """網頁下拉選單寫入的唯一入口——結算狀態／付款人的資料落在 kosa.db（appdata，
    可寫），不落在這個檔案（app 目錄，正式環境唯讀）。"""
    if payer not in PAYER_OPTIONS:
        raise ValueError(f"payer 必須是 {PAYER_OPTIONS} 之一，收到 {payer!r}")
    from . import db
    from datetime import datetime, timezone
    conn = db.get_db()
    try:
        with conn:
            conn.execute(
                "INSERT INTO cost_ledger_status (invoice_id, settled, payer, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(invoice_id) DO UPDATE SET "
                "settled=excluded.settled, payer=excluded.payer, updated_at=excluded.updated_at",
                (invoice_id, int(settled), payer, datetime.now(timezone.utc).isoformat()),
            )
    finally:
        conn.close()


def ledger_months():
    """頁面第一眼那張逐筆台賬：按月分組（新月在前，月內新在前），每月帶小計。

    回傳 [{"month": "2026-08", "subtotal_usd": float, "rows": [...]}, ...]；
    row 帶 desc（多語 dict）與原幣金額，讓表格自己能講清楚每筆是什麼。
    settled/payer 先看 cost_ledger_status 表的覆蓋值，沒有才落回 cost_data.py 預設。
    """
    overrides = _ledger_overrides()
    flat = []
    for key, v in VENDORS.items():
        fx = v.get("fx_to_usd", 1.0)
        for inv in v["invoices"]:
            ov = overrides.get(inv["id"])
            flat.append({
                "date": inv["date"],
                "vendor_key": key,
                "vendor_name": v["name"],
                "id": inv["id"],
                "desc": inv["desc"],
                "amount_native": inv["amount"],
                "currency": v["currency"],
                "amount_usd": round(inv["amount"] / fx, 2),
                "settled": ov["settled"] if ov else inv.get("settled", False),
                "payer": ov["payer"] if ov else inv.get("payer", "Asphodelus"),
            })
    flat.sort(key=lambda i: i["date"], reverse=True)
    months = []
    for r in flat:
        mk = _month_key(r["date"])
        if not months or months[-1]["month"] != mk:
            months.append({"month": mk, "subtotal_usd": 0.0, "rows": []})
        months[-1]["rows"].append(r)
        months[-1]["subtotal_usd"] = round(months[-1]["subtotal_usd"] + r["amount_usd"], 2)
    return months


def unsettled_total_usd():
    """未結算金額合計（USD）——台賬表頭那行「合計 X · 未結算 Y」用。"""
    overrides = _ledger_overrides()
    total = 0.0
    for key, v in VENDORS.items():
        fx = v.get("fx_to_usd", 1.0)
        for inv in v["invoices"]:
            ov = overrides.get(inv["id"])
            settled = ov["settled"] if ov else inv.get("settled", False)
            if not settled:
                total += inv["amount"] / fx
    return round(total, 2)


def monthly_series():
    """每月一欄，欄內按供應商分色堆疊。缺票的月份不補零之外的欄位——月份本身仍列出。"""
    invs = _all_invoices()
    if not invs:
        return {"months": [], "vendors": [], "rows": [], "max_month_total": 0}
    months = []
    seen = set()
    y, m = (int(x) for x in invs[0]["date"][:7].split("-"))
    end_y, end_m = (int(x) for x in invs[-1]["date"][:7].split("-"))
    while (y, m) <= (end_y, end_m):
        key = f"{y:04d}-{m:02d}"
        months.append(key)
        seen.add(key)
        m += 1
        if m > 12:
            m = 1
            y += 1
    vendor_order = [k for k in STACK_ORDER if k in VENDORS]
    rows = []
    max_month_total = 0.0
    for mk in months:
        by_vendor = {vk: 0.0 for vk in vendor_order}
        for inv in invs:
            if _month_key(inv["date"]) == mk:
                by_vendor[inv["vendor_key"]] = round(by_vendor[inv["vendor_key"]] + inv["amount_usd"], 2)
        total = round(sum(by_vendor.values()), 2)
        max_month_total = max(max_month_total, total)
        segments = [{"vendor_key": vk, "amount": by_vendor[vk], "color": VENDOR_COLORS.get(vk, "#999")}
                    for vk in vendor_order if by_vendor[vk] > 0]
        rows.append({"month": mk, "total": total, "segments": segments})
    return {
        "months": months,
        "vendors": [{"key": vk, "name": VENDORS[vk]["name"], "color": VENDOR_COLORS.get(vk, "#999")}
                    for vk in vendor_order],
        "rows": rows,
        "max_month_total": max_month_total,
    }


def committed_vs_metered():
    committed = 0.0
    metered = 0.0
    for key, v in VENDORS.items():
        total = vendor_total_usd(key)
        if v.get("billing") == "metered":
            metered += total
        else:
            committed += total
    total = round(committed + metered, 2)
    return {
        "committed_usd": round(committed, 2),
        "metered_usd": round(metered, 2),
        "total_usd": total,
        "committed_pct": round(committed / total * 100, 1) if total else 0,
        "metered_pct": round(metered / total * 100, 1) if total else 0,
    }


def run_rate():
    """粗估「現在這個花錢步調,一個月/一年大概多少」——非嚴謹預測,方法逐項透明标注。"""
    from datetime import date as _date
    today = _date.today()
    cur_key = f"{today.year:04d}-{today.month:02d}"
    per_vendor = []
    for key, v in VENDORS.items():
        fx = v.get("fx_to_usd", 1.0)
        billing = v.get("billing", "metered")
        invs = sorted(v["invoices"], key=lambda i: i["date"])
        if not invs:
            continue
        if billing == "annual":
            monthly_equiv = round(invs[-1]["amount"] / fx / 12, 2)
            basis = "annual_amortized"
        elif billing == "monthly":
            monthly_equiv = round(invs[-1]["amount"] / fx, 2)
            basis = "latest_invoice"
        else:  # metered
            complete = [i for i in invs if _month_key(i["date"]) < cur_key]
            if not complete:
                monthly_equiv = round(invs[-1]["amount"] / fx, 2)
                basis = "single_point"
            else:
                first_month = _month_key(complete[0]["date"])
                py, pm = (int(x) for x in cur_key.split("-"))
                pm -= 1
                if pm == 0:
                    pm, py = 12, py - 1
                last_complete = f"{py:04d}-{pm:02d}"
                n_months = _months_between(first_month, last_complete)
                total = sum(i["amount"] for i in complete) / fx
                monthly_equiv = round(total / n_months, 2)
                basis = "metered_avg"
        per_vendor.append({"key": key, "name": v["name"], "monthly_equiv": monthly_equiv, "basis": basis})
    monthly_total = round(sum(r["monthly_equiv"] for r in per_vendor), 2)
    return {
        "per_vendor": per_vendor,
        "monthly_total": monthly_total,
        "annual_projected": round(monthly_total * 12, 2),
    }


# 已核對過信用卡帳單、確認是本人分次正常付款、不是重複扣款的發票號——
# 從 duplicate_flags() 的自動偵測中排除,但保留機制本身給未來真正的異常用。
CONFIRMED_NOT_DUPLICATE = {"BK4EELCO-0005", "BK4EELCO-0006", "BK4EELCO-0007"}


def duplicate_flags():
    """同一供應商、同金額、間隔 ≤3 天的發票串成一組,提示去核對——不是自動判定真的重複。"""
    from datetime import date as _date
    flags = []
    for key, v in VENDORS.items():
        invs = sorted(v["invoices"], key=lambda i: i["date"])
        cluster = []
        for inv in invs:
            if cluster and inv["amount"] == cluster[-1]["amount"] and \
               (_date.fromisoformat(inv["date"]) - _date.fromisoformat(cluster[-1]["date"])).days <= 3:
                cluster.append(inv)
            else:
                if len(cluster) >= 2 and not all(c["id"] in CONFIRMED_NOT_DUPLICATE for c in cluster):
                    flags.append(_mk_dup_flag(v, cluster))
                cluster = [inv]
        if len(cluster) >= 2 and not all(c["id"] in CONFIRMED_NOT_DUPLICATE for c in cluster):
            flags.append(_mk_dup_flag(v, cluster))
    return flags


def _mk_dup_flag(v, cluster):
    return {
        "vendor": v["name"],
        "amount": cluster[0]["amount"],
        "currency": v["currency"],
        "count": len(cluster),
        "dates": [c["date"] for c in cluster],
        "ids": [c["id"] for c in cluster],
    }


# Host-local billing updates stay outside version control (2026-10-14).
# A missing override preserves the repository defaults; malformed data fails visibly.
from pathlib import Path as _CostPath
import json as _cost_json
_cost_override = _CostPath(__file__).with_name("cost_data.local.json")
if _cost_override.exists():
    _cost_values = _cost_json.loads(_cost_override.read_text(encoding="utf-8"))
    for _cost_key in ("VENDOR_COLORS", "STACK_ORDER", "VENDORS"):
        globals()[_cost_key] = _cost_values[_cost_key]
