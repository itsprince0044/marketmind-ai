"""Accounts and sessions.

Passwords: salted scrypt (stdlib). Sessions: a random 256-bit token handed to the browser once; only its SHA-256
is stored. Failed sign-ins are throttled per email to slow password guessing.
"""

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Admin, User, UserSession

SESSION_DAYS = 30
MIN_PASSWORD = 10
SCRYPT = {"n": 2**14, "r": 8, "p": 1}
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
MAX_FAILURES, FAILURE_WINDOW = 5, 15 * 60  # per email: 5 wrong passwords in 15 minutes locks it for the rest

# shortcut: in-process throttle; move to the database or Redis before running several API processes
_failures: dict[str, deque] = defaultdict(deque)
_failures_lock = threading.Lock()


class AuthError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=64, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), dklen=64, n=int(n), r=int(r), p=int(p))
    return hmac.compare_digest(got.hex(), digest)


_DUMMY_HASH = hash_password(secrets.token_hex(16))  # unknown emails cost the same time as wrong passwords


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def register(session: Session, email: str, password: str, name: str) -> User:
    email, name = email.strip().lower(), name.strip()
    if not EMAIL.match(email):
        raise AuthError("Enter a valid email address")
    if not 1 <= len(name) <= 100:
        raise AuthError("Enter your name")
    if len(password) < MIN_PASSWORD or len(password) > 200:
        raise AuthError(f"Use a password of at least {MIN_PASSWORD} characters")
    user = User(email=email, name=name, password_hash=hash_password(password))
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise AuthError("An account with this email already exists", 409)
    return user


def _throttled(email: str, now: float) -> bool:
    with _failures_lock:
        q = _failures[email]
        while q and now - q[0] > FAILURE_WINDOW:
            q.popleft()
        return len(q) >= MAX_FAILURES


def _record_failure(email: str, now: float) -> None:
    with _failures_lock:
        _failures[email].append(now)


def login(session: Session, email: str, password: str, now: datetime) -> tuple[str, User, datetime]:
    """Returns (token, user, expires_at). The token is shown once; only its hash is stored."""
    email, clock = email.strip().lower(), time.monotonic()
    if _throttled(email, clock):
        raise AuthError("Too many failed sign-ins for this email. Try again in 15 minutes.", 429)
    user = session.scalar(select(User).where(User.email == email))
    ok = check_password(password, user.password_hash if user else _DUMMY_HASH)
    if not (user and ok):
        _record_failure(email, clock)
        raise AuthError("Email or password is incorrect", 401)
    with _failures_lock:
        _failures.pop(email, None)
    token, expires = secrets.token_urlsafe(32), now + timedelta(days=SESSION_DAYS)
    session.execute(delete(UserSession).where(UserSession.expires_at < now))  # tidy expired sessions
    session.add(UserSession(token_hash=_token_hash(token), user_id=user.id, created_at=now, expires_at=expires))
    session.commit()
    return token, user, expires


def user_for_token(session: Session, token: str | None, now: datetime) -> User | None:
    if not token:
        return None
    row = session.get(UserSession, _token_hash(token))
    if row is None or row.expires_at <= now:
        return None
    return session.get(User, row.user_id)


def logout(session: Session, token: str) -> None:
    session.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
    session.commit()


def is_admin(session: Session, user: User) -> bool:
    return session.get(Admin, user.id) is not None
