"""眞實發票台賬——成本頁「花了多少錢」那一側的唯一數據來源。

每筆記錄都能對應到 content/invoices/<vendor>/<file> 底下的一份原始 PDF。
金額、日期均取自發票本身（pdftotext 核對過），不是估算。
"""

VENDORS = {
    "anthropic": {
        "name": "Anthropic",
        "note": {
            "zh": "Claude Pro／Max 訂閱（按月）",
            "en": "Claude Pro / Max subscription (monthly)",
            "th": "การสมัครสมาชิก Claude Pro/Max (รายเดือน)",
        },
        "currency": "USD",
        "invoices": [
            {"id": "BK4EELCO-0001", "date": "2026-04-23", "amount": 21.40,
             "desc": {"zh": "Claude Pro 月費", "en": "Claude Pro", "th": "Claude Pro รายเดือน"},
             "file": "Invoice-BK4EELCO-0001.pdf"},
            {"id": "BK4EELCO-0002", "date": "2026-05-14", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0002.pdf"},
            {"id": "BK4EELCO-0003", "date": "2026-05-18", "amount": 210.34,
             "desc": {"zh": "升級為 Max 方案（含未用 Pro 餘額折抵）",
                      "en": "Upgrade to Max plan (net of unused Pro credit)",
                      "th": "อัปเกรดเป็นแผน Max (หักส่วนที่เหลือของ Pro)"},
             "file": "Invoice-BK4EELCO-0003.pdf"},
            {"id": "BK4EELCO-0004", "date": "2026-06-18", "amount": 214.00,
             "desc": {"zh": "Max 方案月費", "en": "Max plan monthly", "th": "แผน Max รายเดือน"},
             "file": "Invoice-BK4EELCO-0004.pdf"},
            {"id": "BK4EELCO-0005", "date": "2026-07-09", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0005.pdf"},
            {"id": "BK4EELCO-0006", "date": "2026-07-09", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0006.pdf"},
            {"id": "BK4EELCO-0007", "date": "2026-07-12", "amount": 48.15,
             "desc": {"zh": "訂閱費用", "en": "Subscription charge", "th": "ค่าสมัครสมาชิก"},
             "file": "Invoice-BK4EELCO-0007.pdf"},
            {"id": "BK4EELCO-0008", "date": "2026-07-18", "amount": 214.00,
             "desc": {"zh": "Max 方案月費", "en": "Max plan monthly", "th": "แผน Max รายเดือน"},
             "file": "Invoice-BK4EELCO-0008.pdf"},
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
        "invoices": [
            {"id": "ASIA408142", "date": "2026-07-31", "amount": 89.00,
             "desc": {"zh": "RISE-1 伺服器租用", "en": "RISE-1 server rental", "th": "ค่าเช่าเซิร์ฟเวอร์ RISE-1"},
             "file": "Invoice_ASIA408142.pdf"},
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
        "invoices": [
            {"id": "26332000006657722296", "date": "2026-08-02", "amount": 690.00,
             "desc": {"zh": "技術服務費（電子發票）", "en": "Technical service fee (e-fapiao)",
                      "th": "ค่าบริการทางเทคนิค (ใบกำกับภาษีอิเล็กทรอนิกส์)"},
             "file": "20260802_个人_26332000006657722296_690.00.pdf"},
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
        "invoices": [
            {"id": "5SL6RUPC-0003", "date": "2026-04-16", "amount": 5.83,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0003.pdf"},
            {"id": "5SL6RUPC-0002", "date": "2026-07-03", "amount": 5.80,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0002.pdf"},
            {"id": "5SL6RUPC-0005", "date": "2026-07-19", "amount": 10.80,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0005.pdf"},
            {"id": "5SL6RUPC-0004", "date": "2026-08-02", "amount": 21.10,
             "desc": {"zh": "額度儲值", "en": "Credit top-up", "th": "เติมเครดิต"},
             "file": "Invoice-5SL6RUPC-0004.pdf"},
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
        "invoices": [
            {"id": "IWRBRG75-0002", "date": "2026-05-08", "amount": 108.88,
             "desc": {"zh": "Perplexity Pro 年費（原價$200，教育折扣5折，含紐約州稅）",
                      "en": "Perplexity Pro annual (list $200, 50% education discount, incl. NY tax)",
                      "th": "Perplexity Pro รายปี (ราคาปกติ $200, ส่วนลดการศึกษา 50%, รวมภาษี NY)"},
             "file": "Invoice-IWRBRG75-0002.pdf"},
        ],
    },
}


def vendor_total_usd(key: str) -> float:
    v = VENDORS[key]
    fx = v.get("fx_to_usd", 1.0)
    return round(sum(inv["amount"] for inv in v["invoices"]) / fx, 2)


def grand_total_usd() -> float:
    return round(sum(vendor_total_usd(k) for k in VENDORS), 2)


def vendor_summary():
    """給首頁 Excel 式總覽表用：每家供應商一行。"""
    rows = []
    for key, v in VENDORS.items():
        rows.append({
            "key": key,
            "name": v["name"],
            "note": v["note"],
            "n_invoices": len(v["invoices"]),
            "total_usd": vendor_total_usd(key),
            "currency": v["currency"],
            "native_total": round(sum(inv["amount"] for inv in v["invoices"]), 2),
        })
    rows.sort(key=lambda r: r["total_usd"], reverse=True)
    return rows
