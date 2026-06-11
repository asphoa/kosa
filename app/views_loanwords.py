"""泰-梵借詞表：瀏覽（可搜索）+ 人工校對工作頁（標正確/改 IAST，存 SQLite）。"""
import csv
import io
from flask import (Blueprint, render_template, request, jsonify, g, Response, abort)
from . import content, db
from .auth import login_required, admin_required

bp = Blueprint("loanwords", __name__)

_PAGE = 60


@bp.route("/loanwords")
@login_required
def browse():
    q = (request.args.get("q") or "").strip()
    conf = (request.args.get("conf") or "").strip()
    rows = content.load_loanwords()
    if conf in ("high", "reviewed", "uncertain", "approx"):
        rows = [r for r in rows if r.get("confidence") == conf]
    if q:
        ql = q.lower()
        rows = [r for r in rows if
                ql in r.get("thai", "") or
                ql in r.get("sanskrit_iast", "").lower() or
                ql in r.get("sanskrit_thai", "") or
                ql in r.get("gloss_en", "").lower() or
                ql in r.get("gloss_th", "")]
    total = len(rows)
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    pages = max(1, (total + _PAGE - 1) // _PAGE)
    page = min(page, pages)
    shown = rows[(page - 1) * _PAGE: page * _PAGE]
    return render_template("loanwords.html", rows=shown, total=total,
                           q=q, conf=conf, page=page, pages=pages,
                           stats=content.loanword_stats())


@bp.route("/loanwords/review")
@login_required
def review():
    queue = content.loanword_review_queue()
    conn = db.get_db()
    reviews = db.get_loanword_reviews(conn)
    conn.close()
    only = request.args.get("only")  # 'todo' 只看未校
    items = []
    done = 0
    for r in queue:
        rv = reviews.get(r["thai"])
        if rv:
            done += 1
        if only == "todo" and rv:
            continue
        items.append({
            "thai": r["thai"],
            "sanskrit_thai": r.get("sanskrit_thai", ""),
            "iast": r.get("sanskrit_iast", ""),
            "dev": r.get("sanskrit_dev", ""),
            "gloss_th": r.get("gloss_th", ""),
            "gloss_en": r.get("gloss_en", ""),
            "confidence": r.get("confidence", ""),
            "note": r.get("note", ""),
            "rv_decision": rv["decision"] if rv else "",
            "rv_iast": rv["corrected_iast"] if rv else "",
            "rv_note": (rv["note"] or "") if rv else "",
            "rv_reviewer": rv["reviewer"] if rv else "",
        })
    return render_template("loanwords_review.html", items=items,
                           total=len(queue), done=done, only=only)


@bp.route("/loanwords/review/save", methods=["POST"])
@login_required
def review_save():
    data = request.get_json(silent=True) or {}
    thai = (data.get("thai") or "").strip()
    decision = (data.get("decision") or "").strip()
    iast = (data.get("iast") or "").strip()
    note = (data.get("note") or "").strip()
    if not thai or decision not in ("approved", "edited", "flagged"):
        return jsonify(ok=False, error="bad request"), 400
    reviewer = g.user["username"] if g.get("user") else "?"
    conn = db.get_db()
    with conn:
        db.upsert_loanword_review(conn, thai, decision, iast, note, reviewer)
        done = db.count_loanword_reviews(conn)
    conn.close()
    return jsonify(ok=True, done=done)


@bp.route("/loanwords/review/export")
@admin_required
def review_export():
    """導出校對結果 CSV（管理員）：可拿回去併進主表。"""
    conn = db.get_db()
    rows = db.list_loanword_reviews(conn)
    conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["thai", "decision", "corrected_iast", "note", "reviewer", "updated_at"])
    for r in rows:
        w.writerow([r["thai"], r["decision"], r["corrected_iast"] or "",
                    r["note"] or "", r["reviewer"] or "", r["updated_at"]])
    return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition":
                             "attachment; filename=loanword_reviews.csv"})


@bp.route("/loanwords/download")
@login_required
def download():
    from . import config
    if not config.LOANWORDS_CSV.exists():
        abort(404)
    return Response(config.LOANWORDS_CSV.read_bytes(),
                    mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition":
                             "attachment; filename=thai_sanskrit_loanwords.csv"})
