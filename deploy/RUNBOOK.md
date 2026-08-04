# kosa-site 部署運維手冊（OVH RISE-1 裸機）

線上地址：**https://kosa.asphodelus.me**
（舊域名 corpus.asphodelus.me 已棄用且該台 Oracle VPS 已於 260731 刪除；現行唯一伺服器見下。）

## 拓撲
- 伺服器：`ovh-rise1`（OVH RISE-1 新加坡裸機，Tailscale IP `100.97.2.43` 為 SSH 唯一入口，公網僅開 80/443，Ubuntu 24.04 LTS，SSH 僅密鑰）——**⚠ 舊的 Oracle VPS（`oracle-sanskrit`）與 DO VPS（`do-vps`）已於 2026-07-31 刪除，不是替補而是唯一伺服器，見記憶 `project_ovh_rise1_server`**
- 應用：`/opt/kosa/app/`，獨立非特權用戶 `kosa`，venv 在 `/opt/kosa/venv`
- 賬號庫（可寫）：`/opt/kosa/appdata/kosa.db`
- 數據（只讀服務）：`/opt/kosa/data/`（dict.sqlite、heritage_grammar.sqlite、mdx/、mdx_source/）
- OCR 文獻庫：`/opt/kosa/content/06_completed/`；HTML 學習版：`/opt/kosa/app/content/html_books/`
- 進程：systemd `kosa-site.service` → waitress `127.0.0.1:8000`（4 線程）
- 入口：Caddy 站點塊 `kosa.asphodelus.me`，自動 HTTPS
  - `/` → Caddy 直接服務 om 落地頁（`/var/www/kosa-homepage/index.html`，源 `homepage/index.html`）
  - 其餘 → 反代 8000（Flask）
- 配置：`/opt/kosa/kosa.env`（含 SECRET_KEY 與 KOSA_* 路徑覆蓋）

## 常用操作
```bash
# 看服務狀態 / 日誌
ssh ovh-rise1 "systemctl status kosa-site"
ssh ovh-rise1 "journalctl -u kosa-site -n 50 --no-pager"

# 重啓
ssh ovh-rise1 "sudo systemctl restart kosa-site"

# 更新代碼後（本地改完，含 app/ 與 content/）
bash deploy/sync.sh code ovh
ssh ovh-rise1 "sudo chown -R kosa:kosa /opt/kosa/app && sudo systemctl restart kosa-site"

# 更新數據（詞典/語法庫）
bash deploy/sync.sh data ovh
ssh ovh-rise1 "sudo chown -R kosa:kosa /opt/kosa/data && sudo systemctl restart kosa-site"

# 更新 OCR 文獻庫
bash deploy/sync.sh ocr ovh
ssh ovh-rise1 "sudo chown -R kosa:kosa /opt/kosa/content"

# 更新 om 落地頁（Caddy 直服，不隨 sync.sh code）
rsync -a homepage/index.html homepage/fonts_embed.css ovh-rise1:/tmp/kosa-home/
ssh ovh-rise1 "sudo cp /tmp/kosa-home/* /var/www/kosa-homepage/"
```

## 賬號
- **開放自助註冊**：https://kosa.asphodelus.me/register 任何人可註冊，**無需邀請碼**
  （2026-07-06 改；面向 7/10 開學的學生）。首個註冊者自動成為管理員；線上已有管理員，
  故後續註冊皆為普通用戶。防濫用：註冊表單帶蜜罐隱藏欄 + 每 IP 輕量限流
  （見 views_auth.py，限額寬到不擋一個班共用校園 IP 同時註冊）。
- 邀請碼機制仍保留在庫與 /admin，但註冊不再強制。
- 預發賬號批件（student01–30 等）在 `data/students_20260710/`，走 scp+sqlite3 灌庫，與開放註冊並存。

## 加固保持不變
- 未碰：SSH 配置、ufw、VPN、panel/其他站 Caddy 塊（reverie/yinyun 等同機）
- kosa 服務以非特權用戶跑，systemd 沙箱（ProtectSystem=strict，只能寫 appdata）
- Caddy 改動有備份：`/etc/caddy/Caddyfile.bak.*`

## 坑記錄
- Caddy 新建 per-site 日誌文件會 permission denied（caddy systemd 沙箱）→ 須先
  `install -o caddy -g caddy -m644 /dev/null /var/log/caddy/kosa.access.log` 再 reload
- db.py：賬號庫目錄取 `DB_PATH.parent`（非 app/data），以保 app 目錄只讀
- ssh/rsync 到 VPS 須繞沙箱（IP 不在白名單 + 讀 ~/.ssh 私鑰）
