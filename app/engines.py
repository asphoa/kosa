# -*- coding: utf-8 -*-
"""引擎規格（engine_spec）白名單──全站唯一正本。

260811 Phase 2 T2.3 從 app/views_roundtable.py._engine_spec_ok 抽出：
app/views_modules.py（通用「模組」端點）需要對席位/參與者的 engine_spec 做
一模一樣的核驗，不能各自維護一份、日後改一邊漏一邊（跟 260810 model_picker.js
收斂 resolvePrefix 重複定義同一個教訓）。判斷邏輯本身逐字節不變，只是換了個
兩個 blueprint 都能 import 的位置；views_roundtable.py 保留同名的
`_engine_spec_ok(spec)` 薄殼，呼叫端零改動。"""
from . import config, roles


def engine_spec_ok(spec: str, user) -> bool:
    """spec 是一個席位/參與者的 engine_spec：
    - 'or:<model-id>'──OpenRouter BYOK，任何登入用戶都能用。
    - 'local:codex'──本機 codex CLI 橋接，**只有 creator 能用**（燒的是站長
      個人的 ChatGPT Plus 訂閱額度，不是 is_admin() 任何一種 admin 都能動用
      的東西）。⚠ 前端藏起選單按鈕不算權限控制，閘門必須在這裡。

    user 是 g.get('user')（dict 或 sqlite3.Row），供 roles.is_creator() 判斷
    身份；呼叫端在匿名場景下傳 None 也安全（is_creator(None) 恆為 False）。

    260810：'site:gemini'／'own:gemini' 不在白名單內──站方 Gemini 金鑰已吊銷，
    整條路徑退役（見 app/retired.py）；新席位只能是 local:codex 或 or:*。既有
    圓桌裡存量的 site:gemini/own:gemini 席位不受這道白名單影響（它們是舊資料，
    不會被這個函式重新核驗），但點名它們的端點本身已經整條 410。"""
    if spec == "local:codex":
        return bool(config.AGENT_ENABLED and roles.is_creator(user))
    return spec.startswith("or:")
