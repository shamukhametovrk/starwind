import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import auth


def client(tmp_path):
    class Settings:
        database_url = str(tmp_path / "auth.sqlite")
        initial_password = "initial correct horse"
        cookie_secure = False
        cookie_name = "gaze_session"
        cookie_path = "/api/v1"

    auth.init_auth_db(Settings())
    app = FastAPI()
    app.add_exception_handler(auth.AuthError, auth.auth_error_handler)
    app.include_router(auth.router, prefix="/api/v1")
    return TestClient(app)


def test_login_session_and_revoke(tmp_path):
    c = client(tmp_path)
    collector_id = str(uuid.uuid4())
    response = c.post("/api/v1/auth/sessions", json={"password": "initial correct horse", "client_type": "android", "collector_id": collector_id})
    assert response.status_code == 201
    token = response.json()["session_token"]
    assert "token_hash" not in response.text
    headers = {"Authorization": f"Bearer {token}"}
    listed = c.get("/api/v1/auth/sessions", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["items"][0]["collector_id"] == collector_id
    assert "token" not in listed.text
    assert c.delete("/api/v1/auth/sessions/current", headers=headers).status_code == 204
    assert c.get("/api/v1/auth/sessions", headers=headers).status_code == 401


def test_password_validation_and_change(tmp_path):
    c = client(tmp_path)
    login = c.post("/api/v1/auth/sessions", json={"password": "initial correct horse", "client_type": "web"})
    assert login.status_code == 201
    assert "gaze_session" in login.cookies
    assert "session_token" not in login.json()
    renewed = c.get("/api/v1/auth/sessions")
    assert renewed.status_code == 200
    assert "Max-Age=7776000" in renewed.headers.get("set-cookie", "")
    bad = c.post("/api/v1/auth/password/validate", json={"current_password": "wrong", "new_password": "valid new password"})
    assert bad.status_code == 401
    ok = c.post("/api/v1/auth/password/validate", json={"current_password": "initial correct horse", "new_password": "new valid password"})
    assert ok.status_code == 204
    changed = c.put("/api/v1/auth/password", json={"current_password": "initial correct horse", "new_password": "new valid password", "revoke_all_sessions": True})
    assert changed.status_code == 204
    assert "Max-Age=0" in changed.headers.get("set-cookie", "")
    assert c.post("/api/v1/auth/sessions", json={"password": "new valid password", "client_type": "web"}).status_code == 201


def test_bad_password_and_policy(tmp_path):
    c = client(tmp_path)
    assert c.post("/api/v1/auth/sessions", json={"password": "wrong password here", "client_type": "web"}).status_code == 401
    c.post("/api/v1/auth/sessions", json={"password": "initial correct horse", "client_type": "web"})
    response = c.post("/api/v1/auth/password/validate", json={"current_password": "initial correct horse", "new_password": "short"})
    assert response.status_code == 422
