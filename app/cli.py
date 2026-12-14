"""Admin command line: `python -m app.cli <command>`.

  create-user NAME [--admin]   create an account (prompts for the password)
  set-password NAME            reset a password (prompts)
  make-admin NAME              grant admin rights
  list-users                   show accounts
  registration on|off          open or close sign-ups
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import func, select

from . import security
from .db import Progress, SessionLocal, User, init_db, set_setting
from .kosync import KosyncError, create_user


def _password() -> str:
    pw = getpass.getpass("Password: ")
    if not pw or pw != getpass.getpass("Repeat: "):
        sys.exit("Passwords empty or don't match.")
    return pw


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-user")
    c.add_argument("username")
    c.add_argument("--admin", action="store_true")
    sub.add_parser("set-password").add_argument("username")
    sub.add_parser("make-admin").add_argument("username")
    sub.add_parser("list-users")
    sub.add_parser("registration").add_argument("state", choices=["on", "off"])
    args = p.parse_args(argv)

    init_db()
    with SessionLocal() as db:
        if args.cmd == "create-user":
            try:
                create_user(db, args.username, security.md5_hex(_password()), is_admin=args.admin)
            except KosyncError:
                sys.exit("That username exists.")
            print(f"Created {args.username}.")
        elif args.cmd in {"set-password", "make-admin"}:
            user = db.scalar(select(User).where(User.username == args.username))
            if user is None:
                sys.exit("No such user.")
            if args.cmd == "set-password":
                user.key_hash = security.hash_key(security.md5_hex(_password()))
            else:
                user.is_admin = True
            db.commit()
            print("Done.")
        elif args.cmd == "list-users":
            counts = dict(db.execute(select(Progress.user_id, func.count()).group_by(Progress.user_id)).all())
            for u in db.scalars(select(User).order_by(User.id)):
                print(f"{u.username:30} {'admin' if u.is_admin else '':6} {counts.get(u.id, 0)} books")
        elif args.cmd == "registration":
            set_setting(db, "open_registration", "1" if args.state == "on" else "0")
            print(f"Registration {args.state}.")


if __name__ == "__main__":
    main()
