# -*- coding: utf-8 -*-
"""260810 一次性修復：Task 1.1 刪除了站方 site:gemini／用戶自帶 own:gemini 兩條
整條 AI 引擎路徑（站方金鑰已吊銷，見 app/retired.py）。程式碼層面（後端 410、
前端拿掉可選項）擋住了新的壞資料繼續產生，但**已經存在**的舊 engine_spec 值
不會自己好——下次讀到那筆資料的地方，若沒有專門的相容處理，行為會是「解析出
一個保證失敗的引擎」而不是乾淨地退回「跟隨預設」。這支腳本把它們清乾淨：

  1. kosa.db 的 user_ai_actions.engine_spec：'own:gemini'／'site:gemini' → NULL
     （NULL 在這欄位的既有語意就是「跟隨主力模型」，不是新發明的狀態）。
  2. kosa.db 的 user_prefs：每用戶 aiEngines JSON blob 裡（default 鍵／
     per-function 鍵兩種形狀都要掃，跟 fix_batch_engine_specs.py 的
     fix_user_prefs 同一套掃描邏輯），值恰好是 'own:gemini' 或 'site:gemini'
     的鍵**整個刪掉**（不是改寫成別的字串／null——aiEngines 字典裡「這個
     功能沒有這個鍵」本來就代表「跟隨 default」，多寫一個 null 值反而是
     多此一舉的新狀態，跟既有讀取邏輯 `engines[fn] || engines.default` 的
     假設不符）。

  ⚠ 刻意不動 discussions.db 的 participants 表——那是圓桌的歷史發言記錄，
  舊席位的 engine_spec 是「這個人当時是誰在說話」的史實，不因為那個引擎後來
  退役就竄改歷史（跟 fix_batch_engine_specs.py 的 fix_participants 那種
  「單純修一個誤選的 bug 值」性質不同：這裡的 own:gemini/site:gemini 从來
  都是有效值,只是後來這個功能整條退役,不是資料本身有錯）。這也是
  app/views_roundtable.py._engine_spec_ok()／_others_desc() 允許舊圓桌繼續
  顯示這些歷史席位、只是新席位不能再選、且 /call、/prepare_own 兩個端點
  整條 410 的原因。

冪等：第二次執行時，user_ai_actions 那批 UPDATE 的 WHERE 條件本身保證不會
再匹配到已經修過的行；user_prefs 那批用 Python 逐行掃描，同樣不會對已經
不含這兩個值的 blob 再算出變更。

執行前務必先備份兩個資料庫檔案（見下方 main()，同 fix_batch_engine_specs.py
的做法）。

用法：
    python3 scripts/retire_gemini_engine_specs.py [--db-dir DIR] [--dry-run]

--db-dir 預設讀 KOSA_DB 所在目錄（跟 app/config.py 同一套慣例）；
--dry-run 只印出會改幾筆，不寫入。
"""
import argparse
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SITE))

_RETIRED_SPECS = ("own:gemini", "site:gemini")


def _backup(path: Path) -> Path:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst = path.with_name(f"{path.name}.bak-{ts}")
    shutil.copy2(path, dst)
    return dst


def fix_user_ai_actions(kosa_db: Path, dry_run: bool) -> int:
    """user_ai_actions.engine_spec IN ('own:gemini','site:gemini') → NULL
    （「跟隨主力模型」，這欄位既有的 NULL 語意，見 app/views_actions.py
    prepare_action_request 的 model_id 優先序：不設 engine_spec 時退回站方
    預設前綴解析）。"""
    conn = sqlite3.connect(kosa_db)
    conn.row_factory = sqlite3.Row
    try:
        placeholders = ",".join("?" * len(_RETIRED_SPECS))
        rows = conn.execute(
            f"SELECT id, user_id, name, engine_spec FROM user_ai_actions "
            f"WHERE engine_spec IN ({placeholders})", _RETIRED_SPECS,
        ).fetchall()
        for r in rows:
            print(f"    user_ai_actions.id={r['id']} user={r['user_id']} "
                  f"name={r['name']!r}：{r['engine_spec']} → NULL（跟隨主力模型）")
        if rows and not dry_run:
            with conn:
                conn.execute(
                    f"UPDATE user_ai_actions SET engine_spec = NULL "
                    f"WHERE engine_spec IN ({placeholders})", _RETIRED_SPECS,
                )
        return len(rows)
    finally:
        conn.close()


def fix_user_prefs(kosa_db: Path, dry_run: bool) -> int:
    """aiEngines 的值分兩種形狀：{default: 'own:gemini'} 跟
    {translate: 'site:gemini', ...}——同 fix_batch_engine_specs.py 的
    fix_user_prefs 兩種形狀都要掃。跟那支腳本的關鍵差異：這裡是**整個刪掉
    那把鍵**，不是改寫成別的值——「這個功能沒特別設定」跟「這個功能被設定成
    一個已經退役的值」是兩種不同的狀態，刪掉鍵才會讓既有讀取邏輯
    `engines[fn] || engines.default` 正確落回預設，留著任何字串值都只是
    換一種方式壞掉。"""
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
                if val in _RETIRED_SPECS:
                    print(f"    user_prefs.user_id={r['user_id']} aiEngines.{key}："
                          f"{val} → （移除此鍵，跟隨主力模型／站方預設）")
                    del engines[key]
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

    if not kosa_db.exists():
        print(f"找不到 {kosa_db}，中止（未確認資料庫位置前不動手）")
        sys.exit(1)

    print(f"資料庫目錄：{db_dir}" + ("（dry-run，不寫入）" if args.dry_run else ""))
    print("（discussions.db 的 participants 表刻意不動——歷史圓桌發言記錄，見本檔案開頭說明）")

    if not args.dry_run:
        b1 = _backup(kosa_db)
        print(f"已備份 {kosa_db} → {b1}")

    print("\n── user_ai_actions（自訂動作，kosa.db）────")
    n1 = fix_user_ai_actions(kosa_db, args.dry_run)
    print("\n── user_prefs（每用戶偏好 blob，kosa.db）────")
    n2 = fix_user_prefs(kosa_db, args.dry_run)

    print(f"\n共修復 {n1 + n2} 筆（user_ai_actions={n1} user_prefs={n2}）")
    if args.dry_run:
        print("dry-run 模式，未實際寫入——確認無誤後拿掉 --dry-run 重跑。")


if __name__ == "__main__":
    main()
