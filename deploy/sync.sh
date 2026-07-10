#!/usr/bin/env bash
# 把本地代碼 + 數據同步到 VPS 的 /opt/corpus/。可重複跑（增量、可斷點續傳）。
# 用法：bash deploy/sync.sh [code|data|ocr|all] [do|oracle]   默認 all do
#
# 依賴：本地 ~/.ssh/config 裡的 do-vps / oracle-sanskrit 別名；
# 兩台 VPS 上 /opt/corpus/{app,data,content} 路徑完全一致。
#
# 瘦身原則（2026-06-11）：服務器只放站點眞正讀的文件——
#   書庫只要 *_complete.md + provenance.json（中間產物 images/archive/pages 不上服務器）；
#   mdx_source 每本只要 source.txt + dict.css，完整字體僅 FONT_ROOT 那一份。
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
  # 注意：'/data/' 前導斜線錨定到倉庫根，只排除 corpus-site/data/（賬號庫、憑證，絕不上傳）。
  # 舊寫法 'data/' 無錨定，會連 static/learn/assets/data/（借詞 JSON 等）一併吞掉 → 線上 404。
  "${RSYNC[@]}" \
    --exclude '.venv/' --exclude '.git/' --exclude '__pycache__/' \
    --exclude '/data/' --exclude '.DS_Store' --exclude '.claude/' \
    --exclude 'static/reader/data' \
    --exclude 'deploy/.secret_key.txt' --exclude 'deploy/corpus.env' \
    "$APP_DIR/" "$REMOTE:/opt/corpus/app/"
}

sync_data() {
  echo "▶ 同步詞典/語法數據 → /opt/corpus/data/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Dictionaries/data/dict.sqlite" "$REMOTE:/opt/corpus/data/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Heritage_Platform/output/heritage_grammar.sqlite" "$REMOTE:/opt/corpus/data/"
  "${RSYNC[@]}" --exclude '.DS_Store' "$LOCAL_ROOT/Dictionaries/mdx/" "$REMOTE:/opt/corpus/data/mdx/"
  # mdx_source 瘦身：每本詞典只要 source.txt（源碼下載）+ dict.css（下載打包附帶）
  "${RSYNC[@]}" --delete --delete-excluded --prune-empty-dirs \
    --include='*/' --include='source.txt' --include='dict.css' --exclude='*' \
    "$LOCAL_ROOT/Dictionaries/mdx_source/" "$REMOTE:/opt/corpus/data/mdx_source/"
  # FONT_ROOT 用的那一份完整字體資源單獨補全（字體下載/詞典預覽 css 都取這裡）
  "${RSYNC[@]}" \
    "$LOCAL_ROOT/Dictionaries/mdx_source/abhidhanacintamani/_mdd_resources/" \
    "$REMOTE:/opt/corpus/data/mdx_source/abhidhanacintamani/_mdd_resources/"
}

sync_ocr() {
  echo "▶ 同步 OCR 文獻庫（僅成品 md + provenance，約 33M）→ /opt/corpus/content/06_completed/"
  "${RSYNC[@]}" --delete --delete-excluded --prune-empty-dirs \
    --include='*/' \
    --include='Higher_Sanskrit_Grammar_MR_Kale' \
    --include='*_complete.md' \
    --include='provenance.json' \
    --exclude='*' \
    "$LOCAL_ROOT/ocr/06_completed/" "$REMOTE:/opt/corpus/content/06_completed/"
}

case "$ACTION" in
  code) sync_code ;;
  data) sync_data ;;
  ocr)  sync_ocr ;;
  all)  sync_code; sync_data; sync_ocr ;;
  *) echo "用法: bash deploy/sync.sh [code|data|ocr|all] [do|oracle]"; exit 1 ;;
esac

echo "✓ 同步完成（目標：${REMOTE}）。記得在該服務器上執行："
echo "  sudo chown -R corpus:corpus /opt/corpus && sudo systemctl restart corpus-site"
