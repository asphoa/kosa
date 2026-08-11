# kosa-site 橋接 worker（多工具版，260811 T3.6）

這是跑在**你自己的 Mac 上**、不是伺服端的一支輪詢腳本。它每 30 秒（由
launchd 喚起）打一次 kosa-site 正式站的橋接 API，看有沒有排隊中的任務要跑，
有的話就在本機呼叫一個 CLI 工具（codex／claude／agy 三選一，依任務要求）
產生結果，再把結果回報給伺服端。

泛化自 `~/Claude/scripts/kosa_agent_worker.py`（舊版、只認 codex、單一共用
token）——這份 repo 內的新版取代它，見下面「遷移舊 worker」一節。

## 派工現況（260811 T3.6 收尾更新）

T3.6 剛完成時，伺服端 `claim_next()`（`app/agent_tasks.py`）的 `RETURNING`
子句還沒選 `tool` 這一欄，`poll()` 回應的 task JSON 裡缺 `"tool"` 鍵——這支
腳本雖然有 codex/claude/agy 三個轉接器，伺服端卻沒辦法告訴它某一筆任務該用
哪一個。**這個缺口已經補上**：`claim_next()` 現在回傳 `tool`，且只會把任務
派給廣播過該工具的 worker（見 `poll()` 傳給 `claim_next()` 的 `tools`
參數）；`views_roundtable.py::api_call_local` 也從硬編碼只認 `local:codex`
放寬成接受任何 `local:<tool>`，正確帶出對應的 `tool` 值建任務。

`kosa_bridge_worker.py` 讀到的 `task["tool"]` 現在是伺服端真正回報的值，
`task.get("tool") or "codex"` 那句退回值只在極舊、還沒升級的伺服端上才會
觸發（正常情況不會用到）。實務上仍然是：**只有 `KOSA_WORKER_TOOLS` 裡列出
的工具才會真的收到任務**——沒列的工具，伺服端根本不會派給這台 worker（見
`claim_next()` 的 `tool IN (...)` 過濾），不是靠這支腳本自己事後判定
`tool_not_configured` 擋下來。

access 層面仍是刻意收緊的：建立 `local:<tool>` 席位/呼叫 `/call_local`
今天仍只有 creator（站長本人）能做（`app/engines.py::engine_spec_ok()` →
`app/roles.py::agent_allowed()`，預設 `KOSA_AGENT_ACCESS=creator`）——
claude/agy 轉接器的「地基」已經鋪好、真的能被派工，但誰能用這整套功能仍是
另一個獨立、之後才會做的決定，不隨這次修補自動放寬。

## 設定步驟

1. **建立 worker 身分、拿到 token**：用你自己的帳號登入 kosa-site，在
   `/admin/agent` 頁面（或直接呼叫 `POST /api/bridge/workers`）建立一個新
   worker，記下回應裡的 `token`——**只有這一次機會看到明文**，資料庫只存
   雜湊。

2. **設定憑證檔**：複製 `bridge_worker/kosa_bridge_worker.env.example` 到
   repo **之外**的位置（預設腳本會去讀 `~/Claude/kosa_bridge_worker.env`，
   不設 `KOSA_BRIDGE_WORKER_ENV` 就用這個路徑），填入上一步拿到的
   `KOSA_WORKER_TOKEN`，`chmod 600`。**不要把填好的檔案留在 repo 目錄
   裡**——`bridge_worker/*.env` 已經在 `.gitignore` 擋了，但正確的位置本
   來就不該在版控目錄下。

3. **決定要跑哪些工具**：`KOSA_WORKER_TOOLS` 預設只有 `codex`（唯一今天
   實際會被派到工作的工具，也是唯一 `enabled_by_default=True` 的轉接器）。
   要不要加 `claude`，見下一節；要不要加 `agy`，見下下一節的風險警告——
   **兩節都要先讀過再決定**，不是先加進設定檔再說。

## 啟用 claude 轉接器之前

`claude` 轉接器（`build_argv_claude`）預設關閉（`enabled_by_default:
False`）。啟用前要知道：**Claude Code 的非互動模式沒有對應 codex
`-s read-only` 的 OS 層沙箱**——這裡的限制完全建立在旗標紀律上（`--tools
""` 停用全部內建工具、`--strict-mcp-config` 不掛任何 MCP、
`--permission-mode plan` 多一道保險），是明顯弱得多的保證。這三個旗標的
組合有沒有真的頂用，要靠真正的 prompt injection 探針去驗證，不是讀完這段
說明就能確認——這是 T3.8 的工作範圍，還沒做。在 T3.8 針對 claude 跑過注入
探針之前，不建議把 `claude` 加進 `KOSA_WORKER_TOOLS` 用在會接觸不受信任內
容（例如圓桌討論串裡其他參與者的輸出、使用者上傳文獻）的任務上。

## 啟用 agy（Antigravity/Gemini）之前，請先讀這段

這條轉接器跑的是**你自己的 Google 帳號**，不是網站的帳號。啟用它，代表你允許這個
bridge worker 用你自己登入的那個 Google 身份去呼叫 Antigravity（Gemini）。

**為什麼要特別講這個**：Antigravity 的服務條款第 6 條明文禁止用第三方工具/腳本存取
這個服務；Google 官方開發者論壇上已經有多起帳號被封的真實案例，包含付費訂閱戶。
已知會提高風險的模式是「腳本化＋高頻＋多個帳號輪流打」——這正是 bridge worker 這種
自動化調用方式,不是理論上的假設風險。

**風險由誰承擔**：連上 agy 這個轉接器的人自己承擔封號風險，網站不承擔、也無法替你
排除這個風險。這不是一句放在小字裡應付了事的免責聲明——是先把代價講清楚，讓你自己
決定要不要接。

**如果還是要接，這樣能降低一點風險**：
- 用一個不是你主力、不是唯一在用的 Google 帳號來接，不要拿日常帳號冒險。
- 避免長時間連續、高頻率地使用；批量/密集調用的風險遠高於偶爾用一下。
- 一旦帳號跳出任何異常驗證關卡（手機驗證、"Verify your info"之類），先停用這個
  worker 上的 agy 轉接器,查清楚狀況再決定要不要繼續。

真的要啟用，把下面的 agy 區塊取消註解，並照著填你自己的帳號設定。

```
# .env 檔案裡：
KOSA_WORKER_TOOLS=codex,agy
# KOSA_AGY_MODEL=Gemini 3.1 Pro (High)   # ⚠ 必須是顯示名稱,不是 model id——見下方連結
```

另外兩個跟 agy 有關、值得知道的既有事實（都記在這個專案的長期記憶裡，不是
這次新發現的）：

- `agy` 沒有暴露「從 stdin 讀 prompt」這個選項，這支 worker 對 agy 的 prompt
  傳遞方式因此是 argv（唯一的例外，其餘兩個轉接器都走 stdin）——細節與風險
  見 `kosa_bridge_worker.py` 裡 `build_argv_agy()` 的 docstring。
- `--model` 必須填 `agy models` 列出的**顯示名稱**（例如
  `"Gemini 3.1 Pro (High)"`），不是內部 model id——用 id 會被靜默降級成
  Flash，且不會報錯（`reference_agy_model_name_trap.md`）。

## 註冊 launchd LaunchAgent

參照 `me.USER.kosabridge.plist.template`（檔案內有完整的替換步驟）。這一步
需要 `launchctl bootstrap`，在 Claude Code 的沙箱裡會因為 launchd 走 XPC 被
擋下（`Bootstrap failed: 5: Input/output error`，不是 plist 真的壞了）——
交給人工在自己的終端機執行，或明確要求 Claude Code 繞開沙箱執行這一步。

## 遷移舊 worker（人工操作，本流程不會自動做）

這支腳本取代 `~/Claude/scripts/kosa_agent_worker.py`（單一共用 token、只認
codex 的舊版）。等這份 repo 內的新版 worker 完成上面的註冊步驟、確認能穩定
poll 到伺服端、跑過幾輪真實任務之後：

1. 卸載舊的 LaunchAgent：
   `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/me.asphodelus.kosaagent.plist`
2. **不要刪除** `~/Claude/scripts/kosa_agent_worker.py` 或它的 `.env`
   檔——照專案既定慣例（見 kosa-site 專案 CLAUDE.md「文件版本管理紀律」），
   任何涉及憑證/正在跑的流程的東西，刪除都是需要明確人工動作的一步，不是
   自動化流程的一部分。確認新版穩定一段時間之後，你自己決定要不要清掉。
3. 舊版用的 `KOSA_BRIDGE_TOKEN`（單一共用 token，T3.2 已經退役這個機制）
   如果還留著，可以在 kosa-site 後台把它對應的舊 worker 身分撤銷掉——但這
   一步跟「舊版腳本還在不在硬碟上」是兩件事，撤銷 token 不等於刪腳本，反
   過來也一樣。

## 目錄裡的檔案

- `kosa_bridge_worker.py` —— worker 主體（多工具轉接器登記表 `TOOL_ADAPTERS`
  + 單次執行 + launchd 節奏 + fcntl 單實例鎖 + 敏感輸出攔截 + 本機帳本）。
- `kosa_bridge_worker.env.example` —— 憑證/設定檔範本，複製到 repo 外面填。
- `me.USER.kosabridge.plist.template` —— launchd 樣板，檔案內有替換步驟。
- `README.md` —— 這份文件。
