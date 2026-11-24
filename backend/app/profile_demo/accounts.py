import asyncio
from dataclasses import dataclass, field
from hashlib import scrypt
from secrets import compare_digest, token_bytes, token_urlsafe
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException, Response
from pydantic import Field, StringConstraints

from app.profile_demo.assessment import PlanStep, ScoredEvidence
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


@dataclass
class Account:
    username: str
    salt: bytes
    password_hash: bytes
    interview_id: UUID | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    evidence: list[ScoredEvidence] = field(default_factory=list)
    plan_steps: list[PlanStep] = field(default_factory=list)
    practice_answers: dict[str, int] = field(default_factory=dict)


accounts: dict[str, Account] = {}
logins: dict[str, tuple[Account, float]] = {}
LoginToken = Annotated[str | None, Cookie(alias=COOKIE_NAME)]


def current_account(token: LoginToken = None) -> Account | None:
    login = logins.get(token) if token else None
    if login is None:
        return None
    account, expires_at = login
    if expires_at <= monotonic():
        logins.pop(token, None)
        return None
    return account


def require_account(token: LoginToken = None) -> Account:
    account = current_account(token)
    if account is None:
        raise HTTPException(401, "请登录后继续。")
    return account


async def hash_password(password: str, salt: bytes) -> bytes:
    return await asyncio.to_thread(scrypt, password.encode(), salt=salt, n=2**14, r=8, p=1)


@router.post("/register", status_code=204)
async def register(credentials: Credentials) -> None:
    key = credentials.username.casefold()
    if key in accounts:
        raise HTTPException(409, "该用户名已注册，请登录。")
    salt = token_bytes(16)
    password_hash = await hash_password(credentials.password, salt)
    if key in accounts:
        raise HTTPException(409, "该用户名已注册，请登录。")
    accounts[key] = Account(credentials.username, salt, password_hash)


@router.post("/login", status_code=204)
async def login(credentials: LoginRequest, response: Response, token: LoginToken = None) -> None:
    account = accounts.get(credentials.username.casefold())
    if account is None or not compare_digest(await hash_password(credentials.password, account.salt), account.password_hash):
        raise HTTPException(401, "用户名或密码错误。")
    if token:
        logins.pop(token, None)
    login_token = token_urlsafe(32)
    duration = REMEMBERED_LOGIN_DURATION if credentials.remember_login else LOGIN_DURATION
    logins[login_token] = (account, monotonic() + duration)
    response.set_cookie(COOKIE_NAME, login_token, max_age=duration, httponly=True, samesite="strict", path=COOKIE_PATH)


@router.post("/logout", status_code=204)
async def logout(response: Response, token: LoginToken = None) -> None:
    if token:
        logins.pop(token, None)
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH, httponly=True, samesite="strict")
