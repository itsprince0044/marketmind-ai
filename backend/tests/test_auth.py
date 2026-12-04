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
