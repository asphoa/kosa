"""WSGI 入口。

本地調試：  ./.venv/bin/python wsgi.py            （Flask 開發服務器，端口 8000）
生產（VPS）：./.venv/bin/waitress-serve --listen=127.0.0.1:8000 wsgi:app
"""
from app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=True)
