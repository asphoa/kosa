"""詞形操練 API（MVP）。

沿用 views_srs 的 401-JSON 鑒權：未登錄返 401 JSON（不走 login_required 的 302 重定向，
否則靜態前端 fetch 會跟去登錄頁）。操練進度由前端搭現有 /api/srs blob 存，不另建表。

端點：
  GET  /api/drill/paradigm?stem=&gender=   整套變格表（reader「操練這個範式」+ 反饋深鏈）
  POST /api/drill/grade                    校驗作答（mode=production 產出 / recognition 識別）
"""
import json
from flask import Blueprint, g, jsonify, request
from . import db, sanskrit

bp = Blueprint("drill", __name__)


def _need_login():
    return g.get("user") is None


@bp.route("/api/drill/paradigm")
def paradigm():
    if _need_login():
        return jsonify({"auth": False}), 401
    raw = (request.args.get("stem") or "").strip()
    gender = (request.args.get("gender") or "Mas").strip()
    if not raw:
        return jsonify({"ok": False, "error": "missing stem"}), 400
    stem_vh = sanskrit.iast_to_vh(raw)          # 接受 IAST 或 VH，統一成 VH 鍵
    cells = sanskrit.noun_paradigm(stem_vh, gender)
    if not cells:
        return jsonify({"ok": False, "error": "no paradigm",
                        "stem": stem_vh, "gender": gender}), 404
    return jsonify({
        "ok": True, "stem": stem_vh, "lemma": sanskrit.vh_to_iast(stem_vh),
        "gender": gender, "cells": cells,
        "paradigm_query": f"q={stem_vh};g={gender};font=roma",
    })


@bp.route("/api/drill/grade", methods=["POST"])
def grade():
    if _need_login():
        return jsonify({"auth": False}), 401
    p = request.get_json(silent=True) or {}
    mode = p.get("mode")

    # ── 產出題：給詞幹 + 目標格位，學生打出形 ──────────────────────────────
    if mode == "production":
        stem_vh = sanskrit.iast_to_vh(p.get("stem") or "")
        gender = p.get("gender") or "Mas"
        case_, number = p.get("case"), p.get("number")
        if not (stem_vh and case_ and number):
            return jsonify({"ok": False, "error": "missing fields"}), 400
        correct = sanskrit.inflect_noun(stem_vh, gender, case_, number)
        if correct is None:
            return jsonify({"ok": False, "error": "no such cell"}), 404
        verdict = sanskrit.match_production(p.get("answer") or "", correct)
        return jsonify({
            "ok": True, "mode": "production",
            "verdict": verdict, "correct": verdict != "wrong",
            "diacritic_only": verdict == "diacritic",
            "correct_form": correct,
            "paradigm_query": f"q={stem_vh};g={gender};font=roma",
        })

    # ── 識別題：給表面形，學生選格/數/性（接受所有合法解析以應對同形）─────────
    if mode == "recognition":
        form = sanskrit.normalize(p.get("form") or "")
        sel = p.get("selected") or {}
        if not form:
            return jsonify({"ok": False, "error": "missing form"}), 400
        hg = sanskrit._ro(sanskrit.config.HERITAGE_GRAMMAR_DB)
        try:
            analyses = sanskrit._decl_analyses(form, hg) + sanskrit._conj_analyses(form, hg)
        finally:
            hg.close()

        def hit(a):
            if not sel:
                return False
            for k, v in sel.items():
                if v in (None, ""):
                    continue
                if str(a.get(k)) != str(v):
                    return False
            return True

        ok = any(hit(a) for a in analyses)
        wrong_dims = []
        if not ok and analyses:                 # 特徵級反饋：與首選解析不符的維度
            best = analyses[0]
            wrong_dims = [k for k, v in sel.items()
                          if v not in (None, "") and str(best.get(k)) != str(v)]
        return jsonify({
            "ok": True, "mode": "recognition",
            "correct": ok, "analyses": analyses, "wrong_dims": wrong_dims,
        })

    return jsonify({"ok": False, "error": "bad mode"}), 400


# ── 進度同步：獨立的 drill_data 表（與生詞本 /api/srs blob 隔離，互不覆蓋）──────
@bp.route("/api/drill/progress", methods=["GET"])
def progress_get():
    if _need_login():
        return jsonify({"auth": False}), 401
    conn = db.get_db()
    row = conn.execute("SELECT data, updated FROM drill_data WHERE user_id=?",
                       (g.user["id"],)).fetchone()
    conn.close()
    if not row:
        return jsonify({"auth": True, "data": None, "updated": 0})
    return jsonify({"auth": True, "data": json.loads(row["data"]), "updated": row["updated"]})


@bp.route("/api/drill/progress", methods=["POST"])
def progress_post():
    if _need_login():
        return jsonify({"auth": False}), 401
    payload = request.get_json(silent=True) or {}
    data = payload.get("data")
    if not isinstance(data, dict):
        return jsonify({"ok": False}), 400
    blob = json.dumps(data, ensure_ascii=False)
    if len(blob) > 900_000:          # 上限 ~900KB（守在 app MAX_CONTENT_LENGTH 1MB 以內）
        return jsonify({"ok": False, "error": "too large"}), 413
    conn = db.get_db()
    with conn:
        conn.execute(
            """INSERT INTO drill_data (user_id, data, updated) VALUES (?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, updated=excluded.updated""",
            (g.user["id"], blob, int(payload.get("updated") or 0)))
    conn.close()
    return jsonify({"ok": True})
