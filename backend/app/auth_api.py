import hashlib
import logging
import sqlite3
import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from redis import Redis

from app import accounts, mailer
from app.config import Settings, get_settings
from app.deps import get_redis, rate_key_for
from app.limits import limits_for
from app.session import COOKIE, current_user

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth")

TOO_MANY = "Too many attempts. Try again later."
BAD_LOGIN = "Wrong email or password."
# Sign-up already says when an email is taken, so login may say when it is not; attempts stay capped per IP.
NO_ACCOUNT = "There's no account with this email."
PASSWORD_RULE = "Use a password of 8 to 128 characters."
BAD_RESET = "This reset link is invalid or has expired. Ask for a new one."


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class SignupBody(Credentials):
    name: str = Field(default="", max_length=1024)


class ForgotBody(BaseModel):
    email: str = Field(max_length=1024)


class ResetBody(BaseModel):
    token: str = Field(max_length=1024)
    password: str = Field(max_length=1024)


class NameBody(BaseModel):
    name: str = Field(max_length=1024)


NAME_RULE = "Enter your name (up to 60 characters)."


class PasswordBody(BaseModel):
    password: str = Field(max_length=1024)


def _secure(request: Request, settings: Settings) -> bool:
    mode = settings.cookie_secure.lower()
    if mode == "true":
        return True
    if mode == "false":
        return False
    return request.url.scheme == "https"


def _email_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower()[:254].encode("utf-8")).hexdigest()


def _guard(request: Request, r: Redis, settings: Settings, email: str) -> None:
    """429 when this IP made too many attempts this hour, or this email is locked."""
    ip = rate_key_for(request.client.host) if request.client else "unknown"
    key = f"auth:ip:{ip}:{int(time.time() // 3600)}"
    pipe = r.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, 3700)
    if pipe.execute()[0] > settings.auth_attempts_per_hour:
        raise HTTPException(status_code=429, detail=TOO_MANY)
    if email and r.exists(f"auth:lock:{_email_key(email)}"):
        raise HTTPException(status_code=429, detail=TOO_MANY)


def _record_failure(r: Redis, settings: Settings, email: str) -> None:
    fail, lock = f"auth:fail:{_email_key(email)}", f"auth:lock:{_email_key(email)}"
    pipe = r.pipeline(transaction=True)
    pipe.incr(fail)
    pipe.expire(fail, settings.login_lock_seconds)
    if pipe.execute()[0] >= settings.login_max_failures:
        r.set(lock, 1, ex=settings.login_lock_seconds)
        r.delete(fail)


def _start_session(response: Response, request: Request, settings: Settings, user: accounts.User) -> None:
    old = request.cookies.get(COOKIE)
    if old:  # logging in again must not leave the previous session valid
        try:
            accounts.delete_session(settings.accounts_db_path, old)
        except sqlite3.Error:
            log.warning("could not delete a session row")
    ttl = settings.session_days * 86400
    token = accounts.create_session(settings.accounts_db_path, user.id, ttl)
    response.set_cookie(COOKIE, token, max_age=ttl, httponly=True, samesite="lax", secure=_secure(request, settings), path="/")


def _public_user(user: accounts.User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name}


@router.post("/signup", status_code=201)
def signup(
    body: SignupBody, request: Request, response: Response,
    settings: Settings = Depends(get_settings), r: Redis = Depends(get_redis),
) -> dict:
    _guard(request, r, settings, "")
    name = accounts.normalize_name(body.name)
    if name is None:
        raise HTTPException(status_code=422, detail=NAME_RULE)
    email = accounts.normalize_email(body.email)
    if email is None:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if not accounts.password_ok(body.password):
        raise HTTPException(status_code=422, detail=PASSWORD_RULE)
    try:
        pw_hash = accounts.hash_password(body.password)
    except accounts.Busy:
        raise HTTPException(status_code=429, detail=TOO_MANY) from None
    user = accounts.create_user(settings.accounts_db_path, email, pw_hash, name)
    if user is None:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    _start_session(response, request, settings, user)
    return {"user": _public_user(user)}


@router.post("/login")
def login(
    body: Credentials, request: Request, response: Response,
    settings: Settings = Depends(get_settings), r: Redis = Depends(get_redis),
) -> dict:
    email = accounts.normalize_email(body.email) or body.email.strip().lower()[:254]
    _guard(request, r, settings, email)
    user = accounts.get_user_by_email(settings.accounts_db_path, email)
    try:
        good = accounts.verify_password(body.password, user.password_hash if user else accounts.dummy_hash())
    except accounts.Busy:
        raise HTTPException(status_code=429, detail=TOO_MANY) from None
    if user is None or not good:
        _record_failure(r, settings, email)
        if user is None:
            raise HTTPException(status_code=404, detail=NO_ACCOUNT)
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    r.delete(f"auth:fail:{_email_key(email)}")
    accounts.purge_sessions(settings.accounts_db_path)
    _start_session(response, request, settings, user)
    return {"user": _public_user(user)}


def _guard_reset_emails(r: Redis, settings: Settings, email: str) -> None:
    """Cap the reset requests for one address, registered or not, so nobody's inbox can be flooded from many IPs."""
    key = f"auth:forgot:{_email_key(email)}:{int(time.time() // 3600)}"
    pipe = r.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, 3700)
    if pipe.execute()[0] > settings.auth_attempts_per_hour:
        raise HTTPException(status_code=429, detail=TOO_MANY)


def _send_reset(settings: Settings, email: str) -> None:
    """Runs after the response, so its timing says nothing about whether the account exists."""
    try:
        user = accounts.get_user_by_email(settings.accounts_db_path, email)
        if user is None:
            return
        token = accounts.create_reset_token(settings.accounts_db_path, user.id, settings.reset_ttl_seconds)
    except sqlite3.Error:
        log.warning("could not create a password reset token")
        return
    mailer.send_password_reset(settings, user.id, user.email, token)


@router.post("/forgot", status_code=202)
def forgot(
    body: ForgotBody, request: Request, background: BackgroundTasks,
    settings: Settings = Depends(get_settings), r: Redis = Depends(get_redis),
) -> dict:
    _guard(request, r, settings, "")  # not the login lock: a locked-out user may well need a reset
    email = accounts.normalize_email(body.email)
    if email is not None:
        _guard_reset_emails(r, settings, email)
        background.add_task(_send_reset, settings, email)
    return {"ok": True}


@router.post("/reset")
def reset(
    body: ResetBody, request: Request, response: Response,
    settings: Settings = Depends(get_settings), r: Redis = Depends(get_redis),
) -> dict:
    _guard(request, r, settings, "")
    try:
        user = accounts.user_for_reset_token(settings.accounts_db_path, body.token)
    except UnicodeEncodeError:  # lone surrogates in the JSON
        user = None
    if user is None:
        raise HTTPException(status_code=400, detail=BAD_RESET)
    if not accounts.password_ok(body.password):
        raise HTTPException(status_code=400, detail=PASSWORD_RULE)
    try:
        pw_hash = accounts.hash_password(body.password)
    except accounts.Busy:
        raise HTTPException(status_code=429, detail=TOO_MANY) from None
    if not accounts.reset_password(settings.accounts_db_path, user.id, body.token, pw_hash):
        raise HTTPException(status_code=400, detail=BAD_RESET)
    r.delete(f"auth:fail:{_email_key(user.email)}", f"auth:lock:{_email_key(user.email)}")
    _start_session(response, request, settings, user)
    return {"user": _public_user(user)}


@router.post("/logout", status_code=204)
def logout(request: Request, settings: Settings = Depends(get_settings)) -> Response:
    token = request.cookies.get(COOKIE)
    if token:
        try:
            accounts.delete_session(settings.accounts_db_path, token)
        except sqlite3.Error:
            log.warning("could not delete a session row")
    out = Response(status_code=204)
    out.delete_cookie(COOKIE, path="/")
    return out


@router.get("/me")
def me(user=Depends(current_user), settings: Settings = Depends(get_settings)) -> dict:
    return {"user": _public_user(user) if user else None, "limits": limits_for(user, settings).public()}


@router.patch("/account")
def update_account(body: NameBody, user=Depends(current_user), settings: Settings = Depends(get_settings)) -> dict:
    """Change the display name."""
    if user is None:
        raise HTTPException(status_code=401, detail="Please log in first.")
    name = accounts.normalize_name(body.name)
    if name is None:
        raise HTTPException(status_code=422, detail=NAME_RULE)
    accounts.set_name(settings.accounts_db_path, user.id, name)
    return {"user": {"id": user.id, "email": user.email, "name": name}}


@router.delete("/account", status_code=204)
def delete_account(
    body: PasswordBody, request: Request,
    user=Depends(current_user), settings: Settings = Depends(get_settings), r: Redis = Depends(get_redis),
) -> Response:
    if user is None:
        raise HTTPException(status_code=401, detail="Please log in first.")
    _guard(request, r, settings, user.email)
    try:
        good = accounts.verify_password(body.password, user.password_hash)
    except accounts.Busy:
        raise HTTPException(status_code=429, detail=TOO_MANY) from None
    if not good:
        _record_failure(r, settings, user.email)
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    accounts.delete_user(settings.accounts_db_path, user.id)
    out = Response(status_code=204)
    out.delete_cookie(COOKIE, path="/")
    return out
