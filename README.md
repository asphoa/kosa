# Kośa — Sanskrit / Buddhist / Pali learning platform

**Live site:** https://kosa.asphodelus.me

Kośa is an open learning platform for Sanskrit (with Buddhist and Pali material), built and maintained by Jiayue Kang (PhD student in Sanskrit & Indology, Silpakorn University, Bangkok) as part of an AI-assisted Sanskrit curriculum for Thai university undergraduates. It combines digitised dictionaries, a corpus reader with grammatical analysis, grammar drills with Anki import/export, semantic (vector) search over texts, and AI tutoring — in Thai, English and Chinese.

Since August 2026 it has been used in university Sanskrit courses in Thailand, with about 37 registered student accounts.

This public repository is the code of the live site. Copyrighted book texts, lecture transcripts and server addresses are not included; the site's own deployment keeps them separately.

---

# Kosa 網站

梵語 OCR 語料庫 + 詞典項目的私有展示站。登錄後可見進度儀表盤與文獻庫。

## 技術棧

全純 Python（兼容 Python 3.14，無需編譯二進制依賴）：

- **Flask** — Web 框架
- **markdown-it-py** — 把 OCR 成品 Markdown 渲染成 HTML
- **waitress** — 生產 WSGI 服務器
- **sqlite3 + hashlib.scrypt**（標准庫）— 帳號存儲與密碼哈希

## 目錄結構

```
kosa-site/
├── app/
│   ├── config.py          # 配置（路徑、密鑰，可用環境變量覆蓋）
│   ├── db.py              # SQLite 建表與讀寫
│   ├── auth.py            # 密碼哈希(scrypt) + 登錄保護
│   ├── content.py         # 掃描 OCR 成品、合並元數據、渲染（帶緩存）
│   ├── markdown_render.py # Markdown→HTML + 目錄抽取 + 清頁碼注釋
│   ├── views_auth.py      # 註冊/登錄/登出路由
│   └── views_main.py      # 儀表盤/文獻庫/閱讀路由
├── templates/             # Jinja 模板
├── static/css/site.css    # 設計系統（羊皮紙學術風）
├── content/
│   ├── project.json       # 儀表盤敘事數據（統計/流水線/主線/遺留）
│   └── catalog.json       # 各書顯示元數據（標題/作者/分類/狀態）
├── data/                  # SQLite 庫 + 密鑰（不入版本控制）
├── scripts/make_invite.py # 生成邀請碼
├── wsgi.py                # WSGI 入口
└── run.sh                 # 本地啓動
```

## 本地運行

```bash
bash run.sh                      # 打開 http://localhost:8000
```

首次註冊的帳號自動成為**管理員**（免邀請碼）；之後的用戶註冊需邀請碼。

## 生成邀請碼

```bash
./.venv/bin/python scripts/make_invite.py 3 "給師弟"   # 生成 3 枚
./.venv/bin/python scripts/make_invite.py --list       # 列出全部
```

## 環境變量

| 變量 | 默認 | 說明 |
|---|---|---|
| `KOSA_CONTENT_ROOT` | `~/Claude/ocr/06_completed` | OCR 成品目錄 |
| `KOSA_DB` | `data/kosa.db` | SQLite 路徑 |
| `KOSA_SECRET_KEY` | 自動生成存 `data/secret_key` | 會話簽名密鑰 |
| `KOSA_HTTPS` | 空 | 設爲非空則 cookie 僅走 HTTPS（上線時開）|
| `KOSA_SITE_TITLE` | `Kosa` | 站名 |

## 待辦（後續階段）

- 階段 3：詞典全文檢索（從 `mdx_source/`、`data/` 建 SQLite FTS）
- 部署：Cloudflare A 記錄 + Caddy 站點塊 + systemd 服務 + 自托管字體 + sync.sh
