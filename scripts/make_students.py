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
    scp <outdir>/students.sql oracle-sanskrit:/tmp/
    ssh oracle-sanskrit "sudo sqlite3 /opt/corpus/data/corpus.db < /tmp/students.sql && sudo rm /tmp/students.sql"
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
    print("  套用：scp students.sql 到服務器後 sudo sqlite3 /opt/corpus/data/corpus.db < students.sql")


if __name__ == "__main__":
    main()
