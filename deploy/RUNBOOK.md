# kosa-site 部署運維手冊（OVH RISE-1 裸機）

線上地址：**https://kosa.asphodelus.me**
（舊域名 corpus.asphodelus.me 已棄用且該台 Oracle VPS 已於 260731 刪除；現行唯一伺服器見下。）

## 拓撲
- 伺服器：`ovh-rise1`（OVH RISE-1 新加坡裸機，SSH 僅走 Tailscale 內網、公網僅開 80/443，Ubuntu 24.04 LTS，SSH 僅密鑰；IP 見本機 `~/.ssh/config`）——**⚠ 舊的 Oracle VPS（`oracle-sanskrit`）與 DO VPS（`do-vps`）已於 2026-07-31 刪除，不是替補而是唯一伺服器，見記憶 `project_ovh_rise1_server`**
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

## 回滾（260806 補）

`deploy/sync.sh code` 每次成功部署前都會自動打一個 `deploy-YYMMDD-HHMM` 標籤，並拒絕在
工作樹不乾淨時執行（見腳本內註解）。出事時：

```bash
# 看有哪些部署標籤可以回
git tag -l 'deploy-*' | tail -10

# ① 應急：把工作區檔案改回某個舊標籤的內容，重新部署，不動 git 歷史/分支指標
git checkout <舊 tag 名> -- .
bash deploy/sync.sh code ovh
# 確認伺服器正常後，把本機工作區恢復回最新（伺服器上跑的仍是剛回滾的舊版本）：
git checkout main -- .

# ② 事後定案：如果真的要讓 main 從此就是這個回退後的狀態（不是應急，是要長期採用），
#   用 revert 疊一個新 commit 抵銷壞掉的改動，不要用 reset --hard 抹掉歷史：
git revert <出問題的 commit>
```

只改代碼（`sync.sh code`）用得到 tag 回滾；`kosa.db` schema 出問題另有 A.4 那條
「部署前先拍帶日期副本」的伺服器端備份可以還原，兩者是分開的兩條退路。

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
- **260804：`app/ai_cache.py` 曾把快取庫寫死在 `_APP_ROOT/"data"`**（即 `app/data/`），
  在 `ProtectSystem=strict` 下唯讀，炸 `sqlite3.OperationalError: unable to open
  database file`。已改用 `config.DB_PATH.parent`（同 db.py 的寫法）。**任何新模組要
  寫檔案，一律先問：這個路徑是不是從 `_APP_ROOT`/`BASE_DIR`/`Path(__file__)` 算出來
  的？是的話它在生產環境唯讀，會炸。** 唯一可寫目錄只有 `/opt/kosa/appdata`。
- **260804：`static/reader/audio_cache/` 是伺服器上手動建的 symlink**，指向
  `/opt/kosa/appdata/audio_cache/`（同一個「app 目錄唯讀」問題——`ai_cache.py` 的
  `put_audio()` 原本會把 WAV 寫進 `static/reader/audio_cache/`，同樣會被
  `ProtectSystem=strict` 擋下）。`deploy/sync.sh` 的 `sync_code()` 已加
  `--exclude 'static/reader/audio_cache'`，重新部署代碼**不會**動到這個 symlink，
  但如果哪天伺服器重建（不是照這份手冊走，而是憑印象重建），這一步很容易漏掉——
  重建順序：`mkdir -p /opt/kosa/appdata/audio_cache && chown kosa:kosa` 同一個，
  再 `ln -s /opt/kosa/appdata/audio_cache /opt/kosa/app/static/reader/audio_cache`。

## 部署政策（半公開階段起，260804 訂定）

> 背景：網站已進入有真實學生使用的階段，不能再隨意改動；260804 當天連續踩到兩個坑
> （`ai_cache.py` 寫死唯讀路徑、改名時漏改的兩支備份腳本讓帳號庫兩小時沒備份）都是
> 「本機測過看起來沒事，正式環境的限制本機根本測不出來」這個形狀。以下清單就是為了
> 接住這類問題。

### A. 部署前檢查清單——每次 `sync.sh code ovh` 之前

1. **乾淨的工作樹**：先跑 `git status`。自己的改動先 commit；如果工作樹裡混著
   **別的 session** 尚未提交的改動，不要跑 `sync.sh code`（它會把整個工作樹一起
   推上去）——要嘛協調一下，要嘛只 rsync 自己真正碰過的那幾個檔案。
2. **本機功能煙測**：本機跑起來，把改到的頁面/功能實際點過一遍，看瀏覽器主控台
   跟終端機有沒有錯誤。這一步永遠不能省。
3. **正式環境差異檢查**——對每個改動過的檔案回答：
   - **有沒有寫檔案或資料庫？** → 寫入路徑必須是從一個可覆蓋的 config/env
     算出來的（像 `KOSA_DB` 那樣），最終要落在 `/opt/kosa/appdata` 底下。任何從
     `_APP_ROOT` / `BASE_DIR` / `Path(__file__)` 算出來的寫入路徑都是 bug（生產環境
     systemd `ProtectSystem=strict`，app 目錄本身唯讀）。快速自查：
     `grep -rn "mkdir\|write_text\|write_bytes\|sqlite3.connect" app/`
   - **有沒有讀環境變數或本機路徑？** → 確認 `deploy/kosa.env` 裡有對應設定。
   - **有沒有呼叫外部服務？** → 確認伺服器端連得到、金鑰在。
4. **改到 kosa.db 的 schema？** → 部署前先在伺服器上拍一份帶日期的副本：
   `ssh ovh-rise1 "sudo cp /opt/kosa/appdata/kosa.db /opt/kosa/appdata/kosa.db.bak-YYMMDD-<原因>"`
5. **改動任何「承重字串」**（路徑、服務名、Unix 帳號、網域、環境變數名）？→ 部署前
   先做一次影響範圍 grep，**範圍不只這個倉庫**：`~/Claude/scripts/`、
   `~/Library/LaunchAgents/`、這份 RUNBOOK、伺服器上的 Caddyfile。（260804 改名
   當天就是這樣漏改了兩支活在倉庫外的備份腳本，導致帳號庫兩小時沒備份。）

### B. 部署後驗證——每次部署都做，60 秒，沒有例外

1. `ssh ovh-rise1 "systemctl is-active kosa-site"`（`sync.sh` 已內建這步）。
2. `ssh ovh-rise1 "journalctl -u kosa-site -n 30 --no-pager"`——不該有 traceback。
3. 實際打開/curl 你改動過的那幾個頁面或端點，正式站上、登入狀態下都看一眼。
   500 錯誤現在抓到是一分鐘的事；被學生先發現，是信任問題。

### C. 備份政策

**三條獨立防線，缺一不可**（260806 補：之前這裡只寫了政策，跟實際在跑的腳本
對不上——`discussions.db`/`model_catalog.db`/`ai_cache.db` 曾經完全沒被任何一條
線覆蓋到，見下表「涵蓋範圍」欄）：

| 防線 | 腳本 | 觸發 | 對象 | 存放地 | 保留 |
|---|---|---|---|---|---|
| ① 伺服器→DMIT | `/usr/local/bin/backup_kosa_restic.sh`（伺服器上，root，`kosa-restic-backup.timer`） | 每小時 | 四庫（`.backup()` 快照＋integrity_check）+ `/opt/kosa/data` | DMIT（`<old-backup-host>`，restic） | keep-hourly 24 + daily 7 + weekly 4 + monthly 6 |
| ② Mac→本機/Zeit（帳號庫專用） | `~/Claude/scripts/ovh_rise1_accountdb_hourly.sh`（launchd `me.asphodelus.ovhrise1accountdb`） | 每小時 | 只有 `kosa.db`（`.backup()` 快照＋users 計數校驗） | `~/Claude/backups/ovh-rise1-accountdb/`（+ Zeit 有掛載再多一份） | 72 份（3 天） |
| ③ Mac→本機/Zeit（全站鏡像） | `~/Claude/scripts/ovh_rise1_backup.sh`（launchd `me.asphodelus.ovhrise1backup`） | 每日 09:15 | `kosa.db`（`.backup()`）+ `/opt/kosa/{app,data,content}` 鏡像 + 三個靜態站 + Caddyfile/systemd 單元 + restic 快照到 Zeit；順帶核對防線①的心跳檔新鮮度 | `~/Claude/backups/ovh-rise1-mirror/` + `/Volumes/Zeit/Claude/backups/restic-ovh-rise1` | restic：14 日 + 8 週 + 6 月 |

**涵蓋範圍**（哪條防線真的備到哪個庫，不是全部三條都覆蓋全部四庫）：
`kosa.db` 三條都有；`discussions.db`/`model_catalog.db`/`ai_cache.db` 只有防線①覆蓋
（appdata 目錄不在防線③的 rsync 範圍內，防線②只拉 kosa.db）——**這三個庫的異地備份
完全依賴防線①**，防線①的心跳檔（`/opt/kosa/appdata/.backup-heartbeat`）新鮮度
因此格外重要，見下方驗證第 2 層。

**方法**：一律 `sqlite3` 一致性快照（`.backup()` API，不要直接複製活著的 .db 檔）。
備份存放地必須跟 OVH 賬號本身物理獨立（Oracle 鎖死事故的教訓）——DMIT 與 Mac/Zeit
都不在 OVH 底下，兩個供應商都掛只是巧合概率低，不是同一次事故能一起拖死的關係。

**驗證（這是之前缺的一環）——三層，缺一層都不算數：**
1. *快照當下*：每次拉快照都跑 `PRAGMA integrity_check` + `SELECT count(*) FROM users`
   並記錄；失敗就刪掉這份壞快照，不留著充數。
2. *獨立的新鮮度檢查*（不是備份腳本自己回報）：最新一份 kosa.db 快照如果超過
   26 小時沒更新，或用戶數比前一份少，就要示警——示警不是擋下來（刪帳號本來就
   合法），但要真的出現在會看到的地方（週五例行 routine 報告或 email 提醒），
   log 檔裡的一行 FAIL 沒人看，不算監控（260731 那次 restic 連續 3 天記錄失敗
   沒人發現，就是這樣壞的）。
3. *復原演練*：每月一次，把最新快照拿出來用 sqlite3 開開看——查完整性、查用戶數、
   查某個已知學生的 SRS 資料還在。5 分鐘的事。沒實際復原過的備份只是個假設。

### D. 明確不做的事（配這個規模——一個人維護、個位數到幾十個用戶的學術站）

不建 staging 環境、不建 CI/CD、不上容器、不強制自動化測試套件、不上商用級的
uptime 監控服務。上面 A/B 兩份清單就是這個規模該有的替代品。等用戶數漲十倍或
出現第二個維護者，再回頭重新評估。
