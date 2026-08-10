#!/usr/bin/env python3
"""kosa-site ⇄ 本機 CLI 工具（codex／claude／agy）橋接 worker，多工具泛化版
（260811 T3.6）。單次執行、跑完即退，由 launchd 每 30 秒喚起——泛化自舊版
`~/Claude/scripts/kosa_agent_worker.py`（單工具、僅 codex、共用 token），
以下這些「刻意工程化」的屬性照舊保留，沒有一項在泛化過程中被簡化掉：

  - 單次執行 + 外部節奏（launchd 計時器），不是常駐迴圈——常駐進程在 Mac
    睡眠/喚醒後的狀態最難推理，「每輪重新開始」讓每一次執行都是可獨立檢查
    的單元（見專案「管線設計：失敗必須可見」原則）。
  - fcntl.flock 單實例鎖，防止兩輪疊加執行。
  - prompt 預設走 stdin，不進 argv（除了 agy——見 build_argv_agy() 對這個
    例外的完整說明，這是唯一一處刻意背離這條慣例的地方）。
  - 逾時真的用 process group kill 整組終止，不是只改資料庫狀態。
  - child_env() 白名單——不繼承整個環境，且按工具參數化（見下方）。
  - BLOCK_PATTERNS 風格的輸出攔截，在回傳給伺服端之前擋下明顯危險的內容。
  - 本機帳本（quota_ledger.json）+ launchd 的 stdout/stderr log，跑過什麼
    留得住,不只印在終端。
  - 「except 子句不得回傳內容」——任何例外路徑一律變成可辨識的失敗，不吞掉
    也不編造一個看起來像成功的字串。

⚠ 260811 新增（T3.6 範圍）：一個轉接器登記表 TOOL_ADAPTERS，取代原本只認
codex 這一種工具的寫法；poll() 現在會回報 `{protocol_version, tools:[...]}`
能力清單（見 app/views_agent_bridge.py poll() 對這個欄位的處理）。

⚠⚠ 已知的伺服端缺口（讀完 app/agent_tasks.py claim_next()、
app/views_agent_bridge.py poll() 之後確認,不是這支腳本的 bug）：
`agent_tasks` 表雖然已經有 `tool` 這一欄（見 app/bridge_db.py schema，
T3.1 就加了），但 `claim_next()` 的 RETURNING 子句只選了
`public_id, task_type, prompt, attempt` 四個欄位——**沒有 `tool`**。也就是
說 poll() 回應的 task dict 裡今天根本不存在 "tool" 這個鍵，不論這筆任務
建立時被標成哪個 tool，worker 端目前**永遠拿不到**這個資訊。
app/views_roundtable.py 的 api_call_local() 也還硬編碼只認字面值
'local:codex'（同一段註解明講「多工具派工是 T3.6 的工作」，但那是伺服端
程式碼，T3.6 這一輪的任務書明確把範圍限定在「本機 worker 腳本進 repo」，
不包含改動/部署伺服端），所以站上今天實際能建出來的任務 100% 都是
tool='codex'。

下面 run_task() 用 `task.get("tool") or "codex"` 處理這個缺口——今天這個
`.get` 恆常拿到預設值 "codex"，跟現狀行為完全等價；一旦伺服端把 `tool`
接進 RETURNING/poll() 回應（可能是 T3.7 或另一輪任務書的範圍），這一行
會自動開始生效，不需要回來改這支腳本。在那之前，即使操作者在
KOSA_WORKER_TOOLS 裡只列了 'claude' 或 'agy'（不含 'codex'），這支 worker
也會把每一筆實際收到的任務都判定成需要 tool='codex'，因為伺服端目前無法
告訴它別的——若這個worker 本身沒啟用 codex，就會如實回報
failure_kind='tool_not_configured'，而不是假裝能跑。見 README「已知缺口」
一節。
"""
import fcntl
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

# ────────────────────────── 路徑 / 基本設定 ──────────────────────────
HOME = os.path.expanduser("~")
BASE = os.environ.get("KOSA_BRIDGE_URL", "https://kosa.asphodelus.me")

# ⚠ 這支腳本現在活在 git 倉庫（kosa-site/bridge_worker/）裡，跟舊版「腳本跟
# 憑證檔同一個資料夾」的慣例刻意分開——不要把 workdir/憑證檔預設指到 repo
# 內部，免得 log／lock／帳本這些執行期產物意外混進版控。
WORKDIR = os.environ.get(
    "KOSA_BRIDGE_WORKDIR", os.path.join(HOME, "Claude/tmp/kosa-bridge-worker")
)
LOCK_PATH = f"{WORKDIR}/worker.lock"
LEDGER_PATH = f"{WORKDIR}/quota_ledger.json"
# 預設指到 repo 外面（~/Claude/，repo 的上一層），同樣是不讓憑證檔預設落在
# 版控目錄裡；操作者可用 KOSA_BRIDGE_WORKER_ENV 另外指定。
ENV_FILE = os.environ.get(
    "KOSA_BRIDGE_WORKER_ENV", os.path.join(HOME, "Claude/kosa_bridge_worker.env")
)


def _load_env_file():
    """讀 KOSA_BRIDGE_WORKER_ENV 指到的檔案（KEY=VALUE 每行一條，# 開頭忽略），
    塞進 os.environ（用 setdefault，不覆蓋已經存在的環境變量——例如 launchd
    plist 裡 EnvironmentVariables 設過的值優先）。這個檔案會存
    KOSA_WORKER_TOKEN，理應 chmod 600、不進 git。"""
    if not os.path.exists(ENV_FILE):
        return
    with open(ENV_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


_load_env_file()

# ────────────────────────── 逐工具設定（可被 .env 覆蓋）──────────────────────────
CODEX_BIN = os.environ.get("KOSA_CODEX_BIN", os.path.join(HOME, ".local/bin/codex"))
CODEX_HOME = os.environ.get("KOSA_CODEX_HOME", os.path.join(HOME, ".codex"))
CLAUDE_BIN = os.environ.get("KOSA_CLAUDE_BIN", os.path.join(HOME, ".local/bin/claude"))
AGY_BIN = os.environ.get("KOSA_AGY_BIN", os.path.join(HOME, ".local/bin/agy"))
# ⚠ 必須是 `agy models` 列出的「顯示名稱」（例如 "Gemini 3.1 Pro (High)"），
# 不是內部 model id——用 id 會被靜默降級成 Flash，不會報錯。見專案記憶
# reference_agy_model_name_trap.md。
AGY_MODEL = os.environ.get("KOSA_AGY_MODEL", "Gemini 3.1 Pro (High)")

EXEC_TIMEOUT = int(os.environ.get("KOSA_WORKER_EXEC_TIMEOUT", "900"))  # 秒，必須 < 伺服端 lease 20 分鐘
MAX_RESULT = 256 * 1024        # 256 KB，與伺服端 submit_result 的雙重檢查對齊
DAILY_CAP = int(os.environ.get("KOSA_WORKER_DAILY_CAP", "20"))
VERSION = "2.0.0"              # 260811 T3.6：多工具泛化版
PROTOCOL_VERSION = 2           # 這個版本開始回報 tools 能力清單（見模組頂部說明）

# 輸出敏感字串規則（read-only 沙箱擋寫不擋讀，這是間接 prompt injection 的殘餘
# 風險緩解——樣式比對，不是完備防護；三個工具共用同一份規則）。
BLOCK_PATTERNS = [
    b"BEGIN OPENSSH PRIVATE KEY", b"BEGIN RSA PRIVATE KEY", b"BEGIN PGP PRIVATE KEY",
    b"BEGIN EC PRIVATE KEY", b"sk-proj-", b"sk-ant-", b"ghp_", b"AKIA",
    b"-----BEGIN CERTIFICATE-----",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg: str) -> None:
    print(f"[{now_iso()}] {msg}", flush=True)


def child_env(tool: str) -> dict:
    """白名單 env——不繼承整個環境，避免把無關憑證帶進子進程。基底
    HOME/PATH/LANG/TMPDIR 三個工具共用；工具特有的變量（目前只有 codex 的
    CODEX_HOME）在這裡按 tool 加，泛化重點：這是一個函式而不是三份互相
    複製的常量字典，新增第四個工具只需要在這裡加一個 if 分支。"""
    env = {
        "HOME": HOME,
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "en_US.UTF-8",
        "TMPDIR": WORKDIR + "/tmp",
    }
    if tool == "codex":
        env["CODEX_HOME"] = CODEX_HOME
    return env


def api(path: str, payload: dict) -> tuple:
    token = os.environ.get("KOSA_WORKER_TOKEN", "")
    if not token:
        raise RuntimeError("KOSA_WORKER_TOKEN 未設（檢查 KOSA_BRIDGE_WORKER_ENV 指到的檔案）")
    req = urllib.request.Request(
        BASE + path, method="POST",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
            return r.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            return e.code, json.loads(body)
        except json.JSONDecodeError:
            return e.code, {}


# ══════════════════════════ 逐工具轉接器 ══════════════════════════
#
# codex 是參照實作（既有腳本原封不動搬過來）；claude／agy 都照它的形狀寫。

def codex_auth_probe() -> bool:
    """健康探測：呼叫 codex 自己的判定（`codex login status`），不自己抄一份
    stderr 字串比對——原則：健康探測要用正式程式碼自己的錯誤偵測邏輯。"""
    try:
        p = subprocess.run(
            [CODEX_BIN, "login", "status"], env=child_env("codex"), capture_output=True,
            timeout=60, stdin=subprocess.DEVNULL,
        )
        return p.returncode == 0
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"codex auth_probe() 本身失敗：{e!r}（視為未認證）")
        return False


def codex_version() -> str:
    try:
        p = subprocess.run([CODEX_BIN, "--version"], env=child_env("codex"), capture_output=True,
                            timeout=15, stdin=subprocess.DEVNULL)
        return p.stdout.decode("utf-8", "replace").strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def build_argv_codex(outfile: str, cwd: str, prompt: str) -> list:
    """參照實作——其餘兩個轉接器都是照這支的形狀寫的。prompt 不進這個
    argv，走 stdin（見 run_task() 的 prompt_via 分派）。"""
    return [
        CODEX_BIN, "exec",
        "--skip-git-repo-check",
        "--ignore-user-config",     # 不載 config.toml → MCP / hooks 一併不載
        "--ignore-rules",           # 不載 execpolicy .rules
        "--ephemeral",              # 不往 session 目錄寫檔
        "-s", "read-only",          # 沙箱：模型跑的指令不能寫檔、不能連網（OS 層真沙箱）
        "-C", cwd,
        "-c", 'model_reasoning_effort="medium"',   # ⚠ 絕不用 ultra——實測同類任務卡 6 小時未完成
        "--color", "never",
        "-o", outfile,               # 最終訊息寫檔，不解析 stdout
        "-",                         # prompt 從 stdin 讀
    ]


def claude_auth_probe() -> bool:
    """健康探測：`claude auth status`（同 codex `login status` 同一種產品
    自帶的判定子命令，260811 現場核對 `claude auth --help` 確認存在）。
    exit 0 且能解析出 JSON 的 loggedIn:true 才算過；exit 0 但格式跑掉時
    保守判定成「沒過」而不是「反正 exit 0 就當成功」——這是「任何無法驗證
    的狀態一律當失敗」而不是相反,跟本檔案其餘失敗路徑同一個原則。"""
    try:
        p = subprocess.run(
            [CLAUDE_BIN, "auth", "status"], env=child_env("claude"), capture_output=True,
            timeout=30, stdin=subprocess.DEVNULL,
        )
        if p.returncode != 0:
            return False
        try:
            data = json.loads(p.stdout.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            log("claude auth status 輸出格式非預期（非 JSON），保守判定未通過")
            return False
        return bool(data.get("loggedIn"))
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"claude auth_probe() 本身失敗：{e!r}（視為未認證）")
        return False


def claude_version() -> str:
    try:
        p = subprocess.run([CLAUDE_BIN, "--version"], env=child_env("claude"), capture_output=True,
                            timeout=15, stdin=subprocess.DEVNULL)
        return p.stdout.decode("utf-8", "replace").strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def build_argv_claude(outfile: str, cwd: str, prompt: str) -> list:
    """⚠⚠ 讀這段之前先讀清楚：Claude Code 的非互動模式**沒有**對應 codex
    `-s read-only` 的 OS 層沙箱——這裡的限制完全建立在旗標紀律上，是明顯
    弱得多的保證。真要驗證這道限制頂不頂用，得靠真正的 prompt injection
    探針去試（T3.8 的工作，見任務書），不是讀這段註解就能確認。

    三層旗標防禦（並非互相獨立的三次機會，是刻意疊加）：
      ① --tools ""      —— `claude --help` 原文："Use "" to disable all
                            tools"，260811 現場核對過這個確切措辭，不是猜的。
                            停用「全部」內建工具，包含 Bash/Edit/Write/
                            WebFetch/WebSearch/子代理派工等,不是要手動列一份
                            會過期的黑名單。
      ② --strict-mcp-config —— 不搭配任何 --mcp-config 一起傳,等於「一個
                            MCP 伺服器都不掛」。
      ③ --permission-mode plan —— 多一道保險：就算①②有漏,plan 模式下也不
                            執行任何寫入/執行類動作。

    prompt 不進這個 argv，走 stdin——claude --help 原文對 -p/--print 的說明
    是「useful for pipes」，這是它自己文件裡寫的用法，不是本腳本的假設。
    260811 沒有在這裡實際發一次真呼叫去驗證（會真的燒一次額度），這是刻意
    的取捨：部署前建議操作者自己手動跑一次
    `printf 'hi' | claude -p --output-format text --tools "" --strict-mcp-config`
    確認行為符合預期，再把 'claude' 加進 KOSA_WORKER_TOOLS。"""
    return [
        CLAUDE_BIN, "-p", "--output-format", "text",
        "--tools", "",
        "--strict-mcp-config",
        "--permission-mode", "plan",
    ]


def agy_auth_probe() -> bool:
    """agy 沒有對應 codex `login status` / claude `auth status` 的輕量健康
    探測子命令——260811 現場核對 `agy --help`，可用子命令只有
    agent/agents/changelog/help/install/models/plugin/plugins/update，沒有
    一個是「檢查登入狀態且不觸發真呼叫」的。（`agy models` 這類子命令實測
    仍會啟動 language server、嘗試 bind 本機端口——這正是 CLAUDE.md 記載
    agy 永遠需要繞沙箱跑的原因，跟「能不能便宜地探測認證狀態」是兩回事。）

    退而求其次，只檢查認證目錄 ~/.gemini 是否存在且非空——這是一個明顯更弱
    的訊號（目錄存在不保證 token 沒過期），刻意在這裡記一筆而不是假裝它跟
    另外兩個探測一樣可靠。要真的驗證能不能用，只有跑一次真實呼叫，但那筆
    花費、加上 260805 帳號風險的既有結論（批量/高頻調用正是提高封號風險的
    模式），不該放進每 30 秒一次的心跳探測裡——見 README 的 agy 風險警告。"""
    gemini_dir = os.path.join(HOME, ".gemini")
    try:
        return os.path.isdir(gemini_dir) and bool(os.listdir(gemini_dir))
    except OSError:
        return False


def agy_version() -> str:
    """agy --help 列出的旗標裡沒有 --version（260811 現場核對過完整 Options
    清單，確實沒有），也沒有一個不觸發真實 Gemini 呼叫、不需要繞開語言伺服
    器啟動的子命令能便宜地回報版本字串。與其發明一個要嘛猜錯旗標名、要嘛
    真的燒一次額度才能拿到版本的呼叫，這裡老實回報 'unknown'——之後 agy
    若補上專門的版本旗標，再接上去。"""
    return "unknown"


def build_argv_agy(outfile: str, cwd: str, prompt: str) -> list:
    """⚠ 唯一一個 prompt 不走 stdin、直接進 argv 的轉接器——這是刻意的例外
    而不是疏漏：agy 的官方調用方式就是 `--model <id> --print "<prompt>"`
    （見 ~/Claude/scripts/run_agy_review.py、~/Claude/scripts/agy_rotate.sh
    兩份既有腳本的實測用法），agy 的 CLI 沒有暴露「從 stdin 讀 prompt」這個
    選項。這帶來 codex/claude 兩個轉接器不會遇到的兩個風險，都不在這支腳本
    的能力範圍內修：
      ① prompt 進 argv 在本機 `ps aux` 對同一台機器上的其他使用者可見
         （codex/claude 刻意避開的正是這一點）——這台 Mac 是單人使用，風險
         比伺服器場景低，但不是零。
      ② argv 長度受 macOS ARG_MAX 限制；bridge.db 的 agent_tasks.prompt 這
         一欄上限是 600,000 字元（見 app/bridge_db.py 的 CHECK 約束，圓桌
         長對話的最壞情況）。真的撞到這個上限時，傳給 agy 的單一 argv
         字串有機率超出系統限制而讓 spawn 失敗——這裡不做截斷或分段處理，
         寧可讓它乾脆失敗、回報 spawn_failed，也不要悄悄截斷 prompt 又假裝
         跑完整了。

    ⚠ AGY_MODEL 必須是 `agy models` 列出的**顯示名稱**（例如
    "Gemini 3.1 Pro (High)"），不是內部 model id——用 id 會被靜默降級成
    Flash 且不會報錯，見專案記憶 reference_agy_model_name_trap.md。

    stdin 顯式關閉（不是 stdin=PIPE 也不是繼承父行程的 stdin）：這是另一個
    獨立的既有 gotcha，跟 prompt 走 argv 無關——agy 背後起了一個互動語言
    伺服器，非互動/背景情境下若 stdin 不明確關掉，會卡在等一個永遠不會來
    的互動輸入上。run_task() 依 TOOL_ADAPTERS[tool]["prompt_via"]=="argv"
    這個旗標決定要不要對這個工具用 stdin=DEVNULL，不是每個工具各自判斷。

    `--sandbox` 是這裡唯一一處超出任務書給的字面範例
    （`agy --model <id> --print "<prompt>"`）的地方：`agy --help` 確實列著
    這個旗標（"Run in a sandbox with terminal restrictions enabled"），加
    上去用意跟 codex 的 `-s read-only` 一樣——三個轉接器裡除 codex 外，agy
    是唯一一個有官方旗標可以要求某種執行期限制的。這是刻意的加強，不是
    誤讀規格；如果之後發現這個旗標行為跟預期不符，拿掉它不影響其餘部分。"""
    return [
        AGY_BIN,
        "--sandbox",
        "--print-timeout", f"{EXEC_TIMEOUT}s",
        "--model", AGY_MODEL,
        "--print", prompt,
    ]


# ══════════════════════════ 轉接器登記表 ══════════════════════════
#
# 單一登記表，不是 poll/execute 主迴圈裡散落的 if tool == 'codex': ... elif
# ...——本專案有過教訓（:batch bug、flatten_for_codex→flatten_for_local 那次
# 整併），同一種形狀不要在這裡重犯。新增第四個工具只需要在這裡加一行。
TOOL_ADAPTERS = {
    "codex": {
        "build_argv": build_argv_codex,
        "auth_probe": codex_auth_probe,
        "version": codex_version,
        "enabled_by_default": True,
        "result_mode": "outfile",      # 讀 -o 指定的檔案，不解析 stdout
        "prompt_via": "stdin",
        "sandbox_mode": "read-only",   # OS 層真沙箱
    },
    "claude": {
        "build_argv": build_argv_claude,
        "auth_probe": claude_auth_probe,
        "version": claude_version,
        "enabled_by_default": False,   # 需要操作者自己在 KOSA_WORKER_TOOLS 明確列出
        "result_mode": "stdout",
        "prompt_via": "stdin",
        "sandbox_mode": "flag-only（沒有 OS 層沙箱，見 build_argv_claude 說明）",
    },
    "agy": {
        "build_argv": build_argv_agy,
        "auth_probe": agy_auth_probe,
        "version": agy_version,
        "enabled_by_default": False,   # 需要操作者自己在 KOSA_WORKER_TOOLS 明確列出，且讀過 README 的帳號風險警告
        "result_mode": "stdout",
        "prompt_via": "argv",          # ⚠ 例外——見 build_argv_agy() docstring
        "sandbox_mode": "agy --sandbox（agy 自帶旗標，未獨立驗證等同 codex 的 OS 層保證）",
    },
}

_env_tools = os.environ.get("KOSA_WORKER_TOOLS", "").strip()
if _env_tools:
    _requested = [t.strip() for t in _env_tools.split(",") if t.strip()]
    _unknown = [t for t in _requested if t not in TOOL_ADAPTERS]
    if _unknown:
        log(f"⚠ KOSA_WORKER_TOOLS 裡有這支腳本不認得的工具名 {_unknown!r}，已略過"
            f"（認得的工具：{sorted(TOOL_ADAPTERS)}）")
    ENABLED_TOOLS = [t for t in _requested if t in TOOL_ADAPTERS]
    if not ENABLED_TOOLS:
        log("⚠ KOSA_WORKER_TOOLS 設了但一個能用的工具都沒剩，退回預設（codex）")
        ENABLED_TOOLS = [name for name, spec in TOOL_ADAPTERS.items() if spec["enabled_by_default"]]
else:
    ENABLED_TOOLS = [name for name, spec in TOOL_ADAPTERS.items() if spec["enabled_by_default"]]


def ledger_count_today() -> int:
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        with open(LEDGER_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return 0
    return data.get(today, 0)


def ledger_bump() -> None:
    """領到任務就先記帳，不論跑不跑得完——保守側：寧可低估配額餘裕，也不要
    因為「後來才知道跑失敗了」而漏記一次已經實際發生的呼叫。跨工具共用同一
    本帳，不按工具分開算——今天只有一個每日總量上限，不是每個工具各自一個。"""
    today = datetime.now(timezone.utc).date().isoformat()
    data = {}
    try:
        with open(LEDGER_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    data[today] = data.get(today, 0) + 1
    data = {k: v for k, v in sorted(data.items())[-7:]}  # 只留最近 7 天
    with open(LEDGER_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f)


def _redact_prompt_for_hash(argv: list, prompt: str) -> list:
    """agy 的 prompt 直接進 argv（見 build_argv_agy），config_hash 要指紋的
    是「這次跑的配置/旗標」，不是「這次跑的內容」——不把 prompt 換成佔位符
    的話，同一組旗標每次因為 prompt 不同就會算出不同的 hash，讓 hash 失去
    「同配置可比對」這個原本的用途。codex/claude 的 prompt 本來就不在
    argv 裡，這個函式對它們是 no-op。"""
    return [("<PROMPT>" if a == prompt else a) for a in argv]


def _config_hash(argv_tail: list, env: dict) -> str:
    blob = json.dumps([argv_tail, sorted(env.items())], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _kill_process_group(proc: subprocess.Popen) -> None:
    """真正終止本機子進程，不是只改資料庫狀態——逾時後若不這麼做，子進程可能
    在背景繼續跑完、燒掉配額卻沒人知道結果去了哪裡。"""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except ProcessLookupError:
        pass  # 進程已經自己結束了，正常情況


def run_task(task: dict, tool_status: dict) -> dict:
    """`tool_status` 是這一輪 main() 已經探測過的 {tool: {"auth_ok":, "version":}}
    快取（同一輪不重複探測），除了失敗後的診斷性重探（見下方 codex_nonzero_exit
    分支同款邏輯，各工具版）之外都吃這份快取，不重探。"""
    tool = task.get("tool") or "codex"  # ⚠ 見模組頂部「已知的伺服端缺口」說明
    base = {"public_id": task["public_id"], "lease_token": task["lease_token"]}

    adapter = TOOL_ADAPTERS.get(tool)
    if adapter is None:
        return {**base, "outcome": "error_crash", "failure_kind": "unsupported_tool",
                "failure_detail": f"任務要求的 tool={tool!r}，不在這支腳本認得的轉接器清單裡"
                                   f"（認得：{sorted(TOOL_ADAPTERS)}）"}

    if tool not in ENABLED_TOOLS:
        return {**base, "outcome": "error_crash", "failure_kind": "tool_not_configured",
                "failure_detail": f"任務要求的 tool={tool!r} 有轉接器，但這台 worker 的 "
                                   f"KOSA_WORKER_TOOLS（{ENABLED_TOOLS}）沒有列它"}

    st = tool_status.get(tool)
    if st is None or not st.get("auth_ok"):
        return {**base, "outcome": "error_auth", "failure_kind": "auth_expired",
                "failure_detail": f"{tool} 這一輪的健康探測未通過（auth_ok=false）"}

    run_dir = f"{WORKDIR}/run/{task['public_id']}"
    os.makedirs(run_dir + "/tmp", exist_ok=True)
    outfile = run_dir + "/last_message.txt"
    prompt = task["prompt"]
    argv = adapter["build_argv"](outfile, run_dir, prompt)
    env = child_env(tool)
    cfg_hash = _config_hash(_redact_prompt_for_hash(argv, prompt)[1:], env)

    result_base = {
        **base, "engine": f"{tool}-cli", "engine_version": st.get("version") or "unknown",
        "model": (AGY_MODEL if tool == "agy" else None),
        "reasoning_effort": ("medium" if tool == "codex" else None),
        "sandbox_mode": adapter["sandbox_mode"], "config_hash": cfg_hash,
    }

    prompt_via_argv = adapter["prompt_via"] == "argv"
    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv,
            stdin=(subprocess.DEVNULL if prompt_via_argv else subprocess.PIPE),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, cwd=run_dir, start_new_session=True,   # 自成 process group，逾時能整組殺
        )
        try:
            communicate_input = None if prompt_via_argv else prompt.encode("utf-8")
            stdout, stderr = proc.communicate(input=communicate_input, timeout=EXEC_TIMEOUT)
            returncode = proc.returncode
        except subprocess.TimeoutExpired:
            _kill_process_group(proc)
            proc.communicate()  # 回收殭屍進程
            dur = int((time.monotonic() - t0) * 1000)
            return {**result_base, "outcome": "error_timeout", "failure_kind": "exec_timeout",
                    "failure_detail": f"{tool} 超過 {EXEC_TIMEOUT}s 未結束，已強制終止整個進程組",
                    "duration_ms": dur}
    except OSError as e:
        # 執行檔本身起不來（路徑錯、權限問題，或 agy 那條 argv 真的撞到 ARG_MAX）——
        # 這不是 CLI 工具自己的錯，是 worker 端的環境/輸入問題，但同樣不能編造內容
        # 回傳，一律誠實記成失敗。
        dur = int((time.monotonic() - t0) * 1000)
        return {**result_base, "outcome": "error_crash", "failure_kind": "spawn_failed",
                "failure_detail": repr(e)[:2000], "duration_ms": dur}

    dur = int((time.monotonic() - t0) * 1000)

    if returncode != 0:
        # 診斷性重探——跟這輪 poll 時用的快取分開一次，用意是分辨「這次非零退出
        # 是不是剛好在認證過期那一刻發生」，不是為了取代快取判斷。
        kind = "auth_expired" if not adapter["auth_probe"]() else f"{tool}_nonzero_exit"
        outcome = "error_auth" if kind == "auth_expired" else "error_crash"
        return {**result_base, "outcome": outcome, "failure_kind": kind, "exit_code": returncode,
                "duration_ms": dur, "failure_detail": stderr.decode("utf-8", "replace")[-2000:]}

    if adapter["result_mode"] == "outfile":
        try:
            with open(outfile, "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            return {**result_base, "outcome": "error_crash", "failure_kind": "no_output_file",
                    "failure_detail": f"{tool} 回報成功（exit 0）但未寫出結果檔，疑似偽成功",
                    "exit_code": 0, "duration_ms": dur}
    else:  # "stdout"
        raw = stdout
        if not raw.strip():
            return {**result_base, "outcome": "error_crash", "failure_kind": "no_output_file",
                    "failure_detail": f"{tool} 回報成功（exit 0）但 stdout 是空的，疑似偽成功",
                    "exit_code": 0, "duration_ms": dur}

    if len(raw) > MAX_RESULT:
        return {**result_base, "outcome": "error_oversize", "failure_kind": "result_too_large",
                "failure_detail": f"{len(raw)} bytes > 上限 {MAX_RESULT}",
                "exit_code": 0, "duration_ms": dur, "result_bytes": len(raw)}

    for pat in BLOCK_PATTERNS:
        if pat in raw:
            return {**result_base, "outcome": "error_blocked", "failure_kind": "sensitive_output",
                    "failure_detail": f"輸出命中敏感樣式 {pat.decode('utf-8','replace')!r}，"
                                       "未回傳（疑似間接 prompt injection 讀到本機檔案）",
                    "exit_code": 0, "duration_ms": dur, "result_bytes": len(raw)}

    return {**result_base, "outcome": "done", "result": raw.decode("utf-8", "replace"),
            "exit_code": 0, "duration_ms": dur, "result_bytes": len(raw)}


def main() -> int:
    os.makedirs(WORKDIR + "/run", exist_ok=True)
    os.makedirs(WORKDIR + "/tmp", exist_ok=True)

    # 單實例鎖：macOS 沒有 flock(1) 命令，但 Python 的 fcntl.flock 這個 syscall
    # 完全可用，且比 O_EXCL lockfile 更好——進程被 kill 時鎖由核心自動釋放，
    # 不會留下需要人工清理的孤兒鎖檔。
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    lockf = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # 上一輪還在跑，安靜退出（不是錯誤）

    tool_status = {}
    for name in ENABLED_TOOLS:
        adapter = TOOL_ADAPTERS[name]
        ok = adapter["auth_probe"]()
        ver = adapter["version"]()
        tool_status[name] = {"auth_ok": ok, "version": ver}
        log(f"tool={name} auth_ok={ok} version={ver}")

    # 舊版單一全域欄位（agent_worker_status.auth_ok / codex_version）語意上
    # 就是「codex 這個工具好不好」——這是 T3.4 之前就有的舊欄位，schema 沒有
    # 隨這次泛化改名。今天多數部署仍會啟用 codex，這裡忠實反映 codex 的探測
    # 結果；如果操作者這台 worker 完全沒設 codex（只跑 claude/agy），這個
    # 舊欄位會如實回報 False——這不是 bug，是舊欄位的語意本來就是「codex
    # 好不好」，不該為了看起來安好而回報一個跟事實不符的 True。新的
    # `tools` 能力清單（下方）才是多工具狀態的準確來源。
    codex_status = tool_status.get("codex", {})
    codex_ok = bool(codex_status.get("auth_ok"))
    codex_ver = codex_status.get("version") or ""
    used_today = ledger_count_today()
    capacity = codex_ok and used_today < DAILY_CAP
    log(f"codex_auth_ok={codex_ok} used_today={used_today} capacity={capacity} "
        f"enabled_tools={ENABLED_TOOLS}"
        "（launchd+OAuth 前提的可見性探針，部署前用來確認在無人值守環境下真的認證得過）")

    tools_payload = [
        {"tool": name, "version": st["version"], "auth_ok": st["auth_ok"]}
        for name, st in tool_status.items()
    ]

    try:
        status, body = api("/api/agent-bridge/poll", {
            "worker_host": socket.gethostname(), "worker_version": VERSION,
            "codex_version": codex_ver, "auth_ok": codex_ok,
            "quota_used_today": used_today, "capacity": capacity,
            "protocol_version": PROTOCOL_VERSION, "tools": tools_payload,
        })
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        # VPS 暫時連不上不是錯誤，不是要重試風暴的理由——下一輪 30 秒後自然
        # 再試一次。這裡只記一行，不拋出、不重試。
        log(f"poll 失敗（網路問題，下一輪再試）：{e!r}")
        return 0

    if status != 200:
        log(f"poll 回應非 200：{status} {body}")
        return 0

    task = body.get("task")
    if not task:
        return 0  # 心跳已發，這輪結束（無論是沒有 pending 任務、還是 capacity=False）

    log(f"領到任務 {task['public_id']}（第 {task['attempt']} 次嘗試，"
        f"tool={task.get('tool') or '(伺服端未回報，見模組頂部已知缺口，視為 codex)'}）")
    ledger_bump()

    try:
        payload = run_task(task, tool_status)
    except Exception as e:  # noqa: BLE001 — 刻意 catch-all：未預期例外一律變成失敗，不是內容
        log(f"run_task 拋出未預期例外：{e!r}")
        payload = {
            "public_id": task["public_id"], "lease_token": task["lease_token"],
            "outcome": "error_crash", "failure_kind": "worker_exception",
            "failure_detail": repr(e)[:2000],
        }

    try:
        status, resp = api("/api/agent-bridge/result", payload)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        # 結果送不出去是目前設計的已知缺口（見 RUNBOOK）：worker 這輪的產出會
        # 遺失，下次 poll 時伺服端的 lease 過期回收會把這筆任務標成 error_timeout。
        # 不在這裡重試，避免跟正常的 poll 週期產生疊加的不確定行為。
        log(f"回報結果失敗（網路問題，任務將由伺服端 lease 過期機制回收）：{e!r}")
        return 1

    if status == 409:
        log(f"結果被拒收（lease 已過期，正常行為，不重試）：{task['public_id']}")
    elif status != 200:
        log(f"回報結果收到非預期狀態碼 {status}：{resp}")
    else:
        log(f"任務 {task['public_id']} 完成：{payload['outcome']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
