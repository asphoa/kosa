"""WSGI 入口。

本地調試：  ./.venv/bin/python wsgi.py            （Flask 開發服務器，端口 8000）
生產（VPS）：./.venv/bin/waitress-serve --listen=127.0.0.1:8000 wsgi:app
"""
from app import create_app

app = create_app()

if __name__ == "__main__":
    # ⚠ 不要改回 debug=True。2026-08-04 安全體檢：Werkzeug 的互動式除錯器
    # 在異常頁上提供一個可執行任意 Python 的控制台——只要那個端口曾被反代或
    # 端口轉發暴露一次，就是完整的遠端代碼執行。本檔綁 127.0.0.1、生產也走
    # waitress（見上方 docstring），照理碰不到；但「照理碰不到」不該是唯一
    # 防線，尤其這一行與生產只差一次誤操作。
    # 真要臨時開除錯器：命令行臨時跑 FLASK_DEBUG=1，別把它寫回檔案裏。
    app.run(host="127.0.0.1", port=8000)
