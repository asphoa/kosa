# corpus-site 部署運維手冊（DO VPS）

線上地址：**https://corpus.asphodelus.me**

## 拓撲
- VPS：`do-vps`（159.89.196.70，新加坡，Ubuntu 24.04，SSH 22022 僅密鑰）
- 應用：`/opt/corpus/app/`，獨立非特權用戶 `corpus`，venv 在 `/opt/corpus/venv`
- 賬號庫（可寫）：`/opt/corpus/appdata/corpus.db`
- 數據（只讀服務）：`/opt/corpus/data/`（dict.sqlite、heritage_grammar.sqlite、mdx/、mdx_source/）
- OCR 文獻庫：`/opt/corpus/content/06_completed/`
- 進程：systemd `corpus-site.service` → waitress `127.0.0.1:8000`
- 入口：Caddy 站點塊 `corpus.asphodelus.me` 反代 8000，自動 HTTPS
- DNS：Cloudflare A 記錄 `corpus` → 159.89.196.70（灰雲 DNS only）
- 配置：`/opt/corpus/corpus.env`（含 SECRET_KEY，root:corpus 640）

## 常用操作
```bash
# 看服務狀態 / 日誌
ssh do-vps "systemctl status corpus-site"
ssh do-vps "journalctl -u corpus-site -n 50 --no-pager"

# 重啓 / 停 / 起
ssh do-vps "systemctl restart corpus-site"

# 更新代碼後（本地改完）
bash deploy/sync.sh code
ssh do-vps "chown -R corpus:corpus /opt/corpus/app && systemctl restart corpus-site"

# 更新數據（詞典/語法庫）
bash deploy/sync.sh data
ssh do-vps "chown -R corpus:corpus /opt/corpus/data && systemctl restart corpus-site"

# 更新 OCR 文獻庫
bash deploy/sync.sh ocr
ssh do-vps "chown -R corpus:corpus /opt/corpus/content"
```

## 賬號
- 首次訪問 https://corpus.asphodelus.me/register **第一個註冊的賬號自動成爲管理員**（免邀請碼）
- 之後註冊需管理員生成的邀請碼

## 加固保持不變
- 未碰：SSH 配置、ufw（22022/80/443/8443）、VPN(Xray/3X-UI)、panel Caddy 塊
- corpus 服務以非特權用戶跑，systemd 沙箱（ProtectSystem=strict，只能寫 appdata）
- Caddy 改動有備份：`/etc/caddy/Caddyfile.bak.*`

## 坑記錄
- Caddy 新建 per-site 日誌文件會 permission denied（caddy systemd 沙箱）→ 須先
  `install -o caddy -g caddy -m644 /dev/null /var/log/caddy/corpus.access.log` 再 reload
- db.py：賬號庫目錄取 `DB_PATH.parent`（非 app/data），以保 app 目錄只讀
