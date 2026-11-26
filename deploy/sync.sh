#!/usr/bin/env bash
# 把本地代碼 + 數據同步到 VPS 的 /opt/kosa/。可重複跑（增量、可斷點續傳）。
# 用法：bash deploy/sync.sh [code|data|ocr|homepage|all] [ovh|do|oracle]   默認 all ovh
#
# ⚠ 260803：首頁（kosa.asphodelus.me 根路徑）不歸這個 Flask app 管，Caddy 把它單獨
# 指到 /var/www/kosa-homepage/（見 kosa.env 所在機器的 /etc/caddy/Caddyfile），
# 這個位置以前完全沒有同步腳本管，導致 homepage/ 目錄裡改過的東西一直沒真的上線過。
# 現在補上 sync_homepage()，來源固定是 homepage/index.html（唯一真實來源，改首頁
# 內容都改這個檔案；index_new.html/build_homepage.py 是另一版尚未採用的重新設計草稿，
# 不要拿它生成的東西覆蓋過去）。只同步這一個檔案，不動同目錄下未進版控的
# favicon.png/apple-touch-icon.png/fonts_embed.css，免得誤刪。
#
# 依賴：本地 ~/.ssh/config 裡的 ovh-rise1 / do-vps / oracle-sanskrit 別名；
# VPS 上 /opt/kosa/{app,data,content} 路徑完全一致。
#
# ⚠ 260731：do-vps、oracle-sanskrit 兩台已被刪除，僅存歷史參考；
# ovh-rise1（Tailscale IP，見本機 ~/.ssh/config）是目前唯一在用的伺服器，見記憶
# project_ovh_rise1_server.md。連線走 Tailscale，須繞沙箱。
#
# 瘦身原則（2026-06-11）：服務器只放站點眞正讀的文件——
#   書庫只要 *_complete.md + provenance.json（中間產物 images/archive/pages 不上服務器）；
#   mdx_source 每本只要 source.txt + dict.css，完整字體僅 FONT_ROOT 那一份。
set -euo pipefail

ACTION="${1:-all}"
TARGET="${2:-ovh}"
LOCAL_ROOT="$HOME/Claude"
APP_DIR="$LOCAL_ROOT/kosa-site"
RSYNC=(rsync -a --info=progress2 --partial --human-readable)

case "$TARGET" in
  ovh)
    REMOTE=ovh-rise1
    # 登錄用戶 ubuntu 對 kosa:kosa 名下的 /opt/kosa 無直接寫權，遠端側用 sudo rsync 落盤
    RSYNC+=(--rsync-path="sudo rsync")
    ;;
  do)
    REMOTE=do-vps
    ;;
  oracle)
    REMOTE=oracle-sanskrit
    # Oracle 登錄用戶 ubuntu 對 /opt/kosa 無直接寫權，遠端側用 sudo rsync 落盤
    RSYNC+=(--rsync-path="sudo rsync")
    ;;
  *)
    echo "未知目標: ${TARGET}（可選 ovh|do|oracle）"; exit 1
    ;;
esac

sync_code() {
  # 260806 補：把 RUNBOOK.md 部署政策 A.1「工作樹要乾淨」寫進腳本本身，不再只靠
  # 人記得——工作樹不乾淨（不管是自己忘了 commit，還是混著別的 session 未提交
  # 的改動）一律拒絕整棵樹一起推上去。
  if [ -n "$(cd "$APP_DIR" && git status --porcelain)" ]; then
    echo "✗ 工作樹不乾淨，拒絕部署。git status："
    (cd "$APP_DIR" && git status --short)
    echo "  自己的改動：commit 後重跑。別人（別的 session）的改動：協調一下，"
    echo "  或改用 rsync 只推自己真正碰過的檔案，不要跑這支腳本。"
    exit 1
  fi

  # 部署前打 tag，記住「上一個能用的版本是哪個」——出事時回滾靠這個，不是靠記憶。
  local tag="deploy-$(date +%y%m%d-%H%M)"
  local prev_tag
  prev_tag=$(cd "$APP_DIR" && git describe --tags --match 'deploy-*' --abbrev=0 2>/dev/null || echo "（無，這是第一次打標籤）")
  (cd "$APP_DIR" && git tag "$tag")
  echo "▶ 已打部署標籤 ${tag}（上一個：${prev_tag}）——回滾步驟見 RUNBOOK.md「回滾」一節"

  echo "▶ 同步應用代碼 → /opt/kosa/app/"
  # 注意：'/data/' 前導斜線錨定到倉庫根，只排除 kosa-site/data/（賬號庫、憑證，絕不上傳）。
  # 舊寫法 'data/' 無錨定，會連 static/learn/assets/data/（借詞 JSON 等）一併吞掉 → 線上 404。
  "${RSYNC[@]}" \
    --exclude '.venv/' --exclude '.git/' --exclude '__pycache__/' \
    --exclude '/data/' --exclude '.DS_Store' --exclude '.claude/' \
    --exclude 'static/reader/data' --exclude 'static/reader/audio_cache' \
    --exclude 'deploy/.secret_key.txt' --exclude 'deploy/kosa.env*' --exclude '/app/cost_data.local.json' \
    "$APP_DIR/" "$REMOTE:/opt/kosa/app/"

  # ⚠ 2026-08-03：chown + restart 以前只是最後印一行「記得手動執行」的提示，
  # 於是 restart 有機會排在 rsync 之前（或被忘掉）。後果不是報錯，而是靜默不一致：
  # 磁碟上 grep 得到新代碼，跑着的進程卻還是舊的（Jinja 模板編譯後常駐記憶體）。
  # 現在把三步綁死成一個原子順序：rsync → chown → restart，落盤完才重啓。
  echo "▶ 校正屬主並重啓服務（rsync → chown → restart，順序不能顛倒）"
  ssh "$REMOTE" "sudo chown -R kosa:kosa /opt/kosa/app && sudo systemctl restart kosa-site"
  ssh "$REMOTE" "systemctl is-active kosa-site"
}

sync_data() {
  echo "▶ 同步詞典/語法數據 → /opt/kosa/data/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Dictionaries/data/dict.sqlite" "$REMOTE:/opt/kosa/data/"
  "${RSYNC[@]}" "$LOCAL_ROOT/Heritage_Platform/output/heritage_grammar.sqlite" "$REMOTE:/opt/kosa/data/"
  "${RSYNC[@]}" --exclude '.DS_Store' "$LOCAL_ROOT/Dictionaries/mdx/" "$REMOTE:/opt/kosa/data/mdx/"
  # mdx_source 瘦身：每本詞典只要 source.txt（源碼下載）+ dict.css（下載打包附帶）
  "${RSYNC[@]}" --delete --delete-excluded --prune-empty-dirs \
    --include='*/' --include='source.txt' --include='dict.css' --exclude='*' \
    "$LOCAL_ROOT/Dictionaries/mdx_source/" "$REMOTE:/opt/kosa/data/mdx_source/"
  # FONT_ROOT 用的那一份完整字體資源單獨補全（字體下載/詞典預覽 css 都取這裡）
  "${RSYNC[@]}" \
    "$LOCAL_ROOT/Dictionaries/mdx_source/abhidhanacintamani/_mdd_resources/" \
    "$REMOTE:/opt/kosa/data/mdx_source/abhidhanacintamani/_mdd_resources/"
}

sync_homepage() {
  echo "▶ 同步首頁 → /var/www/kosa-homepage/"
  # 目錄下其餘檔案都是 www-data:www-data；rsync -a 從本機同步只會帶本機的 uid/gid
  # 過去，要靠遠端 sudo 明確 chown 回來，不然跟鄰居檔案對不上。
  # 260804：favicon.png/apple-touch-icon.png 之前一直沒真的部署過（Caddy 有 handle
  # 塊但檔案從沒同步上去，兩個都 404）——現已用 static/img/favicon.svg 這份既有設計
  # 透過 rsvg-convert 產出兩個 PNG，一併加進同步範圍。
  "${RSYNC[@]}" "$APP_DIR/homepage/index.html" "$APP_DIR/homepage/favicon.png" \
    "$APP_DIR/homepage/apple-touch-icon.png" "$REMOTE:/var/www/kosa-homepage/"
  ssh "$REMOTE" "sudo chown www-data:www-data /var/www/kosa-homepage/index.html /var/www/kosa-homepage/favicon.png /var/www/kosa-homepage/apple-touch-icon.png"
}

sync_ocr() {
  echo "▶ 同步 OCR 文獻庫（僅成品 md + provenance，約 33M）→ /opt/kosa/content/06_completed/"
  "${RSYNC[@]}" --delete --delete-excluded --prune-empty-dirs \
    --include='*/' \
    --include='Higher_Sanskrit_Grammar_MR_Kale' \
    --include='*_complete.md' \
    --include='provenance.json' \
    --exclude='*' \
    "$LOCAL_ROOT/ocr/06_completed/" "$REMOTE:/opt/kosa/content/06_completed/"
}

case "$ACTION" in
  code)     sync_code ;;
  data)     sync_data ;;
  ocr)      sync_ocr ;;
  homepage) sync_homepage ;;
  all)      sync_code; sync_data; sync_ocr; sync_homepage ;;
  *) echo "用法: bash deploy/sync.sh [code|data|ocr|homepage|all] [ovh|do|oracle]"; exit 1 ;;
esac

echo "✓ 同步完成（目標：${REMOTE}）。"
echo "  code 目標已自動完成 chown + restart；data/ocr/homepage 不需要重啓應用。"
