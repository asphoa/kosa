#!/usr/bin/env bash
# 把本地代碼 + 數據同步到 VPS 的 /opt/corpus/。可重複跑（增量、可斷點續傳）。
# 用法：bash deploy/sync.sh [code|data|ocr|all] [do|oracle]   默認 all do
#
# 依賴：本地 ~/.ssh/config 裡的 do-vps / oracle-sanskrit 別名；
# 兩台 VPS 上 /opt/corpus/{app,data,content} 路徑完全一致。
set -euo pipefail

ACTION="${1:-all}"
TARGET="${2:-do}"
LOCAL_ROOT="$HOME/Claude"
APP_DIR="$LOCAL_ROOT/corpus-site"
RSYNC=(rsync -a --info=progress2 --partial --human-readable)

case "$TARGET" in
  do)
    REMOTE=do-vps
    ;;
  oracle)
    REMOTE=oracle-sanskrit
    # Oracle 登錄用戶 ubuntu 對 /opt/corpus 無直接寫權，遠端側用 sudo rsync 落盤
    RSYNC+=(--rsync-path="sudo rsync")
    ;;
  *)
    echo "未知目標: $TARGET（可選 do|oracle）"; exit 1
    ;;
esac

sync_code() {
  echo "▶ 同步應用代碼 → /opt/corpus/app/"
  "${RSYNC[@]}" \
    --exclude '.venv/' --exclude '.git/' --exclude '__pycache__/' \
    --exclude 'data/' --exclude 'deploy/.secret_key.txt' \
    "$APP_DIR/" "$REMOTE:/opt/corpus/app/"
}

sync_data() {
  echo "▶ 同步詞典/語法數據 → /opt/corpus/data/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Dictionaries/data/dict.sqlite" "$REMOTE:/opt/corpus/data/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Heritage_Platform/output/heritage_grammar.sqlite" "$REMOTE:/opt/corpus/data/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Dictionaries/mdx/" "$REMOTE:/opt/corpus/data/mdx/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Dictionaries/mdx_source/" "$REMOTE:/opt/corpus/data/mdx_source/"
}

sync_ocr() {
  echo "▶ 同步 OCR 文獻庫 → /opt/corpus/content/06_completed/（最大宗，約 8.4G）"
  "${RSYNC[@]}" "$LOCAL_ROOT/ocr/06_completed/" "$REMOTE:/opt/corpus/content/06_completed/"
}

case "$ACTION" in
  code) sync_code ;;
  data) sync_data ;;
  ocr)  sync_ocr ;;
  all)  sync_code; sync_data; sync_ocr ;;
  *) echo "用法: bash deploy/sync.sh [code|data|ocr|all] [do|oracle]"; exit 1 ;;
esac

echo "✓ 同步完成（目標：$REMOTE）。記得在該服務器上執行："
echo "  sudo chown -R corpus:corpus /opt/corpus && sudo systemctl restart corpus-site"
