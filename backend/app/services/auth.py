"""Accounts and sessions.

Passwords: salted scrypt (stdlib). Sessions: a random 256-bit token handed to the browser once; only its SHA-256
is stored. Failed sign-ins are throttled per email to slow password guessing.
"""

import base64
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

from app.models import Admin, AdminTotp, SuperAdmin, User, UserSession

SESSION_DAYS = 30
MIN_PASSWORD = 10
SCRYPT = {"n": 2**14, "r": 8, "p": 1}
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
MAX_FAILURES, FAILURE_WINDOW = 5, 15 * 60  # per email: 5 wrong passwords in 15 minutes locks it for the rest

TOTP_STEP, TOTP_DIGITS, CHALLENGE_SECONDS, CHALLENGE_TRIES = 30, 6, 300, 5

# shortcut: in-process throttle and code challenges; move to the database or Redis before running several API processes
_failures: dict[str, deque] = defaultdict(deque)
_failures_lock = threading.Lock()
_challenges: dict[str, tuple[int, float, int]] = {}  # sha256(challenge) -> (user_id, expires, tries left)


class CodeRequired(Exception):
    """Password was right; the account also needs an authenticator code (see login_code)."""

    def __init__(self, challenge: str):
        super().__init__("authenticator code required")
        self.challenge = challenge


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
    if session.get(AdminTotp, user.id) is not None:
        # failures are only cleared after the code too, so new challenges can't reset the guess limit
        challenge = secrets.token_urlsafe(32)
        with _failures_lock:
            _challenges[_token_hash(challenge)] = (user.id, clock + CHALLENGE_SECONDS, CHALLENGE_TRIES)
        raise CodeRequired(challenge)
    with _failures_lock:
        _failures.pop(email, None)
    return _new_session(session, user, now)


def login_code(session: Session, challenge: str, code: str, now: datetime) -> tuple[str, User, datetime]:
    """Second step for accounts with an authenticator: swaps a password-checked challenge + code for a session."""
    key, clock = _token_hash(challenge), time.monotonic()
    with _failures_lock:
        user_id, expires, tries = _challenges.get(key, (0, 0.0, 0))
        if expires < clock or tries < 1:
            _challenges.pop(key, None)
            raise AuthError("That sign-in expired. Enter your email and password again.", 401)
        _challenges[key] = (user_id, expires, tries - 1)
    user, totp = session.get(User, user_id), session.get(AdminTotp, user_id)
    if user is None or totp is None or _throttled(user.email, clock):
        raise AuthError("Too many failed sign-ins for this email. Try again in 15 minutes.", 429)
    step = verify_totp(totp.secret, code, now, after=totp.last_step)
    if step is None:
        _record_failure(user.email, clock)
        raise AuthError("That code isn't right. Use the current 6-digit code from your authenticator app.", 401)
    with _failures_lock:
        _challenges.pop(key, None)
        _failures.pop(user.email, None)
    totp.last_step = step
    return _new_session(session, user, now)


def _new_session(session: Session, user: User, now: datetime) -> tuple[str, User, datetime]:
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


def admin_role(session: Session, user: User) -> str | None:
    """"super_admin" (password only), "admin" (only counts with an authenticator, so always two steps), or None."""
    if session.get(SuperAdmin, user.id) is not None:
        return "super_admin"
    if session.get(Admin, user.id) is not None and session.get(AdminTotp, user.id) is not None:
        return "admin"
    return None


def is_admin(session: Session, user: User) -> bool:
    return admin_role(session, user) is not None


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp(secret: str, step: int) -> str:
    """RFC 6238 code (HMAC-SHA1, 6 digits) for one 30-second step: what authenticator apps show."""
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return str((int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF) % 10**TOTP_DIGITS).zfill(TOTP_DIGITS)


def verify_totp(secret: str, code: str, now: datetime, after: int = 0) -> int | None:
    """The matching step (allowing one step of clock drift either way), or None. Steps <= `after` were used."""
    code = code.replace(" ", "")
    current = int(now.timestamp()) // TOTP_STEP
    for step in (current - 1, current, current + 1):
        if step > after and hmac.compare_digest(totp(secret, step), code):
            return step
    return None
