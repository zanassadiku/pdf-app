"""Who is calling: the optional session cookie, and the cross-site request check."""
import logging
import sqlite3
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from app import accounts
from app.config import Settings, get_settings

log = logging.getLogger(__name__)

COOKIE = "cv_session"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
MAX_TOKEN_LEN = 100


def current_user(request: Request, settings: Settings = Depends(get_settings)) -> accounts.User | None:
    """The logged-in user, or None. A missing, expired or tampered cookie simply means anonymous."""
    token = request.cookies.get(COOKIE)
    if not token or len(token) > MAX_TOKEN_LEN:
        return None
    try:
        return accounts.user_for_token(settings.accounts_db_path, token)
    except sqlite3.Error:
        log.warning("could not read the accounts database; treating the request as anonymous")
        return None


def require_same_origin(request: Request) -> None:
    """With a session cookie present, a state-changing request must come from this site (CSRF defence in depth)."""
    if request.method in _SAFE_METHODS or COOKIE not in request.cookies:
        return
    source = request.headers.get("origin") or request.headers.get("referer")
    host = request.headers.get("host", "")
    if not source or not host or urlsplit(source).netloc != host:
        raise HTTPException(status_code=403, detail="Cross-site request blocked.")
