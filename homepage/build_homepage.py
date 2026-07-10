#!/usr/bin/env python3
"""組裝 kosa 首頁：把 fonts_embed.css（原 aum 頁抽出的內嵌字體）注入
index_new.html 的 /*__FONTS__*/ 佔位符，產出 index.html。
舊版（aum 長滾動頁）歸檔到 archive/，不覆蓋不刪除。
"""
import pathlib, shutil, datetime

HERE = pathlib.Path(__file__).parent
src = (HERE / "index_new.html").read_text(encoding="utf-8")
fonts = (HERE / "fonts_embed.css").read_text(encoding="utf-8")

assert "/*__FONTS__*/" in src, "佔位符不見了"
out = src.replace("/*__FONTS__*/", fonts, 1)

# 歸檔舊版（首次跑時 index.html 是從服務器拉回的 aum 頁）
old = HERE / "index.html"
arch = HERE / "archive"
arch.mkdir(exist_ok=True)
if old.exists() and "scroll-body" in old.read_text(encoding="utf-8", errors="ignore"):
    dest = arch / "index-aum-scroll-260612.html"
    if not dest.exists():
        shutil.copy2(old, dest)
        print(f"舊版已歸檔 → {dest.name}")

(HERE / "index.html").write_text(out, encoding="utf-8")
print(f"index.html 組裝完成：{len(out):,} bytes（字體 {len(fonts):,}）")
