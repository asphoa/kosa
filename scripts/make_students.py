"""批量生成學生賬號：本地產出 SQL + 憑證表，服務器端一條命令套用。

不 import app（無 Flask 依賴），哈希參數與 app/auth.py 完全一致，可在任何
Python 3.10+ 環境單獨運行。

用法：
    python3 scripts/make_students.py                        # 默認 30 個 student01..30
    python3 scripts/make_students.py --count 20
    python3 scripts/make_students.py --named sombat,teerakiat
    python3 scripts/make_students.py --invites 10           # 另生成 10 枚邀請碼
    python3 scripts/make_students.py --outdir data/students_20260710

產物（默認寫到 --outdir）：
    students.sql        BEGIN…COMMIT 原子事務；用戶名衝突則整體回滾
    credentials.csv     username,password 明文憑證表（發給學生後應提示改密）
    invites.txt         邀請碼清單（想自選用戶名的人走註冊頁）

服務器套用（在有 ssh 權限的終端跑）：
    scp <outdir>/students.sql ovh-rise1:/tmp/
    ssh ovh-rise1 "sudo sqlite3 /opt/kosa/appdata/kosa.db < /tmp/students.sql && sudo rm /tmp/students.sql"
"""
import argparse
import csv
import hashlib
import secrets
from datetime import datetime, timezone
from pathlib import Path

# 與 app/auth.py 保持一致
_N, _R, _P, _DKLEN = 2 ** 14, 8, 1, 32

# 密碼詞庫：短小、ASCII、對梵語系學生友好
_WORDS = [
    "agni", "soma", "veda", "gita", "yoga", "deva", "loka", "vana",
    "surya", "candra", "mitra", "indra", "usha", "vayu", "nadi", "mala",
    "padma", "ratna", "sutra", "karma", "dhara", "tara", "kavi", "rishi",
]

_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${key.hex()}"


def _check_matches_app_auth() -> None:
    """260807 安全審查：這份雜湊是刻意複製自 app/auth.py 的獨立實作（見檔頭
    說明，為了不依賴 Flask），但「兩份實作」正是這次審查真的咬到人的形狀——
    當時本地測試帳號用另一套雜湊建的，格式不同、任何密碼都登不進去,而且不會
    有任何錯誤訊息,純粹靜默失敗。這份腳本本身沒辦法在不 import app 的前提下
    自動防這件事,只能退而求其次:**如果**這次剛好是在有完整環境（venv 裝了
    Flask）的機器上跑,就順手比對一次雙方參數／輸出是否一致,不一致就直接
    中止,別讓一批帳號悄悄產生成登不進去的密碼;**如果**是在沒有 Flask 的
    受限環境跑（腳本原本設計要撐的那個場景），比對不了就跳過,不強求。"""
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from app.auth import hash_password as app_hash_password, verify_password as app_verify
    except ImportError:
        return  # 沒有 Flask 環境，這份腳本本來就該在這種情況下照跑，不比對
    test_pw = "cross-check-260807-" + secrets.token_hex(4)
    mine = hash_password(test_pw)
    if not app_verify(test_pw, mine):
        raise SystemExit(
            "make_students.py 的雜湊實作跟 app/auth.py 對不上了——這份腳本產出的密碼"
            "會讓學生登不進去。請先同步兩邊的 scrypt 參數（_N/_R/_P/_DKLEN），"
            "確認後再重新產帳號。"
        )


def gen_password() -> str:
    a, b = secrets.choice(_WORDS), secrets.choice(_WORDS)
    return f"{a}{secrets.randbelow(90) + 10}{b}"       # 例：soma42agni，恆 ≥10 位


def gen_invite_code() -> str:
    return "-".join(
        "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(4)) for _ in range(3)
    )


def sql_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def main():
    _check_matches_app_auth()
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--prefix", default="student")
    ap.add_argument("--named", default="", help="逗號分隔的額外用戶名")
    ap.add_argument("--invites", type=int, default=0)
    ap.add_argument("--note", default="", help="邀請碼備注")
    ap.add_argument("--outdir", default="data/students")
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    usernames = [f"{args.prefix}{i:02d}" for i in range(1, args.count + 1)]
    usernames += [n.strip() for n in args.named.split(",") if n.strip()]

    rows = [(u, gen_password()) for u in usernames]

    sql_lines = ["BEGIN;"]
    for u, pw in rows:
        sql_lines.append(
            "INSERT INTO users (username, password_hash, is_admin, created_at) "
            f"VALUES ({sql_quote(u)}, {sql_quote(hash_password(pw))}, 0, {sql_quote(now)});"
        )
    invite_codes = [gen_invite_code() for _ in range(args.invites)]
    for code in invite_codes:
        sql_lines.append(
            "INSERT INTO invites (code, note, created_at) "
            f"VALUES ({sql_quote(code)}, {sql_quote(args.note)}, {sql_quote(now)});"
        )
    sql_lines.append("COMMIT;")
    (outdir / "students.sql").write_text("\n".join(sql_lines) + "\n")

    with open(outdir / "credentials.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["username", "password"])
        w.writerows(rows)

    if invite_codes:
        (outdir / "invites.txt").write_text("\n".join(invite_codes) + "\n")

    print(f"✓ {len(rows)} 個賬號、{len(invite_codes)} 枚邀請碼 → {outdir}/")
    print("  套用：scp students.sql 到服務器後 sudo sqlite3 /opt/kosa/appdata/kosa.db < students.sql")


if __name__ == "__main__":
    main()
