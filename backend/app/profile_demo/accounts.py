from dataclasses import dataclass
from hashlib import scrypt, sha256
from secrets import compare_digest, token_bytes, token_urlsafe
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException, Response
from pydantic import Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database
from app.profile_demo.models import Shape


COOKIE_NAME = "eduploit_demo_session"
COOKIE_PATH = "/api/profile-demo"
LOGIN_DURATION = 8 * 60 * 60
REMEMBERED_LOGIN_DURATION = 3 * 24 * 60 * 60
router = APIRouter(tags=["demo-account"])


class Credentials(Shape):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=32, pattern=r"^[\p{L}\p{N}_.-]+$")]
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(Credentials):
    remember_login: bool = Field(default=False, strict=True)


@dataclass(frozen=True)
class Account:
    id: UUID
    username: str


LoginToken = Annotated[str | None, Cookie(alias=COOKIE_NAME)]


def current_account(token: LoginToken = None) -> Account | None:
    if not token:
        return None
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT u.id, u.display_name
            FROM auth_sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = :token AND s.revoked_at IS NULL
                AND s.expires_at > now() AND u.status = 'active'
        """), {"token": token_hash(token)}).one_or_none()
    return Account(row.id, row.display_name) if row else None


def require_account(token: LoginToken = None) -> Account:
    account = current_account(token)
    if account is None:
        raise HTTPException(401, "请登录后继续。")
    return account


def encode_password(password: str, salt: bytes) -> str:
    digest = scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt-v1${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    scheme, _, payload = encoded.partition("$")
    salt, _, _ = payload.partition("$")
    if scheme != "scrypt-v1" or len(salt) != 32:
        return False
    try:
        parsed_salt = bytes.fromhex(salt)
    except ValueError:
        return False
    return compare_digest(encode_password(password, parsed_salt), encoded)


def token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def revoke_session(connection: Connection, token: str) -> None:
    connection.execute(text("""
        UPDATE auth_sessions SET revoked_at = now()
        WHERE token_hash = :token AND revoked_at IS NULL AND expires_at > now()
    """), {"token": token_hash(token)})


@router.post("/register", status_code=204)
def register(credentials: Credentials) -> None:
    password_hash = encode_password(credentials.password, token_bytes(16))
    with database.get_engine().begin() as connection:
        created = connection.scalar(text("""
            INSERT INTO users (username_key, display_name, password_hash)
            VALUES (:key, :username, :password_hash)
            ON CONFLICT (username_key) DO NOTHING
            RETURNING id
        """), {"key": credentials.username.casefold(), "username": credentials.username, "password_hash": password_hash})
    if created is None:
        raise HTTPException(409, "该用户名已注册，请登录。")


@router.post("/login", status_code=204)
def login(credentials: LoginRequest, response: Response, token: LoginToken = None) -> None:
    with database.get_engine().connect() as connection:
        user = connection.execute(text("""
            SELECT id, password_hash FROM users WHERE username_key = :key AND status = 'active'
        """), {"key": credentials.username.casefold()}).one_or_none()
    if user is None or not verify_password(credentials.password, user.password_hash):
        raise HTTPException(401, "用户名或密码错误。")

    login_token = token_urlsafe(32)
    duration = REMEMBERED_LOGIN_DURATION if credentials.remember_login else LOGIN_DURATION
    with database.get_engine().begin() as connection:
        if token:
            revoke_session(connection, token)
        session_id = connection.scalar(text("""
            INSERT INTO auth_sessions (user_id, token_hash, expires_at)
            SELECT id, :token, now() + :duration * interval '1 second'
            FROM users WHERE id = :id AND status = 'active' AND password_hash = :password_hash
            RETURNING id
        """), {"id": user.id, "password_hash": user.password_hash, "token": token_hash(login_token), "duration": duration})
        if session_id is None:
            raise HTTPException(401, "用户名或密码错误。")
    response.set_cookie(COOKIE_NAME, login_token, max_age=duration, httponly=True, samesite="strict", path=COOKIE_PATH)


@router.post("/logout", status_code=204)
def logout(response: Response, token: LoginToken = None) -> None:
    if token:
        with database.get_engine().begin() as connection:
            revoke_session(connection, token)
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH, httponly=True, samesite="strict")
