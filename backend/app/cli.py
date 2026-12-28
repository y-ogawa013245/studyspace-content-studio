"""Admin CLI.  python -m app.cli create-admin <login_id>   (password is read from a prompt or ADMIN_PASSWORD)"""
import argparse
import getpass
import os
import sys

from sqlalchemy import select

from app.core import security
from app.core.db import session_scope
from app.models.tables import User


def create_admin(login_id: str) -> int:
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password (12+ chars): ")
    if len(password) < 12:
        print("password must be at least 12 characters", file=sys.stderr)
        return 1
    with session_scope() as db:
        user = db.scalar(select(User).where(User.login_id == login_id.lower()))
        if user:
            user.password_hash, user.role, user.is_active = security.hash_password(password), "ADMIN", True
        else:
            db.add(User(login_id=login_id.lower(), password_hash=security.hash_password(password), role="ADMIN"))
    print(f"admin '{login_id.lower()}' is ready")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("create-admin").add_argument("login_id")
    sub.add_parser("maintenance")
    args = parser.parse_args()
    if args.cmd == "create-admin":
        return create_admin(args.login_id)
    from app.worker import maintenance
    print(maintenance.run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
