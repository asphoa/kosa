"""生成邀請碼（單用碼 / 班級碼）。

用法：
    ./.venv/bin/python scripts/make_invite.py                      # 生成 1 枚單用碼
    ./.venv/bin/python scripts/make_invite.py 5                    # 生成 5 枚單用碼
    ./.venv/bin/python scripts/make_invite.py 3 "給師弟"          # 帶備注
    ./.venv/bin/python scripts/make_invite.py --list              # 列出全部及使用情況

    班級碼（全班共用一枚、可設人數上限與有效期）：
    ./.venv/bin/python scripts/make_invite.py --class 2026-1                 # 不限人數、不過期
    ./.venv/bin/python scripts/make_invite.py --class 2026-1 --max 40 --days 30
        # 班級 2026-1、限 40 人、30 天後過期

參數：
    --class <cohort>   生成一枚班級碼，並把 cohort 標籤寫入（註冊者自動歸此班）
    --max <n>          人數上限（0 = 不限，默認 0）
    --days <n>         有效天數（0 = 不過期，默認 0）
    --note <text>      備注
"""
import sys
import os
import argparse
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db  # noqa: E402


def _list(conn):
    rows = db.list_invites(conn)
    if not rows:
        print("（暫無邀請碼）")
    for r in rows:
        mu = r["max_uses"] if r["max_uses"] is not None else 1
        cap = "∞" if mu == 0 else str(mu)
        status = db.invite_status(r)
        cohort = f"  班級={r['cohort']}" if r["cohort"] else ""
        note = f"  [{r['note']}]" if r["note"] else ""
        exp = f"  過期={r['expires_at'][:10]}" if r["expires_at"] else ""
        print(f"{r['code']}   {r['uses'] or 0}/{cap}  {status}{cohort}{exp}{note}")


def main():
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("count", nargs="?", default="1")
    ap.add_argument("note_pos", nargs="?", default=None)
    ap.add_argument("--list", "-l", action="store_true", dest="do_list")
    ap.add_argument("--class", dest="cohort", default=None)
    ap.add_argument("--max", dest="max_uses", type=int, default=0)
    ap.add_argument("--days", dest="days", type=int, default=0)
    ap.add_argument("--note", dest="note", default=None)
    args = ap.parse_args()

    db.init_db()
    conn = db.get_db()

    if args.do_list:
        _list(conn)
        conn.close()
        return

    expires_at = None
    if args.days > 0:
        expires_at = (datetime.now(timezone.utc) + timedelta(days=args.days)).isoformat(timespec="seconds")
    note = args.note or args.note_pos

    if args.cohort is not None:
        # 班級碼：默認一枚
        code = db.gen_invite_code()
        with conn:
            db.create_invite(conn, code, note, max_uses=args.max_uses,
                             expires_at=expires_at, cohort=args.cohort)
        conn.close()
        cap = "不限人數" if args.max_uses == 0 else f"限 {args.max_uses} 人"
        exp = f"、{args.days} 天後過期" if args.days > 0 else "、不過期"
        print(f"班級碼（班級 {args.cohort}，{cap}{exp}）：\n  {code}")
        return

    n = int(args.count)
    codes = []
    with conn:
        for _ in range(n):
            code = db.gen_invite_code()
            db.create_invite(conn, code, note)   # 單用碼：max_uses 默認 1
            codes.append(code)
    conn.close()
    print(f"已生成 {n} 枚單用邀請碼" + (f"（備注：{note}）" if note else "") + "：")
    for c in codes:
        print("  " + c)


if __name__ == "__main__":
    main()
