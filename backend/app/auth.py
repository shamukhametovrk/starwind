"""Password login, session management, and password change endpoints."""
from __future__ import annotations

import os
import time
import uuid
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel
from fastapi.responses import JSONResponse

from .auth_models import AuthStore, hash_password, hash_token, iso_utc, new_session_token, password_is_valid, verify_password

router = APIRouter(prefix="/auth", tags=["Авторизация"])
_store = AuthStore(os.environ.get("GAZE_DATABASE_URL"))
_settings: Any = None
_attempts: dict[str, deque[float]] = defaultdict(deque)
_LIMIT_WINDOW, _LIMIT_MAX = 60.0, 10


def init_auth_db(settings: Any = None) -> None:
    """Initialize auth tables and seed the single owner account once."""
    global _store, _settings
    _settings = settings
    database_url = getattr(settings, "database_url", None) if settings is not None else os.environ.get("GAZE_DATABASE_URL")
    _store = AuthStore(database_url)
    password = getattr(settings, "initial_password", None) if settings is not None else os.environ.get("GAZE_INITIAL_PASSWORD")
    if password is not None and hasattr(password, "get_secret_value"):
        password = password.get_secret_value()
    _store.initialize(password)


def _setting(*names: str, default: Any = None) -> Any:
    for name in names:
        value = getattr(_settings, name, None) if _settings is not None else None
        if value is not None:
            return value
    return default


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message
        self.headers: dict[str, str] = {}


def auth_error_handler(_, exc: AuthError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message}, headers=exc.headers)


def _error(status: int, code: str, message: str | None = None) -> AuthError:
    messages = {
        "invalid_password": "The password is incorrect.",
        "session_invalid": "The session is missing, expired, or revoked.",
        "invalid_current_password": "The current password is incorrect.",
        "password_policy_violation": "The new password must contain 15 to 128 Unicode code points.",
        "validation_error": "The request is invalid.",
        "too_many_requests": "Too many login attempts. Try again later.",
        "session_not_found": "The collector session was not found.",
    }
    return AuthError(status, code, message or messages.get(code, "Authentication request failed."))


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(
        key=_setting("session_cookie_name", "cookie_name", default="gaze_session"),
        path=_setting("session_cookie_path", "cookie_path", default="/api/v1"),
        secure=bool(_setting("cookie_secure", default=False)),
        httponly=True,
        samesite="lax",
    )


class SessionStart(BaseModel):
    password: str
    client_type: str
    collector_id: str | None = None


class PasswordCredentials(BaseModel):
    current_password: str
    new_password: str


class PasswordChange(PasswordCredentials):
    revoke_all_sessions: bool


def get_current_session(request: Request, response: Response, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    token = request.cookies.get(_setting("session_cookie_name", "cookie_name", default="gaze_session"))
    cookie_auth = bool(token)
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    session = _store.authenticate(token, iso_utc()) if token else None
    if session is None:
        if cookie_auth or request.cookies.get(_setting("session_cookie_name", "cookie_name", default="gaze_session")) is not None:
            _clear_cookie(response)
        error = _error(401, "session_invalid")
        error.headers.update(dict(response.headers))
        raise error
    if cookie_auth and session["client_type"] == "web":
        response.set_cookie(
            key=_setting("session_cookie_name", "cookie_name", default="gaze_session"),
            value=token,
            httponly=True,
            secure=bool(_setting("cookie_secure", default=False)),
            samesite="lax",
            path=_setting("session_cookie_path", "cookie_path", default="/api/v1"),
            max_age=90 * 86400,
        )
    return {key: session[key] for key in (
        "session_id", "owner_id", "client_type", "collector_id", "created_at", "last_used_at", "expires_at"
    )}


def _valid_session_start(data: SessionStart) -> bool:
    if data.client_type not in {"web", "android", "browser_extension", "windows_agent"}:
        return False
    if data.client_type == "web":
        return data.collector_id is None
    try:
        uuid.UUID(data.collector_id or "")
        return True
    except ValueError:
        return False


@router.post("/sessions", status_code=201)
def create_session(data: SessionStart, request: Request, response: Response):
    if not _valid_session_start(data) or not 15 <= len(data.password) <= 128:
        raise _error(422, "validation_error")
    ip = request.client.host if request.client else "unknown"
    now_mono = time.monotonic()
    attempts = _attempts[ip]
    while attempts and attempts[0] <= now_mono - _LIMIT_WINDOW:
        attempts.popleft()
    if len(attempts) >= _LIMIT_MAX:
        raise _error(429, "too_many_requests")
    attempts.append(now_mono)
    encoded = _store.password_hash()
    if not encoded or not verify_password(data.password, encoded):
        raise _error(401, "invalid_password")
    session_id, token, now = str(uuid.uuid4()), new_session_token(), iso_utc()
    _store.create_session(session_id, hash_token(token), data.client_type, data.collector_id, now)
    if data.client_type == "web":
        response.set_cookie(
            key=_setting("session_cookie_name", "cookie_name", default="gaze_session"), value=token,
            httponly=True, secure=bool(_setting("cookie_secure", default=False)), samesite="lax",
            path=_setting("session_cookie_path", "cookie_path", default="/api/v1"), max_age=90 * 86400,
        )
        return {"session_id": session_id}
    return {"session_id": session_id, "session_token": token}


@router.get("/sessions")
def list_collector_sessions(session: dict[str, Any] = Depends(get_current_session)):
    with _store.connect() as db:
        rows = db.execute("""SELECT session_id,client_type,collector_id,created_at,last_used_at,expires_at
            FROM auth_sessions WHERE revoked_at IS NULL AND expires_at>? AND client_type<>'web'
            ORDER BY created_at,session_id""", (iso_utc(),)).fetchall()
    return {"items": [dict(row) for row in rows]}


def _revoke(session_id: str) -> None:
    with _store.connect() as db:
        db.execute("UPDATE auth_sessions SET revoked_at=? WHERE session_id=? AND revoked_at IS NULL", (iso_utc(), session_id))


@router.delete("/sessions/current", status_code=204)
def revoke_current_session(response: Response, session: dict[str, Any] = Depends(get_current_session)):
    _revoke(session["session_id"])
    if session["client_type"] == "web":
        _clear_cookie(response)
    return Response(status_code=204, headers=response.headers)


@router.delete("/sessions", status_code=204)
def revoke_all_collector_sessions(session: dict[str, Any] = Depends(get_current_session)):
    with _store.connect() as db:
        db.execute("UPDATE auth_sessions SET revoked_at=? WHERE revoked_at IS NULL AND client_type<>'web'", (iso_utc(),))
    return Response(status_code=204)


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_collector_session(session_id: uuid.UUID, session: dict[str, Any] = Depends(get_current_session)):
    with _store.connect() as db:
        row = db.execute("SELECT client_type,revoked_at,expires_at FROM auth_sessions WHERE session_id=?", (str(session_id),)).fetchone()
        if row is None or row["client_type"] == "web" or row["revoked_at"] is not None or row["expires_at"] <= iso_utc():
            raise _error(404, "session_not_found")
        db.execute("UPDATE auth_sessions SET revoked_at=? WHERE session_id=?", (iso_utc(), str(session_id)))
    return Response(status_code=204)


def _password_checks(credentials: PasswordCredentials, session: dict[str, Any]) -> None:
    encoded = _store.password_hash()
    if not encoded or not verify_password(credentials.current_password, encoded):
        raise _error(401, "invalid_current_password")
    if not password_is_valid(credentials.new_password):
        raise _error(422, "password_policy_violation")


@router.post("/password/validate", status_code=204)
def validate_password(credentials: PasswordCredentials, session: dict[str, Any] = Depends(get_current_session)):
    _password_checks(credentials, session)
    return Response(status_code=204)


@router.put("/password", status_code=204)
def change_password(credentials: PasswordChange, response: Response, session: dict[str, Any] = Depends(get_current_session)):
    _password_checks(credentials, session)
    now = iso_utc()
    with _store.connect() as db:
        db.execute("UPDATE owner_account SET password_hash=?,password_changed_at=? WHERE owner_id=1", (hash_password(credentials.new_password), now))
        if credentials.revoke_all_sessions:
            db.execute("UPDATE auth_sessions SET revoked_at=? WHERE revoked_at IS NULL", (now,))
    if credentials.revoke_all_sessions and session["client_type"] == "web":
        _clear_cookie(response)
    return Response(status_code=204, headers=response.headers)
