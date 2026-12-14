"""Tests that talk to the server the way KOReader's kosync plugin does."""
import hashlib
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ.pop("DATABASE_URL", None)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

ACCEPT = {"accept": "application/vnd.koreader.v1+json"}
client = TestClient(app)


def key(pw: str) -> str:
    return hashlib.md5(pw.encode()).hexdigest()


def auth(user: str, pw: str) -> dict:
    return {**ACCEPT, "x-auth-user": user, "x-auth-key": key(pw)}


DOC = "0b3c5e3a7f0a4b1c9d8e7f6a5b4c3d2e"


def test_healthcheck():
    r = client.get("/healthcheck", headers=ACCEPT)
    assert r.status_code == 200 and r.json() == {"state": "OK"}


def test_register_auth_and_duplicate():
    r = client.post("/users/create", json={"username": "alice", "password": key("pw")}, headers=ACCEPT)
    assert r.status_code == 201 and r.json() == {"username": "alice"}
    r = client.post("/users/create", json={"username": "alice", "password": key("pw")}, headers=ACCEPT)
    assert r.status_code == 402 and r.json()["code"] == 2002
    assert client.get("/users/auth", headers=auth("alice", "pw")).json() == {"authorized": "OK"}
    r = client.get("/users/auth", headers=auth("alice", "wrong"))
    assert r.status_code == 401 and r.json()["code"] == 2001
    r = client.get("/users/auth", headers=ACCEPT)
    assert r.status_code == 401


def test_register_validation():
    r = client.post("/users/create", json={"username": "a:b", "password": "x"}, headers=ACCEPT)
    assert r.status_code == 403 and r.json()["code"] == 2003
    r = client.post("/users/create", json={"username": "bob"}, headers=ACCEPT)
    assert r.status_code == 403
    r = client.post("/users/create", content=b"not json", headers=ACCEPT)
    assert r.status_code == 403


def test_progress_roundtrip():
    h = auth("alice", "pw")
    assert client.get(f"/syncs/progress/{DOC}", headers=h).json() == {}
    body = {
        "document": DOC,
        "progress": "/body/DocFragment[12]/body/p[3]/text().0",
        "percentage": 0.4213,
        "device": "Kobo Libra 2",
        "device_id": "ABCDEF",
        "metadata": {"title": "Dune", "authors": "Frank Herbert", "filename": "dune.epub"},
    }
    r = client.put("/syncs/progress", json=body, headers=h)
    assert r.status_code == 200
    out = r.json()
    assert out["document"] == DOC and isinstance(out["timestamp"], int)
    got = client.get(f"/syncs/progress/{DOC}", headers=h).json()
    assert got == {
        "document": DOC,
        "progress": body["progress"],
        "percentage": 0.4213,
        "device": "Kobo Libra 2",
        "device_id": "ABCDEF",
        "timestamp": out["timestamp"],
    }


def test_progress_validation():
    h = auth("alice", "pw")
    r = client.put("/syncs/progress", json={"document": "", "progress": "1", "percentage": 0.1, "device": "x"}, headers=h)
    assert r.status_code == 403 and r.json()["code"] == 2004
    r = client.put("/syncs/progress", json={"document": "a-b", "progress": "1", "percentage": 0.1, "device": "x"}, headers=h)
    assert r.json()["code"] == 2007
    r = client.put("/syncs/progress", json={"document": "abc", "progress": "1", "device": "x"}, headers=h)
    assert r.json()["code"] == 2003
    # Numeric strings are accepted like Lua tonumber().
    r = client.put("/syncs/progress", json={"document": "abc", "progress": 5, "percentage": "0.5", "device": "x"}, headers=h)
    assert r.status_code == 200
    r = client.put("/syncs/progress", json={"document": "abc", "progress": "1", "percentage": 0.1, "device": "x"}, headers=auth("alice", "bad"))
    assert r.status_code == 401


def test_users_are_isolated():
    client.post("/users/create", json={"username": "bob", "password": key("pw2")})
    assert client.get(f"/syncs/progress/{DOC}", headers=auth("bob", "pw2")).json() == {}


def test_password_change_and_delete():
    client.post("/users/create", json={"username": "carol", "password": key("old")})
    r = client.put("/users/password", json={"password": key("new")}, headers=auth("carol", "old"))
    assert r.json() == {"updated": True}
    assert client.get("/users/auth", headers=auth("carol", "old")).status_code == 401
    assert client.get("/users/auth", headers=auth("carol", "new")).status_code == 200
    assert client.delete("/users/me", headers=auth("carol", "new")).json() == {"deleted": True}
    r = client.delete("/users/me", headers=auth("carol", "new"))
    assert r.status_code == 404 and r.json()["code"] == 2006


# ------------------------------------------------------------------ dashboard API

CSRF = {"x-requested-with": "dogear"}


def test_dashboard_flow():
    web = TestClient(app)
    assert web.post("/api/login", json={"username": "alice", "password": "pw"}).status_code == 403  # no CSRF header
    assert web.post("/api/login", json={"username": "alice", "password": "nope"}, headers=CSRF).status_code == 401
    r = web.post("/api/login", json={"username": "alice", "password": "pw"}, headers=CSRF)
    assert r.status_code == 200 and r.json()["is_admin"] is True  # first user
    books = web.get("/api/books").json()
    dune = next(b for b in books if b["document"] == DOC)
    assert dune["name"] == "Dune" and dune["authors"] == "Frank Herbert"
    r = web.patch(f"/api/books/{DOC}", json={"label": "Dune (re-read)", "finished": True}, headers=CSRF)
    assert r.json()["name"] == "Dune (re-read)" and r.json()["finished_at"]
    detail = web.get(f"/api/books/{DOC}").json()
    assert len(detail["history"]) == 1
    stats = web.get("/api/stats").json()
    assert stats["devices"][0]["device"] in {"Kobo Libra 2", "x"}
    exp = web.get("/api/export")
    assert "attachment" in exp.headers["content-disposition"]
    admin = web.get("/api/admin/users").json()
    assert {u["username"] for u in admin["users"]} >= {"alice", "bob"}


def test_registration_toggle():
    web = TestClient(app)
    web.post("/api/login", json={"username": "alice", "password": "pw"}, headers=CSRF)
    web.post("/api/admin/registration", json={"open": False}, headers=CSRF)
    r = client.post("/users/create", json={"username": "dave", "password": key("x")})
    assert r.status_code == 402 and r.json()["code"] == 2005
    web.post("/api/admin/registration", json={"open": True}, headers=CSRF)
    assert client.post("/users/create", json={"username": "dave", "password": key("x")}).status_code == 201


def test_non_admin_blocked_and_session_dies_on_password_change():
    web = TestClient(app)
    web.post("/api/login", json={"username": "bob", "password": "pw2"}, headers=CSRF)
    assert web.get("/api/admin/users").status_code == 403
    # Password changed from KOReader -> dashboard session is invalidated.
    client.put("/users/password", json={"password": key("pw3")}, headers=auth("bob", "pw2"))
    assert web.get("/api/books").status_code == 401
