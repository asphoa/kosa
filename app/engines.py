# -*- coding: utf-8 -*-
"""引擎規格（engine_spec）白名單──全站唯一正本。

260811 Phase 2 T2.3 從 app/views_roundtable.py._engine_spec_ok 抽出：
app/views_modules.py（通用「模組」端點）需要對席位/參與者的 engine_spec 做
一模一樣的核驗，不能各自維護一份、日後改一邊漏一邊（跟 260810 model_picker.js
收斂 resolvePrefix 重複定義同一個教訓）。判斷邏輯本身逐字節不變，只是換了個
兩個 blueprint 都能 import 的位置；views_roundtable.py 保留同名的
`_engine_spec_ok(spec)` 薄殼，呼叫端零改動。

260811 Phase 3 T3.4：`local:codex` 這個字面值判斷改成 `local:<tool>` 的一般化
模式（見 engine_spec_ok() docstring）──地基是給 T3.6（多工具 worker 上線）
與 T3.8（逐工具 rollout flag）用，讓它們不用再回頭改一次這個判斷式；這一輪
本身**不**開放存取範圍，見下方權限說明。"""
import re

from . import config, roles

# `local:<tool>` 的 <tool> 部分──小寫字母/數字/底線/連字號，至少一個字元。
# 白名單式驗證(只允許已知安全的字元集,不是黑名單擋危險字元),擋住形如
# `local:; rm -rf`(分號、空白)、`local:`(空 tool 名)這類不像合法工具代號的
# 輸入──這一步只管「這串字看起來像不像一個工具代號」,不代表這個工具真的
# 存在或有 worker 支援它(那是 T3.6 worker 端能力廣播要解的事,見
# app/agent_tasks.py update_worker_capabilities())。
_LOCAL_TOOL_RE = re.compile(r"^local:([a-z0-9_-]+)$")


def engine_spec_ok(spec: str, user) -> bool:
    """spec 是一個席位/參與者的 engine_spec：
    - 'or:<model-id>'──OpenRouter BYOK，任何登入用戶都能用。
    - 'local:<tool>'──本機 CLI 工具橋接（今天實際存在、有 worker 支援的只有
      'local:codex'；'local:claude'／'local:agy' 等只是**字面上**通過這個
      白名單，見下方）。存取門檻是 `roles.agent_allowed(user)`（燒的是站長
      個人的訂閱額度/本機算力，不是 is_admin() 任何一種 admin 都能動用的
      東西）。⚠ 前端藏起選單按鈕不算權限控制，閘門必須在這裡。

      260811 T3.8：這裡原本直接寫死 `roles.is_creator(user)`——改成
      `roles.agent_allowed(user)` 是**純粹的機制開放**，不是這一輪的存取
      範圍變動：`KOSA_AGENT_ACCESS` 未設時 `agent_allowed()` 對任何 user
      的回傳值都逐字節等於原本這裡的 `is_creator(user)`（見該函式
      docstring 與 `tests/test_agent_access_rollout.py` 的驗證）。之所以
      現在就把這裡換成可配置的版本，是讓未來「要不要開放給更多使用者」
      這個獨立的產品決策，只需要改一個環境變量就能生效，不必再回頭改這
      一行程式碼——這一輪不代表這個決策已經做了。

    ⚠ 260811 T3.4：這裡的判斷只回答「這個 engine_spec 語法上／權限上站不站得
    住腳」──站得住腳不代表這個工具真的能跑：目前全站只有 local:codex 有
    對應的 worker 邏輯（views_roundtable.py 的 api_call_local 仍然硬編碼
    只認 'local:codex' 這一個字面值,任何其他 local:<tool> 會在那一步被拒，
    回 400「此席位不是本機 codex 引擎」）。這是刻意的分工:「哪些 engine_spec
    語法合法、誰能建這種席位」跟「這個席位真的能不能被派工執行」是兩層
    不同的判斷，後者是 T3.6（多工具 worker 上線）的範圍，這裡不提前實作。

    user 是 g.get('user')（dict 或 sqlite3.Row），供 roles.is_creator() 判斷
    身份；呼叫端在匿名場景下傳 None 也安全（is_creator(None) 恆為 False）。

    260810：'site:gemini'／'own:gemini' 不在白名單內──站方 Gemini 金鑰已吊銷，
    整條路徑退役（見 app/retired.py）；新席位只能是 local:<tool> 或 or:*。既有
    圓桌裡存量的 site:gemini/own:gemini 席位不受這道白名單影響（它們是舊資料，
    不會被這個函式重新核驗），但點名它們的端點本身已經整條 410。"""
    if _LOCAL_TOOL_RE.match(spec):
        return bool(config.AGENT_ENABLED and roles.agent_allowed(user))
    return spec.startswith("or:")
