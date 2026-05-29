"""生成邀請碼。

用法：
    ./.venv/bin/python scripts/make_invite.py            # 生成 1 枚
    ./.venv/bin/python scripts/make_invite.py 5          # 生成 5 枚
    ./.venv/bin/python scripts/make_invite.py 3 "給師弟" # 帶備注
    ./.venv/bin/python scripts/make_invite.py --list     # 列出全部及使用情況
"""
import sys
import secrets
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db  # noqa: E402


def gen_code() -> str:
    # 易讀、無歧義字符
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


def main():
    db.init_db()
    conn = db.get_db()

    if len(sys.argv) > 1 and sys.argv[1] in ("--list", "-l"):
        rows = db.list_invites(conn)
        if not rows:
            print("（暫無邀請碼）")
        for r in rows:
            used = f"已用 by {r['used_by']} @ {r['used_at']}" if r["used_by"] else "未使用"
            note = f"  [{r['note']}]" if r["note"] else ""
            print(f"{r['code']}   {used}{note}")
        conn.close()
        return

    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    note = sys.argv[2] if len(sys.argv) > 2 else None
    codes = []
    with conn:
        for _ in range(n):
            code = gen_code()
            db.create_invite(conn, code, note)
            codes.append(code)
    conn.close()
    print(f"已生成 {n} 枚邀請碼" + (f"（備注：{note}）" if note else "") + "：")
    for c in codes:
        print("  " + c)


if __name__ == "__main__":
    main()
