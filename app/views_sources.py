# -*- coding: utf-8 -*-
"""用戶個人文庫 API（260806b）——上傳／抽取／列表／下載／預覽／改名／刪除。

零 AI 調用：這裡只管檔案本身；「把某份文獻拉進討論範圍」是 views_roundtable.py/
views_discuss.py 那邊透過 scope_items 引用 user_sources.id，本檔案不碰那一層。

安全模型（260806b §9.2）：收檔驗魔數（MIME 聲明不可信）；原件回傳一律
attachment+nosniff，不 inline 渲染即無 XSS 面；不做病毒掃描（檔案永不執行、
只回給上傳者本人，威脅模型裡沒有它的位置，明確記錄不做，以免日後誤補）。
"""
import hashlib
import os

from flask import Blueprint, request, jsonify, g, send_file

from .auth import login_required
from . import db
from . import user_sources as us
from .ratelimit import rate_ok

bp = Blueprint("sources", __name__)

MAX_SOURCE_FILE = 25 * 1024 * 1024  # 260806b §3.4：單檔上限（上傳通道的舒適區）
_UPLOAD_BODY_LIMIT = MAX_SOURCE_FILE + 1 * 1024 * 1024  # +1MB：multipart 開銷
_EXT_WHITELIST = {"pdf", "docx"}
_MAGIC = {
    "pdf": (b"%PDF-",),
    "docx": (b"PK\x03\x04",),  # docx 是 zip 容器
}


def _quota_limit() -> int:
    return int(os.environ.get("KOSA_SOURCE_QUOTA", 100 * 1024 * 1024))


# 260806c CP3-3：body 限制的放寬掛在 app/__init__.py 的 app 級 before_request
# （必須搶在 csrf.init_app 註冊之前，見該處註釋——CSRF 檢查存取 request.form
# 本身就會按當時的 max_content_length 判 413，藍圖級 before_request 來不及）。
# 這裡不重複掛一次，_UPLOAD_BODY_LIMIT 常數留在這裡給那邊 import。


def _row_to_dict(r):
    return {
        "id": r["id"], "kind": r["kind"], "title": r["title"],
        "orig_filename": r["orig_filename"], "src_url": r["src_url"],
        "bytes_original": r["bytes_original"], "bytes_extracted": r["bytes_extracted"],
        "chars_extracted": r["chars_extracted"],
        "est_tokens": r["est_tokens"], "n_chunks": r["n_chunks"],
        "status": r["status"], "error": r["error"], "created_at": r["created_at"],
    }


@bp.route("/api/sources", methods=["GET"])
@login_required
def api_list_sources():
    conn = db.get_db()
    rows = db.list_user_sources(conn, g.user["id"])
    used = db.user_source_quota_used(conn, g.user["id"])
    conn.close()
    return jsonify({
        "sources": [_row_to_dict(r) for r in rows],
        "quota_used": used, "quota_limit": _quota_limit(),
    })


@bp.route("/api/sources", methods=["POST"])
@login_required
def api_upload_source():
    # 260807：抽取子行程隔離上線後，同時抽取數被壓到 1（見 user_sources 的記憶體
    # 算式）——這解決了「4 個併發炸彈同時爆」的問題，但換來一個較輕的新面：
    # 一個帳號用迴圈狂傳（每次都被拒收，不佔配額，因為失敗不落庫），排隊佇列
    # 會被佔滿，讓其他人的正常上傳持續拿 503。這裡按帳號限流擋掉這條路徑；
    # 一小時 20 次對正常「整理文庫」的使用節奏很寬裕，不影響真實使用。
    if not rate_ok(f"upload_source:{g.user['id']}", 20, 3600):
        return jsonify({"error": "上傳過於頻繁，請稍候再試。"}), 429
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "沒有收到檔案"}), 400

    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext == "doc":
        return jsonify({"error": "不支援舊版 .doc 格式，請在 Word 裡另存為 .docx 後重傳。"}), 400
    if ext not in _EXT_WHITELIST:
        return jsonify({"error": f"不支援的檔案類型：.{ext}（僅接受 PDF、Word .docx）"}), 400

    file_bytes = f.read()
    if len(file_bytes) > MAX_SOURCE_FILE:
        return jsonify({"error": f"檔案超過單檔上限（{MAX_SOURCE_FILE // 1024 // 1024}MB）"}), 413

    magics = _MAGIC[ext]
    if not any(file_bytes.startswith(m) for m in magics):
        return jsonify({"error": "檔案內容跟副檔名不符（魔數驗證失敗），請確認檔案未損壞。"}), 400

    conn = db.get_db()
    sha = hashlib.sha256(file_bytes).hexdigest()

    # 同人同檔去重（260806b §3.2）：重傳指回原 source，不重複計費。
    existing = db.find_user_source_by_sha(conn, g.user["id"], sha)
    if existing:
        conn.close()
        return jsonify({"ok": True, "id": existing["id"], "deduped": True})

    used = db.user_source_quota_used(conn, g.user["id"])
    limit = _quota_limit()
    # 配額預査用「原件位元組」先擋一次（保守但夠用：抽取物通常比原件小，真正
    # 精準的口徑在抽取完成、拿到 bytes_extracted 後於落庫前再核一次）。
    if used + len(file_bytes) > limit:
        conn.close()
        remaining = max(0, limit - used)
        return jsonify({
            "error": "QUOTA_EXCEEDED",
            "message": f"上傳空間不足：剩餘 {remaining // 1024 // 1024}MB，此檔 {len(file_bytes) // 1024 // 1024}MB。",
        }), 413

    title = (request.form.get("title") or f.filename).strip()[:200]

    extractor = us.extract_pdf if ext == "pdf" else us.extract_docx
    tmp_path_holder = {}
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path_holder["path"] = tmp.name
    from pathlib import Path
    tmp_path = Path(tmp_path_holder["path"])
    try:
        result = extractor(tmp_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    if not result["ok"]:
        # 260829 判斷②：無文字層（掃描版）時，先試着分類版面/文種再拒收——
        # 暫存檔要留到這一步用完才刪，其餘拒收原因（頁數超標／檔案本身壞掉）
        # 不觸發分類，維持原本「抽取完立刻清暫存檔」的既有紀律。
        classification = None
        if ext == "pdf" and result.get("reason") == us.NO_TEXT_LAYER_REASON:
            classify = us.classify_scanned_pdf(tmp_path)
            if classify["ok"]:
                classification = classify["classification"]
            # classify 本身失敗（渲染失敗／AI基礎設施失敗）不額外處理——
            # 退回下面原本的純文字拒收訊息，不假裝有分類結果。
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        conn.close()
        # 260807：抽取改在受限子行程裏跑（見 user_sources 頂部「受限子行程」一節），
        # 多了一種新的失敗形態——「抽取通道正忙、根本還沒開始處理」。這一種是
        # 暫時性的、重試會成功，語意上是 503 而不是 422（422 = 這個檔案本身不行，
        # 重試沒有意義）。其餘失敗（記憶體封頂、逾時、被系統終止、格式不對）
        # 一律 422，且訊息已經在 user_sources 那邊統一翻成人話，這裏不再加工。
        if result.get("busy"):
            resp = jsonify({"error": result["error"]})
            resp.headers["Retry-After"] = "10"
            return resp, 503
        payload = {"error": result["error"]}
        if classification is not None:
            # 只回報觀察到的特徵，不回報/不觸發任何 OCR 引擎選擇——判斷①②
            # 分工見 gemini_layout_client.py 頂部說明，OCR 執行本身還沒做，
            # 這裡純粹是「告知偵測結果」（架構設計 P1 階段：只告知不執行）。
            payload["layout_classification"] = classification
        return jsonify(payload), 422

    try:
        os.unlink(tmp_path)
    except OSError:
        pass

    full_text = result["full_text"]
    chunks = us.build_chunks(full_text, result.get("page_lens"))
    bytes_extracted = len(full_text.encode("utf-8"))

    # 抽取完成後用真實口徑（原件＋抽取物）再核一次配額——這才是 260806b §3.4
    # 定義的正式記帳口徑，前面那次只是省一趟抽取的粗篩。
    if used + len(file_bytes) + bytes_extracted > limit:
        conn.close()
        remaining = max(0, limit - used)
        return jsonify({
            "error": "QUOTA_EXCEEDED",
            "message": f"上傳空間不足：剩餘 {remaining // 1024 // 1024}MB。",
        }), 413

    est_tokens = int(len(full_text) / 3.0)  # 與 llm_chat.CHARS_PER_TOKEN_F2 同一常數精神

    with conn:
        source_id = db.create_user_source(
            conn, g.user["id"], kind=ext, title=title, sha256=sha,
            bytes_original=len(file_bytes), orig_filename=f.filename,
            bytes_extracted=bytes_extracted, chars_extracted=len(full_text), est_tokens=est_tokens,
            n_chunks=len(chunks), status="ready",
        )
    us.save_source_files(g.user["id"], source_id, ext, file_bytes, full_text, chunks)
    conn.close()
    return jsonify({"ok": True, "id": source_id})


@bp.route("/api/sources/<int:source_id>/file")
@login_required
def api_download_source(source_id):
    conn = db.get_db()
    row = db.get_user_source(conn, g.user["id"], source_id)
    conn.close()
    if not row:
        return jsonify({"error": "找不到這份文獻"}), 404
    p = us.original_path(g.user["id"], source_id, row["kind"])
    if not p.exists():
        return jsonify({"error": "原件已不在磁碟上"}), 404
    resp = send_file(p, as_attachment=True, download_name=row["orig_filename"] or p.name)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.route("/api/sources/<int:source_id>/text")
@login_required
def api_preview_source(source_id):
    conn = db.get_db()
    row = db.get_user_source(conn, g.user["id"], source_id)
    conn.close()
    if not row:
        return jsonify({"error": "找不到這份文獻"}), 404
    try:
        s = int(request.args.get("s", 0))
        n = int(request.args.get("n", 2000))
    except ValueError:
        return jsonify({"error": "無效的 s/n"}), 400
    text = us.read_extracted_slice(g.user["id"], source_id, s, n)
    return jsonify({"text": text})


@bp.route("/api/sources/<int:source_id>", methods=["PUT"])
@login_required
def api_rename_source(source_id):
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()[:200]
    if not title:
        return jsonify({"error": "標題不可為空"}), 400
    conn = db.get_db()
    if not db.get_user_source(conn, g.user["id"], source_id):
        conn.close()
        return jsonify({"error": "找不到這份文獻"}), 404
    with conn:
        db.rename_user_source(conn, g.user["id"], source_id, title)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/api/sources/<int:source_id>", methods=["DELETE"])
@login_required
def api_delete_source(source_id):
    conn = db.get_db()
    row = db.get_user_source(conn, g.user["id"], source_id)
    if not row:
        conn.close()
        return jsonify({"error": "找不到這份文獻"}), 404
    with conn:
        db.delete_user_source(conn, g.user["id"], source_id)
    conn.close()
    # 260806b §8.3：物理刪檔即時執行，配額即時釋放，不能只軟刪 DB 行。
    us.delete_source_files(g.user["id"], source_id)
    return jsonify({"ok": True})
