"""Vidyut 梵語斷詞/格律欄目 — 260802 引入，跟 Heritage.py（app/sanskrit.py）並存，不是替代。

跟 Reader 的 sanskrit.py 分工不同：sanskrit.py 只查「單個已知屈折形→詞幹」（不做連寫拆分）；
這裡走 vidyut.cheda 做整句斷詞（sandhi vichcheda + 詞法標註），是站上第一個能處理連寫句子的工具。
官方文件明講 cheda/chandas 是 experimental、非 state-of-the-art（見 [[reference_vidyut_vs_heritage]]），
頁面上要照實告知用戶，不要包裝成比 Heritage 更準。

模型/資料首次載入較慢（讀 msgpack/fst），故模塊級單例緩存，登入用戶共用同一份，不逐請求重載。
"""
import threading

from flask import Blueprint, render_template, request, jsonify
from .auth import login_required
from . import config

bp = Blueprint("vidyut", __name__)

_lock = threading.Lock()
_chedaka = None
_chandas = None
_load_error = None


def _ensure_loaded():
    """懶加載 + 單例緩存。失敗只記一次錯誤，不每次請求都重試重的 IO。"""
    global _chedaka, _chandas, _load_error
    if _chedaka is not None or _load_error is not None:
        return
    with _lock:
        if _chedaka is not None or _load_error is not None:
            return
        try:
            from vidyut.cheda import Chedaka
            from vidyut.chandas import Chandas
            data = config.VIDYUT_DATA_DIR
            _chedaka = Chedaka(str(data))
            _chandas = Chandas(str(data / "chandas" / "meters.tsv"))
        except Exception as e:
            _load_error = f"{e.__class__.__name__}: {e}"


def _to_slp1(iast_text: str) -> str:
    from vidyut.lipi import transliterate, Scheme
    return transliterate(iast_text, Scheme.Iast, Scheme.Slp1)


def _to_iast(slp1_text: str) -> str:
    from vidyut.lipi import transliterate, Scheme
    return transliterate(slp1_text, Scheme.Slp1, Scheme.Iast)


def _label_to_iast(slp1_label: str) -> str:
    """語法標籤值（linga/vibhakti/...的 str()）是 SLP1，但夾雜非標準的 '~' 記號
    （如 lakāra 名 'la~N'）——先去掉再轉寫，否則會被誤讀成鼻化符號。"""
    return _to_iast(slp1_label.replace("~", ""))


def _token_to_dict(tok):
    """把 vidyut Token（含 PadaEntry.Subanta/Tinanta 等聯合類型）攤平成前端好用的 JSON。"""
    out = {"text_slp1": tok.text, "text_iast": _to_iast(tok.text), "lemma": None, "pos": None, "grammar": {}}
    if tok.lemma:
        out["lemma"] = _to_iast(tok.lemma)
    data = tok.data
    if data is None:
        return out
    # 實測回傳的類名是 'PyPadaEntry_Subanta' / 'PyPadaEntry_Tinanta' 這種前綴形式，
    # 不是文件暗示的 'Subanta'/'Tinanta'——剝掉前綴才是人看得懂的詞類標籤。
    type_name = type(data).__name__.replace("PyPadaEntry_", "")
    out["pos"] = type_name
    g = {}
    for field in ("linga", "vibhakti", "vacana", "lakara", "purusha", "prayoga"):
        val = getattr(data, field, None)
        if val is not None:
            g[field] = _label_to_iast(str(val))
    out["grammar"] = g
    return out


@bp.route("/vidyut")
@login_required
def page():
    return render_template("vidyut.html")


@bp.route("/api/vidyut/segment")
@login_required
def api_segment():
    text = (request.args.get("text") or "").strip()
    if not text or len(text) > 2000:
        return jsonify({"error": "text required, max 2000 chars"}), 400
    _ensure_loaded()
    if _load_error:
        return jsonify({"error": f"vidyut data not available: {_load_error}"}), 503
    try:
        slp1 = _to_slp1(text)
        tokens = _chedaka.run(slp1)
        return jsonify({
            "input_iast": text,
            "input_slp1": slp1,
            "tokens": [_token_to_dict(t) for t in tokens],
        })
    except Exception as e:
        return jsonify({"error": f"{e.__class__.__name__}: {e}"}), 500


@bp.route("/api/vidyut/meter")
@login_required
def api_meter():
    text = (request.args.get("text") or "").strip()
    if not text or len(text) > 2000:
        return jsonify({"error": "text required, max 2000 chars"}), 400
    _ensure_loaded()
    if _load_error:
        return jsonify({"error": f"vidyut data not available: {_load_error}"}), 503
    try:
        slp1 = _to_slp1(text)
        result = _chandas.classify(slp1)
        # ⚠ result.__repr__ 印出來長得像有 .name 屬性，實測 vidyut 0.4.0 這個對象根本
        # 沒有 .name（AttributeError）——只有 padya（命中的格律，未命中為 None）跟
        # aksharas（逐音節輕重 L/G 拆解，未命中時仍有值，拿來當退而求其次的參考）。
        padya = getattr(result, "padya", None)
        meter_name = str(padya) if padya is not None else None
        aksharas = [[{"text": _to_iast(a.text), "weight": a.weight} for a in pada]
                    for pada in (result.aksharas or [])]
        return jsonify({
            "input_iast": text,
            "input_slp1": slp1,
            "meter_name": meter_name,
            "aksharas": aksharas,
        })
    except Exception as e:
        return jsonify({"error": f"{e.__class__.__name__}: {e}"}), 500
