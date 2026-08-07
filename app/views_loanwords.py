"""泰-梵借詞表：瀏覽（可搜索）+ 人工校對工作頁（標正確/改 IAST，存 SQLite）。

⚠ 2026-08-01 第四輪：補上 `gloss_th`（泰文釋義欄）的殘留缺口。

第三輪鎖住的是 /learn 站那份 `loanwords.json`（access.py 按路徑攔 before_request）。
但同一批數據還有 **CSV 這一路**，三個出口全都只有 `login_required`：

  ① /loanwords 瀏覽頁 —— `{{ r.gloss_en or r.gloss_th }}` 在 gloss_en 為空時
     回退顯示泰文釋義。實測 5,556 條裏 4,300 條（77%）只有 gloss_th，
     也就是說學生看到的那一欄幾乎全是 ORST 數據。
  ② /loanwords 的搜索框 —— 舊代碼把 gloss_th 也放進匹配欄位。就算頁面不顯示，
     「搜得到」本身就是一個 oracle：逐字試探能把釋義內容問出來。**這條比 ① 隱蔽**，
     只改模板不改搜索等於沒補。
  ③ /loanwords/download —— 整份 CSV（含 5,041 條 gloss_th）交給任何登錄帳號。

外加 ④ /loanwords/review 校對頁，`{{ it.gloss_th or it.gloss_en }}`，泰文還排在前面。

處置：**只剝 gloss_th 這一欄，不整頁/整檔 404**。理由是這一欄以外的內容
（泰語詞、對應梵語詞、IAST、天城體、置信度）不是 ORST 的東西——那正是版権審計
建議保留的「哪個泰詞源自哪個梵詞」；整份鎖掉會把無版權障礙的本站成果一起關掉。
JSON 那份當初整份鎖是因為按路徑攔沒法改寫檔案內容，這裏是 Python 現生成響應，
能精確到欄，就不該用鈍器。

判斷走 `roles.can_view_item("loanwords_th_defs", "resource")`——與詞典/整書
同一個函式、同一份清冊（inventory.RESOURCES 的 loanwords_th_defs）。
因此以後把該項標進某個 worker 專案，這四個出口會**同時**對那位工作人員解鎖，
不必再逐處改代碼。這也正是用戶說的「請人來核泰語詞源準確性」那個場景。
"""
import csv
import io
from flask import (Blueprint, render_template, request, jsonify, g, Response, abort)
from . import content, db, roles
from .auth import login_required, admin_required

bp = Blueprint("loanwords", __name__)

_PAGE = 60

# 受限資料在清冊裏的 key（app/inventory.py 的 RESOURCES）。
_TH_DEFS = "loanwords_th_defs"


def _may_see_th() -> bool:
    """當前請求者能否看泰文釋義欄：creator/admin 恒可；worker 視專案標籤而定。"""
    return roles.can_view_item(_TH_DEFS, "resource")


def _strip_th(rows):
    """去掉 gloss_th 欄。**必須複製**——content.load_loanwords() 回的是進程級
    緩存的同一批 dict，就地改會把 admin 的數據也一併抹掉（且只在重啓後才恢復）。"""
    return [dict(r, gloss_th="") for r in rows]


@bp.route("/loanwords")
@login_required
def browse():
    q = (request.args.get("q") or "").strip()
    conf = (request.args.get("conf") or "").strip()
    may_th = _may_see_th()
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
                # ⚠ 無權者不得用 gloss_th 參與匹配：命中與否會泄露釋義內容
                # （逐字試探＝一個查詢 oracle），只藏不搜是補不乾淨的。
                (may_th and ql in r.get("gloss_th", ""))]
    total = len(rows)
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    pages = max(1, (total + _PAGE - 1) // _PAGE)
    page = min(page, pages)
    shown = rows[(page - 1) * _PAGE: page * _PAGE]
    if not may_th:
        shown = _strip_th(shown)   # 只複製這一頁 60 條，不動整份緩存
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
    may_th = _may_see_th()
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
            # 校對頁模板是 `it.gloss_th or it.gloss_en`，泰文還排在前面 →
            # 無權者這裏必須給空串，否則 300 條待校裏 196 條直接把 ORST 釋義端出去。
            "gloss_th": r.get("gloss_th", "") if may_th else "",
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
@admin_required
# 260807 補：瀏覽頁（review()）維持 login_required 是有意的——上面模組註解已說明未來
# worker 專案會需要看到這頁，敏感的 gloss_th 欄位也已經逐欄用 _may_see_th() 擋住。
# 但「寫入」是另一回事：QA 測試時發現任何登錄帳號都能提交校對決定，實際把一筆空白
# 借詞寫成「已核・edited」——這不是版權洩漏，是任何人都能污染校對紀錄。worker 角色
# 目前（KOSA_PROJECTS 空）尚未接上寫入權限判斷，先收緊到 admin，之後真的要讓 worker
# 也能寫，再比照 can_view_item() 的模式做逐項判斷，不要退回 login_required。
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
    """借詞表 CSV 下載。

    **選了「剝欄」而不是 `admin_only` 整檔 404**，理由見模塊開頭：
    gloss_th 以外的九欄不是 ORST 的東西，整檔關掉會連本站自己的成果一起關；
    而且瀏覽頁對學生仍然開放（只是少一欄），下載卻整個 404 會前後不一致。
    無權者拿到的是**同一份表少一欄**，欄位語義不變，仍可直接餵給下游腳本。

    有權者（creator/admin，將來加上被標進專案的 worker）走原路：直接送原檔字節，
    不經 csv 模塊重寫，避免任何引號/換行/BOM 的往返差異。
    """
    from . import config
    if not config.LOANWORDS_CSV.exists():
        abort(404)
    if _may_see_th():
        return Response(config.LOANWORDS_CSV.read_bytes(),
                        mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition":
                                 "attachment; filename=thai_sanskrit_loanwords.csv"})

    with open(config.LOANWORDS_CSV, encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        try:
            drop = header.index("gloss_th")
        except ValueError:      # 上游改了表頭：寧可不給，也不要猜哪一欄是它
            abort(404)
        buf = io.StringIO(newline="")
        w = csv.writer(buf)
        w.writerow([c for i, c in enumerate(header) if i != drop])
        for row in reader:
            w.writerow([c for i, c in enumerate(row) if i != drop])
    return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition":
                             "attachment; filename=thai_sanskrit_loanwords.csv"})
