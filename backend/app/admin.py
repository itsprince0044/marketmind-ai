"""Super-admin accounts, managed only from the server's shell.

There is deliberately no web route that can create or promote an admin: whoever can run this
command already controls the server and its database.

    python -m app.admin create --email you@example.com --name "Your Name"   # prompts for the password
    python -m app.admin promote --email existing@example.com
    python -m app.admin revoke --email someone@example.com
    python -m app.admin list
"""

import argparse
import getpass
import sys

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import get_engine, init_db
from app.models import Admin, User, UserSession
from app.services.auth import AuthError, register


def _user(session: Session, email: str) -> User:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        sys.exit(f"No account with email {email}")
    return user


def _grant(session: Session, user: User) -> None:
    if session.get(Admin, user.id) is None:
        session.add(Admin(user_id=user.id))
    # sign the account out everywhere so its new rights start from a fresh sign-in
    session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    session.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage MarketMind super-admin accounts (server only)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    create = sub.add_parser("create", help="create a new account with admin rights")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    for cmd in ("promote", "revoke"):
        sub.add_parser(cmd).add_argument("--email", required=True)
    sub.add_parser("list")
    args = parser.parse_args(argv)

    init_db()
    with Session(get_engine()) as session:
        if args.cmd == "create":
            password = getpass.getpass("Password (min 10 characters, hidden): ")
            if password != getpass.getpass("Repeat password: "):
                sys.exit("Passwords don't match")
            try:
                user = register(session, args.email, password, args.name)
            except AuthError as exc:
                sys.exit(str(exc))
            _grant(session, user)
            print(f"Created super admin {user.email}")
        elif args.cmd == "promote":
            user = _user(session, args.email)
            _grant(session, user)
            print(f"{user.email} is now a super admin")
        elif args.cmd == "revoke":
            user = _user(session, args.email)
            session.execute(delete(Admin).where(Admin.user_id == user.id))
            session.execute(delete(UserSession).where(UserSession.user_id == user.id))
            session.commit()
            print(f"{user.email} is no longer an admin")
        else:
            rows = session.execute(select(User.email, Admin.granted_at).join(Admin, Admin.user_id == User.id)
                                   .order_by(Admin.granted_at)).all()
            print("\n".join(f"{e}  (since {g:%Y-%m-%d})" for e, g in rows) or "No admins")
    return 0


if __name__ == "__main__":
    sys.exit(main())
