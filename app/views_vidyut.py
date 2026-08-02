"""Vidyut 梵語工具展示欄目 — 260802 引入，跟 Heritage.py（app/sanskrit.py）並存，不是替代。

**這是展示頁，不是深度整合**：目的是讓審閱者一頁看到 vidyut 六個模塊的基本能力
（lipi 轉寫／cheda 斷詞／chandas 格律／sandhi 連音／prakriya 詞形生成／kosha 詞典查詢），
每個模塊只做最簡單可用的示範，不追求跟站上其他功能（Reader、drill）打通——那是下一步。

跟 Reader 的 sanskrit.py 分工不同：sanskrit.py 只查「單個已知屈折形→詞幹」（不做連寫拆分）；
cheda 走整句斷詞（sandhi vichcheda + 詞法標註），是站上第一個能處理連寫句子的工具。
官方文件明講 cheda/chandas/sandhi 是 experimental、非 state-of-the-art，
頁面上要照實告知用戶，不要包裝成比 Heritage 更準。

模型/資料首次載入較慢（讀 msgpack/fst/csv），故模塊級單例緩存，登入用戶共用同一份，
不逐請求重載；dhatu 索引（clean_text→Dhatu，供 prakriya 用簡單詞根名查）同理懶建一次。
"""
import threading

from flask import Blueprint, render_template, request, jsonify
from .auth import login_required
from . import config

bp = Blueprint("vidyut", __name__)

_lock = threading.Lock()
_chedaka = None
_chandas = None
_splitter = None
_kosha = None
_vyakarana = None
_dhatu_index = None   # clean_text(SLP1) -> 第一個匹配的 prakriya.Dhatu（歧義詞根只取一個，展示用）
_load_error = None


def _ensure_loaded():
    """懶加載 + 單例緩存。失敗只記一次錯誤，不每次請求都重試重的 IO。"""
    global _chedaka, _chandas, _splitter, _kosha, _vyakarana, _dhatu_index, _load_error
    if _load_error is not None or _chedaka is not None:
        return
    with _lock:
        if _load_error is not None or _chedaka is not None:
            return
        try:
            from vidyut.cheda import Chedaka
            from vidyut.chandas import Chandas
            from vidyut.sandhi import Splitter
            from vidyut.kosha import Kosha
            from vidyut.prakriya import Vyakarana

            data = config.VIDYUT_DATA_DIR
            _chedaka = Chedaka(str(data))
            _chandas = Chandas(str(data / "chandas" / "meters.tsv"))
            _splitter = Splitter.from_csv(str(data / "sandhi" / "rules.csv"))
            _kosha = Kosha(str(data / "kosha"))
            _vyakarana = Vyakarana(log_steps=False)

            # dhatus() 官方文件警告「效率不高」，但只在進程首次用到 prakriya 時建一次索引，
            # 之後请求直接查字典——不要逐請求呼叫 dhatus()。
            idx = {}
            for entry in _kosha.dhatus():
                idx.setdefault(entry.clean_text, entry.dhatu)
            _dhatu_index = idx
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


def _pada_entry_to_dict(data):
    """把 PadaEntry 聯合類型（Subanta/Tinanta/...）攤平成前端好用的 JSON。
    cheda 的 Token.data 跟 kosha.get() 的回傳都是這個類型，共用同一個格式化函數。"""
    if data is None:
        return None
    # 實測回傳的類名是 'PyPadaEntry_Subanta' / 'PyPadaEntry_Tinanta' 這種前綴形式，
    # 不是文件暗示的 'Subanta'/'Tinanta'——剝掉前綴才是人看得懂的詞類標籤。
    type_name = type(data).__name__.replace("PyPadaEntry_", "")
    out = {"pos": type_name, "grammar": {}}
    for field in ("linga", "vibhakti", "vacana", "lakara", "purusha", "prayoga"):
        val = getattr(data, field, None)
        if val is not None:
            out["grammar"][field] = _label_to_iast(str(val))
    return out


def _token_to_dict(tok):
    out = {"text_slp1": tok.text, "text_iast": _to_iast(tok.text), "lemma": None}
    if tok.lemma:
        out["lemma"] = _to_iast(tok.lemma)
    entry = _pada_entry_to_dict(tok.data)
    out["pos"] = entry["pos"] if entry else None
    out["grammar"] = entry["grammar"] if entry else {}
    return out


def _err(msg, code=400):
    return jsonify({"error": msg}), code


@bp.route("/vidyut")
@login_required
def page():
    return render_template("vidyut.html")


# ── 1. cheda：整句斷詞 ────────────────────────────────────────────────────
@bp.route("/api/vidyut/segment")
@login_required
def api_segment():
    text = (request.args.get("text") or "").strip()
    if not text or len(text) > 2000:
        return _err("text required, max 2000 chars")
    _ensure_loaded()
    if _load_error:
        return _err(f"vidyut data not available: {_load_error}", 503)
    try:
        slp1 = _to_slp1(text)
        tokens = _chedaka.run(slp1)
        return jsonify({"input_iast": text, "input_slp1": slp1,
                         "tokens": [_token_to_dict(t) for t in tokens]})
    except Exception as e:
        return _err(f"{e.__class__.__name__}: {e}", 500)


# ── 2. chandas：格律辨識 ──────────────────────────────────────────────────
@bp.route("/api/vidyut/meter")
@login_required
def api_meter():
    text = (request.args.get("text") or "").strip()
    if not text or len(text) > 2000:
        return _err("text required, max 2000 chars")
    _ensure_loaded()
    if _load_error:
        return _err(f"vidyut data not available: {_load_error}", 503)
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
        return jsonify({"input_iast": text, "input_slp1": slp1,
                         "meter_name": meter_name, "aksharas": aksharas})
    except Exception as e:
        return _err(f"{e.__class__.__name__}: {e}", 500)


# ── 3. lipi：轉寫（不需要語言資料，隨時可用） ──────────────────────────────
_LIPI_SCHEMES = {
    "iast": "Iast", "devanagari": "Devanagari", "slp1": "Slp1",
    "hk": "HarvardKyoto", "itrans": "Itrans", "velthuis": "Velthuis",
    "telugu": "Telugu", "kannada": "Kannada", "tamil": "Tamil",
    "bengali": "Bengali", "gujarati": "Gujarati",
}


@bp.route("/api/vidyut/transliterate")
@login_required
def api_transliterate():
    text = (request.args.get("text") or "").strip()
    src = (request.args.get("from") or "iast").lower()
    dst = (request.args.get("to") or "devanagari").lower()
    if not text or len(text) > 2000:
        return _err("text required, max 2000 chars")
    if src not in _LIPI_SCHEMES or dst not in _LIPI_SCHEMES:
        return _err(f"unsupported scheme; choices: {sorted(_LIPI_SCHEMES)}")
    try:
        from vidyut.lipi import transliterate, Scheme
        out = transliterate(text, getattr(Scheme, _LIPI_SCHEMES[src]), getattr(Scheme, _LIPI_SCHEMES[dst]))
        return jsonify({"input": text, "from": src, "to": dst, "output": out})
    except Exception as e:
        return _err(f"{e.__class__.__name__}: {e}", 500)


# ── 4. sandhi：連音拆分（列出所有位置可能的合法拆法，示範用） ────────────────
@bp.route("/api/vidyut/sandhi")
@login_required
def api_sandhi():
    text = (request.args.get("text") or "").strip()
    if not text or len(text) > 200:
        return _err("text required, max 200 chars (this is a per-word demo, not a sentence splitter)")
    _ensure_loaded()
    if _load_error:
        return _err(f"vidyut data not available: {_load_error}", 503)
    try:
        slp1 = _to_slp1(text)
        splits = []
        for i in range(1, len(slp1)):
            for sp in _splitter.split_at(slp1, i):
                if sp.is_valid:
                    splits.append({"at": i, "first": _to_iast(sp.first), "second": _to_iast(sp.second)})
        return jsonify({"input_iast": text, "input_slp1": slp1, "splits": splits})
    except Exception as e:
        return _err(f"{e.__class__.__name__}: {e}", 500)


# ── 5. kosha：詞典查詢（給一個已變位/變格的表面形，查回詞幹＋語法） ──────────
@bp.route("/api/vidyut/lookup")
@login_required
def api_lookup():
    word = (request.args.get("word") or "").strip()
    if not word or len(word) > 100:
        return _err("word required, max 100 chars")
    _ensure_loaded()
    if _load_error:
        return _err(f"vidyut data not available: {_load_error}", 503)
    try:
        slp1 = _to_slp1(word)
        entries = _kosha.get(slp1)
        return jsonify({
            "input_iast": word, "input_slp1": slp1,
            "found": bool(entries),
            "entries": [_pada_entry_to_dict(e) for e in entries],
        })
    except Exception as e:
        return _err(f"{e.__class__.__name__}: {e}", 500)


# ── 6. prakriya：詞形生成（給詞根 clean 形 + 想要的動詞形態，衍生出表面形） ───
_LAKARA_CHOICES = ["Lat", "Lit", "Lut", "Lrt", "Let", "Lot", "Lan", "VidhiLin",
                    "AshirLin", "Lun", "Lrn"]
_PURUSHA_CHOICES = ["Prathama", "Madhyama", "Uttama"]
_VACANA_CHOICES = ["Eka", "Dvi", "Bahu"]
_PRAYOGA_CHOICES = ["Kartari", "Karmani"]


@bp.route("/api/vidyut/generate")
@login_required
def api_generate():
    root = (request.args.get("root") or "").strip()
    lakara = request.args.get("lakara", "Lat")
    purusha = request.args.get("purusha", "Prathama")
    vacana = request.args.get("vacana", "Eka")
    prayoga = request.args.get("prayoga", "Kartari")
    if not root:
        return _err("root required (e.g. gam, bhU, kf — plain/clean spelling, not dhātupāṭha notation)")
    _ensure_loaded()
    if _load_error:
        return _err(f"vidyut data not available: {_load_error}", 503)
    try:
        from vidyut.prakriya import Pada, Lakara as LakaraE, Purusha as PurushaE, Vacana as VacanaE, Prayoga as PrayogaE
        root_slp1 = _to_slp1(root)
        dhatu = _dhatu_index.get(root_slp1)
        if dhatu is None:
            return jsonify({
                "error": f"root '{root}' (slp1: {root_slp1}) not found in kosha dhatu index "
                         f"— try the exact dhātupāṭha clean-text spelling (e.g. 'gam', 'BU', 'kf')",
            }), 404
        pada = Pada.Tinanta(
            dhatu, getattr(PrayogaE, prayoga), getattr(LakaraE, lakara),
            getattr(PurushaE, purusha), getattr(VacanaE, vacana),
        )
        prakriyas = _vyakarana.derive(pada)
        forms = sorted({_to_iast(p.text) for p in prakriyas})
        return jsonify({
            "root": root, "root_slp1": root_slp1,
            "lakara": lakara, "purusha": purusha, "vacana": vacana, "prayoga": prayoga,
            "forms": forms,
        })
    except AttributeError as e:
        return _err(f"invalid lakara/purusha/vacana/prayoga value: {e}")
    except Exception as e:
        return _err(f"{e.__class__.__name__}: {e}", 500)
