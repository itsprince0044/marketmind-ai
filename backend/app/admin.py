"""Admin accounts, managed only from the server's shell.

There is deliberately no web route that can create or promote an admin: whoever can run this
command already controls the server and its database.

Two roles, both with full access including the /admin page:
  super admin  signs in with the password only (the owner's easy-access account)
  admin        signs in with password + 6-digit authenticator code

    python -m app.admin create --email you@example.com --name "You" --super    # super admin; prompts for password
    python -m app.admin create --email them@example.com --name "Them"          # admin; also pairs an authenticator
    python -m app.admin promote --email existing@example.com [--super]         # change an existing account's role
    python -m app.admin reset-2fa --email them@example.com   # admin lost their phone: pair a new authenticator
    python -m app.admin revoke --email someone@example.com   # back to a normal user
    python -m app.admin list
"""

import argparse
import getpass
import sys
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import get_engine, init_db
from app.models import Admin, AdminTotp, SuperAdmin, User, UserSession
from app.services.auth import AuthError, new_totp_secret, register, verify_totp


ROLE = {True: "super admin (password only)", False: "admin (2-step)"}


def _user(session: Session, email: str) -> User:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        sys.exit(f"No account with email {email}")
    return user


def _enrol(session: Session, user: User) -> tuple[str, int]:
    """Pair an authenticator app; nothing is saved until the app's first code checks out."""
    secret = new_totp_secret()
    print("\nSet up the second sign-in step on your phone:")
    print("  1. Open your authenticator app and choose Add account > Enter a setup key (not the QR option).")
    print(f"  2. Account: MarketMind ({user.email})")
    print(f"     Key:     {' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))}")
    print("     Type:    Time based\n")
    print("  Keep this key private: anyone with it can make your codes.\n")
    for _ in range(3):
        step = verify_totp(secret, input("Enter the 6-digit code the app shows now: "), datetime.now(timezone.utc))
        if step is not None:
            return secret, step
        print("That code doesn't match. Wait for the next one and try again.")
    session.rollback()
    sys.exit("Authenticator not set up, so no admin rights were given. Check the phone's clock, then run "
             f"`python -m app.admin promote --email {user.email}`.")


def _clear_roles(session: Session, user: User) -> None:
    for table in (SuperAdmin, Admin, AdminTotp):
        session.execute(delete(table).where(table.user_id == user.id))
    # sign the account out everywhere so its new role starts from a fresh sign-in
    session.execute(delete(UserSession).where(UserSession.user_id == user.id))


def _grant(session: Session, user: User, super_admin: bool) -> None:
    if super_admin:
        _clear_roles(session, user)
        session.add(SuperAdmin(user_id=user.id))
    else:
        secret, step = _enrol(session, user)  # exits without changing anything if the authenticator isn't confirmed
        _clear_roles(session, user)
        session.add_all([Admin(user_id=user.id), AdminTotp(user_id=user.id, secret=secret, last_step=step)])
    session.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage MarketMind admin accounts (server only)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    create = sub.add_parser("create", help="create a new account with admin rights")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    for cmd in ("promote", "reset-2fa", "revoke"):
        sub.add_parser(cmd).add_argument("--email", required=True)
    for cmd in ("create", "promote"):
        sub.choices[cmd].add_argument("--super", action="store_true", help="super admin: password only, no authenticator")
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
            _grant(session, user, args.super)
            print(f"Created {ROLE[args.super]} {user.email}")
        elif args.cmd == "promote":
            user = _user(session, args.email)
            _grant(session, user, args.super)
            print(f"{user.email} is now a {ROLE[args.super]}")
        elif args.cmd == "reset-2fa":
            user = _user(session, args.email)
            if session.get(Admin, user.id) is None:
                sys.exit(f"{user.email} is not a 2-step admin (super admins have no authenticator)")
            _grant(session, user, super_admin=False)  # new key replaces the old one; the old phone's codes stop working
            print(f"New authenticator set up for {user.email}")
        elif args.cmd == "revoke":
            user = _user(session, args.email)
            _clear_roles(session, user)
            session.commit()
            print(f"{user.email} is now a normal user")
        else:
            rows = [(e, ROLE[True], g) for e, g in session.execute(
                select(User.email, SuperAdmin.granted_at).join(SuperAdmin, SuperAdmin.user_id == User.id))]
            rows += [(e, ROLE[False], g) for e, g in session.execute(
                select(User.email, Admin.granted_at).join(Admin, Admin.user_id == User.id))]
            print("\n".join(f"{e}  {r}  (since {g:%Y-%m-%d})" for e, r, g in sorted(rows, key=lambda r: r[2]))
                  or "No admins")
    return 0


if __name__ == "__main__":
    sys.exit(main())
