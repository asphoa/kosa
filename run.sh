#!/usr/bin/env bash
# 本地啓動腳本。打開 http://localhost:8000 查看。
cd "$(dirname "$0")"
exec ./.venv/bin/waitress-serve --listen=127.0.0.1:8000 wsgi:app
