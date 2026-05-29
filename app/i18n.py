"""輕量三語 i18n（zh / en / th）。缺譯一律回退中文，永不報錯。

語言解析優先級：?lang=xx 查詢參數 → cookie → 默認 zh。
模板裡用 {{ t('key') }} 取字串、{{ status_label(s) }} 取狀態顯示、{{ lang_switch() }} 取切換鏈接。
"""
from urllib.parse import urlencode
from flask import g, request

LANGS = ("zh", "en", "th")
DEFAULT_LANG = "zh"
LANG_NAMES = {"zh": "中文", "en": "EN", "th": "ไทย"}
HTML_LANG = {"zh": "zh-Hans", "en": "en", "th": "th"}


def resolve_lang() -> str:
    q = (request.args.get("lang") or "").lower()
    if q in LANGS:
        return q
    c = (request.cookies.get("lang") or "").lower()
    if c in LANGS:
        return c
    return DEFAULT_LANG


def t(key: str) -> str:
    m = STRINGS.get(key)
    if not m:
        return key
    lang = getattr(g, "lang", DEFAULT_LANG)
    return m.get(lang) or m.get(DEFAULT_LANG) or key


def status_label(status: str) -> str:
    m = STATUS.get(status)
    if not m:
        return status
    lang = getattr(g, "lang", DEFAULT_LANG)
    return m.get(lang) or status


def lang_switch():
    """當前頁切換到各語言的鏈接，供模板渲染切換器。"""
    args = request.args.to_dict(flat=True)
    cur = getattr(g, "lang", DEFAULT_LANG)
    out = []
    for code in LANGS:
        a = dict(args)
        a["lang"] = code
        out.append({
            "code": code,
            "name": LANG_NAMES[code],
            "url": request.path + "?" + urlencode(a),
            "active": code == cur,
        })
    return out


# ---- 狀態（數據值保持中文 key，僅顯示翻譯）----
STATUS = {
    "終稿 S":     {"zh": "終稿 S", "en": "Final S", "th": "ฉบับสมบูรณ์ S"},
    "已歸檔":     {"zh": "已歸檔", "en": "Archived", "th": "จัดเก็บแล้ว"},
    "校對中":     {"zh": "校對中", "en": "In review", "th": "กำลังตรวจทาน"},
    "OCR 完成":   {"zh": "OCR 完成", "en": "OCR done", "th": "OCR เสร็จ"},
}


STRINGS = {
    # ---- 導航 / chrome ----
    "nav_progress":     {"zh": "進度", "en": "Progress", "th": "ความคืบหน้า"},
    "nav_library":      {"zh": "文獻庫", "en": "Library", "th": "คลังเอกสาร"},
    "nav_dictionaries": {"zh": "詞典庫", "en": "Dictionaries", "th": "พจนานุกรม"},
    "nav_about":        {"zh": "理念", "en": "About", "th": "แนวคิด"},
    "nav_admin":        {"zh": "管理", "en": "Admin", "th": "จัดการ"},
    "logout":           {"zh": "登出", "en": "Log out", "th": "ออกจากระบบ"},

    # ---- 通用單位 ----
    "unit_book":  {"zh": "本", "en": "books", "th": "เล่ม"},
    "unit_part":  {"zh": "部", "en": "titles", "th": "ชุด"},
    "unit_page":  {"zh": "頁", "en": "pp.", "th": "หน้า"},

    # ---- 分類標籤 ----
    "cat_A": {"zh": "核心教材與讀本", "en": "Core textbooks & readers", "th": "ตำราหลักและบทอ่าน"},
    "cat_B": {"zh": "Mayrhofer–Wackernagel 比較語法主線",
              "en": "Mayrhofer–Wackernagel comparative-grammar mainline",
              "th": "สายหลักไวยากรณ์เปรียบเทียบ Mayrhofer–Wackernagel"},
    "cat_D": {"zh": "已歸檔 · 獨立成果", "en": "Archived & standalone", "th": "จัดเก็บแล้ว · ผลงานเดี่ยว"},

    # ---- 詞典分組 ----
    "dgrp_SA-EN":    {"zh": "梵 → 英", "en": "Sanskrit → English", "th": "สันสกฤต → อังกฤษ"},
    "dgrp_SA-DE":    {"zh": "梵 → 德", "en": "Sanskrit → German", "th": "สันสกฤต → เยอรมัน"},
    "dgrp_SA-FR":    {"zh": "梵 → 法", "en": "Sanskrit → French", "th": "สันสกฤต → ฝรั่งเศส"},
    "dgrp_EN-SA":    {"zh": "英 → 梵", "en": "English → Sanskrit", "th": "อังกฤษ → สันสกฤต"},
    "dgrp_heritage": {"zh": "Héritage du Sanskrit（Huet）", "en": "Héritage du Sanskrit (Huet)", "th": "Héritage du Sanskrit (Huet)"},
    "dgrp_SA-multi": {"zh": "梵 → 多語", "en": "Sanskrit → multilingual", "th": "สันสกฤต → หลายภาษา"},
    "dgrp_kosha":    {"zh": "梵語古典辭書", "en": "Classical kośa lexicons", "th": "พจนานุกรมโบราณ (kośa)"},
    "dgrp_index":    {"zh": "索引 · 百科", "en": "Indexes & encyclopaedic", "th": "ดัชนี · สารานุกรม"},

    # ---- 登錄 ----
    "login_pagetitle": {"zh": "登錄", "en": "Sign in", "th": "เข้าสู่ระบบ"},
    "login_sub_suffix": {"zh": "登錄後查閱", "en": "sign in to browse", "th": "เข้าสู่ระบบเพื่อเข้าชม"},
    "f_username": {"zh": "用戶名", "en": "Username", "th": "ชื่อผู้ใช้"},
    "f_password": {"zh": "密碼", "en": "Password", "th": "รหัสผ่าน"},
    "btn_login":  {"zh": "登錄", "en": "Sign in", "th": "เข้าสู่ระบบ"},
    "foot_no_account": {"zh": "還沒有帳號？", "en": "No account yet? ", "th": "ยังไม่มีบัญชี? "},
    "link_register": {"zh": "用邀請碼註冊", "en": "Register with an invite code", "th": "ลงทะเบียนด้วยรหัสเชิญ"},

    # ---- 註冊 ----
    "reg_pagetitle": {"zh": "註冊", "en": "Register", "th": "ลงทะเบียน"},
    "reg_title": {"zh": "註冊帳號", "en": "Create an account", "th": "สร้างบัญชี"},
    "reg_first": {"zh": "這是第一個帳號，將成為管理員，無需邀請碼。",
                  "en": "This is the first account; it will become the administrator, no invite code needed.",
                  "th": "นี่คือบัญชีแรก จะกลายเป็นผู้ดูแลระบบ ไม่ต้องใช้รหัสเชิญ"},
    "reg_need_invite": {"zh": "註冊需要一枚邀請碼。", "en": "Registration requires an invite code.", "th": "การลงทะเบียนต้องใช้รหัสเชิญหนึ่งรหัส"},
    "hint_username": {"zh": "3–32 位，字母、數字、下劃線、連字符。",
                      "en": "3–32 chars: letters, digits, underscore, hyphen.",
                      "th": "3–32 ตัวอักษร: ตัวอักษร ตัวเลข ขีดล่าง ยัติภังค์"},
    "hint_password": {"zh": "至少 8 位。", "en": "At least 8 characters.", "th": "อย่างน้อย 8 ตัวอักษร"},
    "f_password2": {"zh": "確認密碼", "en": "Confirm password", "th": "ยืนยันรหัสผ่าน"},
    "f_invite": {"zh": "邀請碼", "en": "Invite code", "th": "รหัสเชิญ"},
    "btn_create": {"zh": "創建帳號", "en": "Create account", "th": "สร้างบัญชี"},
    "foot_have_account": {"zh": "已有帳號？", "en": "Already have an account? ", "th": "มีบัญชีอยู่แล้ว? "},
    "link_login": {"zh": "登錄", "en": "Sign in", "th": "เข้าสู่ระบบ"},

    # ---- 儀表盤 ----
    "dash_pagetitle": {"zh": "進度", "en": "Progress", "th": "ความคืบหน้า"},
    "updated_at": {"zh": "更新於", "en": "Updated", "th": "ปรับปรุงเมื่อ"},
    "pipeline_h": {"zh": "處理流水線", "en": "Processing pipeline", "th": "สายการผลิต"},
    "pipeline_meta": {"zh": "每本書都沿這五步推進", "en": "every book advances through these five steps", "th": "หนังสือทุกเล่มดำเนินไปตามห้าขั้นนี้"},
    "mainline_h": {"zh": "研究主線", "en": "Research mainline", "th": "สายหลักการวิจัย"},
    "matrix_h": {"zh": "書目矩陣", "en": "Book matrix", "th": "เมทริกซ์รายการหนังสือ"},
    "matrix_meta": {"zh": "已 OCR 完成、可在線閱讀的 {n} 本",
                    "en": "{n} books OCR-complete and readable online",
                    "th": "หนังสือ {n} เล่มที่ OCR เสร็จและอ่านออนไลน์ได้"},
    "issues_h": {"zh": "待處理 · 遺留問題", "en": "Pending · open issues", "th": "ค้างดำเนินการ · ปัญหาที่เหลือ"},

    # ---- 文獻庫 ----
    "lib_pagetitle": {"zh": "文獻庫", "en": "Library", "th": "คลังเอกสาร"},
    "lib_total": {"zh": "共 {n} 本", "en": "{n} books in total", "th": "ทั้งหมด {n} เล่ม"},
    "lib_h": {"zh": "文獻庫", "en": "Library", "th": "คลังเอกสาร"},
    "lib_lede": {"zh": "已校對 / OCR 完成、可在線閱讀的文本。點開任一本進入閱讀頁。",
                 "en": "Proofread / OCR-complete texts, readable online. Open any title to read.",
                 "th": "ตัวบทที่ตรวจทาน / OCR เสร็จ อ่านออนไลน์ได้ คลิกเล่มใดก็ได้เพื่ออ่าน"},

    # ---- 閱讀頁 ----
    "back_to_library": {"zh": "← 返回文獻庫", "en": "← Back to library", "th": "← กลับสู่คลังเอกสาร"},
    "toc": {"zh": "目錄", "en": "Contents", "th": "สารบัญ"},
    "dl_md_title": {"zh": "下載 Markdown 源文件", "en": "Download Markdown source", "th": "ดาวน์โหลดไฟล์ต้นฉบับ Markdown"},

    # ---- 詞典庫 ----
    "dict_pagetitle": {"zh": "詞典庫", "en": "Dictionaries", "th": "พจนานุกรม"},
    "dict_count": {"zh": "{n} 部", "en": "{n} titles", "th": "{n} ชุด"},
    "dict_h": {"zh": "詞典庫", "en": "Dictionaries", "th": "พจนานุกรม"},
    "dict_lede": {"zh": "MDict 格式，導入 GoldenDict-ng 等軟件離線使用。詞典檔案包含 .mdx、.mdd 及 CSS 樣式表。",
                  "en": "MDict format, for offline use in GoldenDict-ng and similar. Each download bundles .mdx, .mdd and the CSS stylesheet.",
                  "th": "รูปแบบ MDict สำหรับใช้ออฟไลน์ใน GoldenDict-ng และโปรแกรมอื่น ๆ แต่ละไฟล์รวม .mdx, .mdd และสไตล์ชีต CSS"},
    "font_h": {"zh": "配套字體", "en": "Companion fonts", "th": "ฟอนต์ประกอบ"},
    "font_note": {"zh": "字體已內嵌於每本詞典的 MDD 中，GoldenDict-ng 自動使用。如需在系統層面安裝（令其他應用也能正確渲染 IAST），可從此下載。",
                  "en": "Fonts are embedded in each dictionary's MDD and used automatically by GoldenDict-ng. To install them system-wide (so other apps render IAST correctly), download them here.",
                  "th": "ฟอนต์ฝังอยู่ใน MDD ของพจนานุกรมแต่ละเล่มและ GoldenDict-ng ใช้โดยอัตโนมัติ หากต้องการติดตั้งระดับระบบ (ให้แอปอื่นแสดง IAST ถูกต้อง) ดาวน์โหลดได้ที่นี่"},
    "font_weights": {"zh": "4 個字重（R / B / I / BI）", "en": "4 weights (R / B / I / BI)", "th": "4 น้ำหนัก (R / B / I / BI)"},
    "font_all": {"zh": "全部字體", "en": "All fonts", "th": "ฟอนต์ทั้งหมด"},
    "font_all_desc": {"zh": "三個字族共 12 個 .ttf 文件", "en": "Three families, 12 .ttf files", "th": "สามตระกูล รวม 12 ไฟล์ .ttf"},
    "th_dict": {"zh": "詞典", "en": "Dictionary", "th": "พจนานุกรม"},
    "th_author": {"zh": "作者", "en": "Author", "th": "ผู้แต่ง"},
    "th_year": {"zh": "年份", "en": "Year", "th": "ปี"},
    "th_dictfile": {"zh": "詞典檔案", "en": "Dictionary file", "th": "ไฟล์พจนานุกรม"},
    "th_source": {"zh": "源文件", "en": "Source file", "th": "ไฟล์ต้นฉบับ"},

    # ---- 理念 / About ----
    "about_pagetitle": {"zh": "理念與方法", "en": "About & Method", "th": "แนวคิดและวิธีการ"},
    "about_h": {"zh": "理念與方法", "en": "About & Method", "th": "แนวคิดและวิธีการ"},
    "about_lede": {"zh": "本項目背後的方法論與理念——梵語教學、翻譯、OCR 數字化、文獻分流、可持續性。",
                   "en": "The methodology and ideas behind this project — Sanskrit teaching, translation, OCR digitisation, document triage, sustainability.",
                   "th": "ระเบียบวิธีและแนวคิดเบื้องหลังโครงการนี้ — การสอนสันสกฤต การแปล การแปลงเป็นดิจิทัล การคัดแยกเอกสาร และความยั่งยืน"},
    "about_01": {"zh": "梵語教學專案", "en": "Sanskrit Teaching Project", "th": "โครงการสอนสันสกฤต"},
    "about_02": {"zh": "翻譯方案", "en": "How We Translate", "th": "วิธีการแปล"},
    "about_03": {"zh": "OCR 與數字化方案", "en": "OCR & Digitisation", "th": "แนวทาง OCR"},
    "about_04": {"zh": "OCR Triage 決策流程", "en": "OCR Triage Process", "th": "การคัดแยกงาน OCR"},
    "about_05": {"zh": "雲算力與可持續性", "en": "Compute & Sustainability", "th": "พลังประมวลผลและความยั่งยืน"},
}
