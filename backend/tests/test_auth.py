import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import get_session
from app.main import app
from app.services import auth

PASSWORD = "correct horse battery"  # test-only credential


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)
    monkeypatch.setattr(auth, "_failures", auth.defaultdict(auth.deque))
    app.dependency_overrides[get_session] = lambda: db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def sign_in(client, password=PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": "Ana@Example.com", "password": password})


def test_register_login_use_logout(client):
    r = client.post("/api/v1/auth/register", json={"email": " ana@example.com", "password": PASSWORD, "name": "Ana"})
    assert r.status_code == 201 and r.json()["email"] == "ana@example.com" and "password" not in str(r.json())
    assert client.post("/api/v1/auth/register", json={"email": "ANA@example.com", "password": PASSWORD,
                                                      "name": "Ana"}).status_code == 409

    assert client.get("/api/v1/predictions").status_code == 401  # data needs a session
    assert client.get("/api/v1/market/status").status_code == 200  # landing page data is public

    token = sign_in(client).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["name"] == "Ana"
    assert client.get("/api/v1/predictions", headers=headers).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401  # token is dead


def test_bad_input_and_password_throttle(client):
    assert client.post("/api/v1/auth/register", json={"email": "nope", "password": PASSWORD, "name": "A"}).status_code == 400
    assert client.post("/api/v1/auth/register", json={"email": "a@b.co", "password": "short", "name": "A"}).status_code == 400
    client.post("/api/v1/auth/register", json={"email": "ana@example.com", "password": PASSWORD, "name": "Ana"})
    assert sign_in(client, "wrong password!").status_code == 401
    for _ in range(auth.MAX_FAILURES - 1):
        sign_in(client, "wrong password!")
    assert sign_in(client).status_code == 429  # locked even with the right password


def test_password_hash_is_salted():
    a, b = auth.hash_password(PASSWORD), auth.hash_password(PASSWORD)
    assert a != b and auth.check_password(PASSWORD, a) and not auth.check_password("other", a)


SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"  # test-only authenticator key


def now_code(step_offset=0):
    from datetime import datetime, timezone
    return auth.totp(SECRET, int(datetime.now(timezone.utc).timestamp()) // 30 + step_offset)


@pytest.fixture
def admin_cli(db, monkeypatch):
    """The CLI against the test database, with a fixed authenticator key and a phone that types the right code."""
    from app import admin as cli

    monkeypatch.setattr(cli, "init_db", lambda: None)
    monkeypatch.setattr(cli, "get_engine", lambda: db.get_bind())
    monkeypatch.setattr(cli, "new_totp_secret", lambda: SECRET)
    monkeypatch.setattr("builtins.input", lambda _: now_code())
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: PASSWORD)
    return cli


def test_totp_matches_rfc_6238():
    import base64
    from datetime import datetime, timezone
    key = base64.b32encode(b"12345678901234567890").decode()
    assert auth.totp(key, 59 // 30) == "287082"  # RFC 6238 appendix B, last 6 digits of 94287082
    at = datetime.fromtimestamp(59, timezone.utc)
    assert auth.verify_totp(key, "287 082", at) == 1
    assert auth.verify_totp(key, "287082", at, after=1) is None  # a used code can't be replayed
    assert auth.verify_totp(key, "000000", at) is None


def test_admin_only_via_cli(client, db, admin_cli):
    client.post("/api/v1/auth/register", json={"email": "ana@example.com", "password": PASSWORD, "name": "Ana"})
    headers = {"Authorization": f"Bearer {sign_in(client).json()['token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["is_admin"] is False
    assert client.get("/api/v1/admin/overview", headers=headers).status_code == 403  # normal user
    assert client.get("/api/v1/admin/overview").status_code == 401  # nobody

    assert admin_cli.main(["promote", "--email", "ANA@example.com"]) == 0
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401  # promotion signs out old sessions

    first = sign_in(client).json()
    assert first == {"code_required": True, "challenge": first["challenge"]}  # password alone isn't enough
    r = client.post("/api/v1/auth/login/code", json={"challenge": first["challenge"], "code": now_code(1)})
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["is_admin"] is True
    body = client.get("/api/v1/admin/overview", headers=headers).json()
    assert body["users"][0]["email"] == "ana@example.com" and body["users"][0]["role"] == "admin"
    assert {p["market"] for p in body["pipeline"]} == {"US", "UK", "IN"}
    assert "password" not in str(body) and SECRET not in str(body)

    assert admin_cli.main(["revoke", "--email", "ana@example.com"]) == 0
    assert client.get("/api/v1/admin/overview", headers=headers).status_code == 401  # revoke signs out too
    assert "token" in sign_in(client).json()  # back to a normal one-step account


def test_code_step_rejects_wrong_reused_and_expired(client, admin_cli, monkeypatch):
    assert admin_cli.main(["create", "--email", "ana@example.com", "--name", "Ana"]) == 0
    challenge = sign_in(client).json()["challenge"]
    code = lambda c, ch=None: client.post("/api/v1/auth/login/code", json={"challenge": ch or challenge, "code": c})

    assert code("000000").status_code == 401
    assert code(now_code(), "not-a-real-challenge").json()["detail"].startswith("That sign-in expired")
    # the code used at enrolment (current step) is spent; only a later step works
    assert code(now_code()).status_code == 401
    assert code(now_code(1)).status_code == 200
    assert code(now_code(1)).status_code == 401  # a challenge works once

    # wrong codes count toward the same lockout as wrong passwords, and new challenges don't reset it
    for _ in range(auth.MAX_FAILURES):  # the success above cleared earlier failures
        r = code("000000", sign_in(client).json()["challenge"])
    assert r.status_code == 401
    assert sign_in(client).status_code == 429


def test_admin_needs_authenticator_to_count(client, db, admin_cli, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "000000")  # phone never gives a valid code
    with pytest.raises(SystemExit, match="no admin rights were given"):
        admin_cli.main(["create", "--email", "ana@example.com", "--name", "Ana"])
    r = sign_in(client).json()
    assert "token" in r  # account exists, but as a normal user
    assert client.get("/api/v1/admin/overview", headers={"Authorization": f"Bearer {r['token']}"}).status_code == 403


def test_admin_create_prompts_for_hidden_password(admin_cli, capsys):
    assert admin_cli.main(["create", "--email", "root@example.com", "--name", "Root"]) == 0
    out = capsys.readouterr().out
    assert "Created admin (2-step) root@example.com" in out and "JBSW Y3DP" in out
    with pytest.raises(SystemExit, match="already exists"):
        admin_cli.main(["create", "--email", "root@example.com", "--name", "Root"])


def test_super_admin_signs_in_with_password_only(client, admin_cli, capsys):
    assert admin_cli.main(["create", "--email", "owner@example.com", "--name", "Owner", "--super"]) == 0
    assert "JBSW" not in capsys.readouterr().out  # no authenticator set up
    r = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).json()
    headers = {"Authorization": f"Bearer {r['token']}"}  # straight to a session, no code step
    me = client.get("/api/v1/auth/me", headers=headers).json()
    assert me["is_admin"] is True and me["role"] == "super_admin"
    assert client.get("/api/v1/admin/overview", headers=headers).json()["users"][0]["role"] == "super_admin"

    # switching roles: to 2-step admin needs the authenticator, and the password-only session ends
    assert admin_cli.main(["promote", "--email", "owner@example.com"]) == 0
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert "challenge" in client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).json()
    # and back to super admin drops the authenticator again
    assert admin_cli.main(["promote", "--email", "owner@example.com", "--super"]) == 0
    assert "token" in client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).json()
    assert admin_cli.main(["revoke", "--email", "owner@example.com"]) == 0
    r = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).json()
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r['token']}"}).json()["role"] == "user"
