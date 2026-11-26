# -*- coding: utf-8 -*-
"""260810 一次性修復：resolvePrefix()/_resolve_model() 的 :batch 誤選 bug
（見 app/openai_compat.py、templates/preferences.html 同日修復）在程式碼修好
之前，已經把壞掉的 `or:<model>:batch` engine_spec 寫進三個地方：

  1. discussions.db 的 participants（圓桌席位——已知至少一個真實的 GPT 席位中招）
  2. kosa.db 的 user_ai_actions（自訂動作的模型綁定）
  3. kosa.db 的 user_prefs（每用戶 JSON blob 裡的 aiEngines.default／per-function）

程式碼修好只擋住新的壞資料繼續產生，這三處**已經存在**的壞資料不會自己好——
下次有人點名那個席位、跑那個自訂動作、或用那個 per-function 綁定，一樣會撞
「This model is only available through the Batch API」。這支腳本把它們攤平：
`or:X:batch` → `or:X`，其餘欄位不動。

冪等：LIKE 條件本身保證重複執行不會有副作用（改完就不再匹配）。
執行前務必先備份兩個資料庫檔案（見下方 main()）。

用法：
    python3 scripts/fix_batch_engine_specs.py [--db-dir DIR] [--dry-run]

--db-dir 預設讀 KOSA_DB 所在目錄（跟 app/config.py 同一套慣例）；
--dry-run 只印出會改幾筆，不寫入。
"""
import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SITE))


def _backup(path: Path) -> Path:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst = path.with_name(f"{path.name}.bak-{ts}")
    shutil.copy2(path, dst)
    return dst


def fix_participants(discussions_db: Path, dry_run: bool) -> int:
    if not discussions_db.exists():
        print(f"  [跳過] {discussions_db} 不存在")
        return 0
    conn = sqlite3.connect(discussions_db)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, thread_id, name, engine_spec FROM participants "
            "WHERE engine_spec LIKE 'or:%:batch'"
        ).fetchall()
        for r in rows:
            fixed = r["engine_spec"][: -len(":batch")]
            print(f"    participants.id={r['id']} thread={r['thread_id']} "
                  f"name={r['name']!r}：{r['engine_spec']} → {fixed}")
        if rows and not dry_run:
            with conn:
                conn.execute(
                    "UPDATE participants SET engine_spec = substr(engine_spec, 1, "
                    "length(engine_spec) - 6) WHERE engine_spec LIKE 'or:%:batch'"
                )
        return len(rows)
    finally:
        conn.close()


def fix_user_ai_actions(kosa_db: Path, dry_run: bool) -> int:
    conn = sqlite3.connect(kosa_db)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, user_id, name, engine_spec FROM user_ai_actions "
            "WHERE engine_spec LIKE 'or:%:batch'"
        ).fetchall()
        for r in rows:
            fixed = r["engine_spec"][: -len(":batch")]
            print(f"    user_ai_actions.id={r['id']} user={r['user_id']} "
                  f"name={r['name']!r}：{r['engine_spec']} → {fixed}")
        if rows and not dry_run:
            with conn:
                conn.execute(
                    "UPDATE user_ai_actions SET engine_spec = substr(engine_spec, 1, "
                    "length(engine_spec) - 6) WHERE engine_spec LIKE 'or:%:batch'"
                )
        return len(rows)
    finally:
        conn.close()


def fix_user_prefs(kosa_db: Path, dry_run: bool) -> int:
    """aiEngines 的值分兩種形狀：{default: 'or:X:batch'} 跟
    {perFn: {translate: 'or:X:batch', ...}}——見 preferences.html 的
    setDefaultEngine()／per-function 綁定寫入邏輯。兩種都要掃。"""
    import json

    conn = sqlite3.connect(kosa_db)
    conn.row_factory = sqlite3.Row
    changed = 0
    try:
        rows = conn.execute("SELECT user_id, data FROM user_prefs").fetchall()
        for r in rows:
            try:
                data = json.loads(r["data"])
            except (TypeError, ValueError):
                continue
            engines = data.get("aiEngines")
            if not isinstance(engines, dict):
                continue
            touched = False
            for key, val in list(engines.items()):
                if isinstance(val, str) and val.startswith("or:") and val.endswith(":batch"):
                    fixed = val[: -len(":batch")]
                    print(f"    user_prefs.user_id={r['user_id']} aiEngines.{key}："
                          f"{val} → {fixed}")
                    engines[key] = fixed
                    touched = True
            if touched:
                changed += 1
                if not dry_run:
                    data["aiEngines"] = engines
                    with conn:
                        conn.execute("UPDATE user_prefs SET data=? WHERE user_id=?",
                                     (json.dumps(data, ensure_ascii=False), r["user_id"]))
        return changed
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-dir", default=None,
                     help="預設讀 KOSA_DB 環境變數所在目錄，否則用 app/data")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.db_dir:
        db_dir = Path(args.db_dir)
    else:
        from app import config
        db_dir = config.DB_PATH.parent

    kosa_db = db_dir / "kosa.db"
    discussions_db = db_dir / "discussions.db"

    if not kosa_db.exists():
        print(f"找不到 {kosa_db}，中止（未確認資料庫位置前不動手）")
        sys.exit(1)

    print(f"資料庫目錄：{db_dir}" + ("（dry-run，不寫入）" if args.dry_run else ""))

    if not args.dry_run:
        b1 = _backup(kosa_db)
        print(f"已備份 {kosa_db} → {b1}")
        if discussions_db.exists():
            b2 = _backup(discussions_db)
            print(f"已備份 {discussions_db} → {b2}")

    print("\n── participants（圓桌席位，discussions.db）────")
    n1 = fix_participants(discussions_db, args.dry_run)
    print("\n── user_ai_actions（自訂動作，kosa.db）────")
    n2 = fix_user_ai_actions(kosa_db, args.dry_run)
    print("\n── user_prefs（每用戶偏好 blob，kosa.db）────")
    n3 = fix_user_prefs(kosa_db, args.dry_run)

    print(f"\n共修復 {n1 + n2 + n3} 筆（participants={n1} user_ai_actions={n2} user_prefs={n3}）")
    if args.dry_run:
        print("dry-run 模式，未實際寫入——確認無誤後拿掉 --dry-run 重跑。")


if __name__ == "__main__":
    main()
