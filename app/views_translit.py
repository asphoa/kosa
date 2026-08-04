"""本機轉寫服務：IAST → 藏文/緬甸文/高棉文等「延伸」文字系統。

260803 之前這批文字系統(Preferences 頁「Extended (online)」那組)是瀏覽器直接呼叫
第三方 aksharamukha.appspot.com，一來慢(每次都是公網來回)，二來一次塞太多句子
編碼進 URL 查詢字串會超過對方伺服器的請求長度上限、整批失敗。

Aksharamukha 本身是開源 Python 套件(pip install aksharamukha)，裝在自己伺服器上
直接呼叫函式庫，不必動網路，單句轉寫約 0.01-0.03 秒——跟印度語系那組本機 JS
(Sanscript.js)幾乎一樣快。改用 POST 一次把整段文本送進來，不再受 URL 長度所限，
也就不需要原本那套分批＋逐批重繪的複雜邏輯了。

⚠ 已知相容性坑：aksharamukha 2.3(PyPI 最新版)在 Python 3.12+ 會直接匯入失敗——
PreProcess.py 開頭有一行死掉的 `from ast import Str`，ast.Str 在 3.12 已被移除。
這個 import 全檔案沒有任何地方真的用到，是廢棄殘留，直接刪掉那一行即可(見
deploy/patch_aksharamukha.py)。這個套件本身不會再更新去修，每次在新環境
`pip install aksharamukha` 之後都要重新補這個 patch，否則整個服務起不來。
"""
from flask import Blueprint, request, jsonify

bp = Blueprint("translit", __name__)

# 跟 static/reader/read.html 的 AKSHA_MAP 保持同一份允許清單，避免任意字串被拿去
# 呼叫底層函式庫(雖然函式庫本身遇到不認得的目標會直接報錯，這裡當一層明確白名單)。
ALLOWED_TARGETS = {
    "Tibetan", "Burmese", "Khmer", "Balinese", "Javanese",
    "Grantha", "Sharada", "Siddham", "Brahmi", "Mongolian",
}


@bp.route("/api/aksha-transliterate", methods=["POST"])
def transliterate_batch():
    from aksharamukha import transliterate as aksha  # 延遲載入：套件初始化有一點開銷，不必每個 worker 啓動就付

    data = request.get_json(silent=True) or {}
    target = data.get("target")
    texts = data.get("texts")
    if target not in ALLOWED_TARGETS:
        return jsonify({"error": "unsupported target script"}), 400
    if not isinstance(texts, list) or not texts or len(texts) > 5000:
        return jsonify({"error": "texts must be a non-empty list (max 5000)"}), 400
    texts = [str(t)[:2000] for t in texts]

    try:
        out = [aksha.process("IAST", target, t) if t else "" for t in texts]
    except Exception as e:
        return jsonify({"error": f"transliteration failed: {e.__class__.__name__}"}), 500
    return jsonify({"results": out})
