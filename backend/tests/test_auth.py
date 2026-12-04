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

    assert client.get("/api/v1/scanner").status_code == 401  # data needs a session
    assert client.get("/api/v1/market/summary").status_code == 200  # landing page data is public

    token = sign_in(client).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["name"] == "Ana"
    assert client.get("/api/v1/scanner", headers=headers).status_code == 200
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


def test_admin_only_via_cli(client, db, monkeypatch):
    from app import admin as admin_cli
    from app.models import Admin

    client.post("/api/v1/auth/register", json={"email": "ana@example.com", "password": PASSWORD, "name": "Ana"})
    headers = {"Authorization": f"Bearer {sign_in(client).json()['token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["is_admin"] is False
    assert client.get("/api/v1/admin/overview", headers=headers).status_code == 403  # normal user
    assert client.get("/api/v1/admin/overview").status_code == 401  # nobody

    monkeypatch.setattr(admin_cli, "init_db", lambda: None)
    monkeypatch.setattr(admin_cli, "get_engine", lambda: db.get_bind())
    assert admin_cli.main(["promote", "--email", "ANA@example.com"]) == 0
    db.expire_all()
    assert db.get(Admin, 1) is not None
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401  # promotion signs out old sessions

    headers = {"Authorization": f"Bearer {sign_in(client).json()['token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["is_admin"] is True
    body = client.get("/api/v1/admin/overview", headers=headers).json()
    assert body["users"][0]["email"] == "ana@example.com" and body["users"][0]["is_admin"] is True
    assert {p["market"] for p in body["pipeline"]} == {"US", "UK", "IN"}
    assert "password" not in str(body)

    assert admin_cli.main(["revoke", "--email", "ana@example.com"]) == 0
    assert client.get("/api/v1/admin/overview", headers=headers).status_code == 401  # revoke signs out too


def test_admin_create_prompts_for_hidden_password(db, monkeypatch, capsys):
    from app import admin as admin_cli

    monkeypatch.setattr(admin_cli, "init_db", lambda: None)
    monkeypatch.setattr(admin_cli, "get_engine", lambda: db.get_bind())
    monkeypatch.setattr(admin_cli.getpass, "getpass", lambda _: PASSWORD)
    assert admin_cli.main(["create", "--email", "root@example.com", "--name", "Root"]) == 0
    assert "Created super admin root@example.com" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="already exists"):
        admin_cli.main(["create", "--email", "root@example.com", "--name", "Root"])
