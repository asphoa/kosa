# Schema 遷移：現行機制與索引

260806 三方 AI + Fable 評審一致結論：本站規模（單人維護、四個庫合計數 MB、無 ORM）
不該上 Alembic——那是為多人協作、頻繁 schema 演進的專案設計的重型工具。

**現行機制已經是規範建議的「手寫遷移」，不需要新機制取代**：每個庫的
`get_db()`/`get_conn()` 啟動時都會跑一次冪等的 `migrate()`/`_migrate()`：

- 用 `PRAGMA table_info(<table>)` 檢查欄位是否已存在，缺的才 `ALTER TABLE ... ADD COLUMN`
  （冪等——同一條 ALTER 對已遷移過的庫會被欄位存在檢查跳過，可放心每次啟動都跑）。
- 一次性、不可重跑的遷移（例如清零歷史髒資料）用 `PRAGMA user_version` 當標記，
  跑過一次就把版本號往上推，之後啟動不會重跑。
- 每條遷移在原始碼裡緊跟著一段註解，說明**為什麼**要改、**什麼時候**改的、
  改的當下依據的是哪次事故或哪個功能需求——這份索引只是把它們集中列出來方便查找，
  詳細理由回原始碼讀。

**新增一條遷移的做法**：直接在對應檔案的 `migrate()`/`_migrate()` 函式裡加一段
`if <欄位不在> then ALTER TABLE ...`，或（一次性遷移）用下一個 `PRAGMA user_version`
編號起新的 `if version < N` 區塊。不要新開一套機制、不要引入外部工具。

**部署前**：改到 schema 的部署，先在伺服器上拍一份帶日期的 `kosa.db` 副本
（見 `deploy/RUNBOOK.md` 部署政策 A.4），出事有得回退。

## 索引（按庫分；只列「加了什麼」，理由見原始碼註解）

### kosa.db —— `app/db.py migrate()`

| 何時 | 加了什麼 |
|---|---|
| （早期，無日期註記） | `invites` 補 `max_uses`/`uses`/`expires_at`/`cohort`；`users` 補 `cohort`/`full_access`/`email` |
| 2026-08-03（`user_version` v1） | 一次性清零所有歷史 `users.full_access = 1`（開放註冊時期誤發的權限） |
| 2026-08-04（`user_version` v2） | 一次性清零所有歷史 `users.is_admin = 1`（同一形狀的歷史髒資料） |
| 260804d §4.3 | `contact_messages` 補 `status`/`parent_id`/`context_kind`/`context_ref` |
| 260805 | `feedback` 補 `screenshot`（DOM 近似截圖） |
| 260806c CP5-4 | `user_sources` 補 `chars_extracted`，並對既有行從落盤的 `extracted.txt` 回填字元數 |

### discussions.db —— `app/discussions.py _migrate()`

| 何時 | 加了什麼 |
|---|---|
| （無日期註記） | `messages` 補 `participant_id`（圓桌訊息指到席位） |
| 260806c CP1-1 | `threads` 補 `scope`/`scope_label`（章/整書/跨書範圍） |

### ai_cache.db —— `app/ai_cache.py _migrate()`

| 何時 | 加了什麼 |
|---|---|
| 260804 | `translate_cache` 加 `engine` 欄位，整表重建搬遷（RENAME→CREATE→INSERT→DROP），
  舊資料一律標 `engine='mitra_en'` |

### model_catalog.db

純快取（OpenRouter 模型目錄，TTL 6 小時），無累積遷移歷史——表結構變了可以直接
整庫刪除，下次請求會自動重建。
