"""Accounts and sessions.

Passwords: bcrypt. Sessions: signed JWT in an httpOnly, SameSite=Lax cookie
(also accepted as a Bearer token for API clients). Reading never requires an account.
"""
from __future__ import annotations

import datetime as dt
import re

import bcrypt
import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AuditLog, User, now

COOKIE = "pgr_session"
ROLE_RANK = {"member": 0, "reviewer": 1, "admin": 2}
EMAIL_RX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False


def validate_new_account(email: str, password: str, name: str) -> None:
    if not EMAIL_RX.match(email):
        raise HTTPException(422, "Please enter a valid email address.")
    if len(password) < 8:
        raise HTTPException(422, "Passwords need at least 8 characters.")
    if not name.strip() or len(name) > 80:
        raise HTTPException(422, "Please choose a display name (up to 80 characters).")


def create_user(db: Session, email: str, name: str, password: str, role: str = "member") -> User:
    email = email.strip().lower()
    validate_new_account(email, password, name)
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise HTTPException(409, "An account with this email already exists.")
    u = User(email=email, display_name=name.strip(), password_hash=hash_password(password), role=role)
    db.add(u)
    db.flush()
    db.add(AuditLog(user_id=u.id, action="user.register", entity="user", entity_id=str(u.id)))
    db.commit()
    return u


def make_token(user: User) -> str:
    s = get_settings()
    payload = {"sub": str(user.id), "role": user.role, "exp": now() + dt.timedelta(minutes=s.access_token_minutes)}
    return jwt.encode(payload, s.secret_key, algorithm="HS256")


def set_session_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=s.cookie_secure, max_age=s.access_token_minutes * 60, path="/")


def clear_session_cookie(resp: Response) -> None:
    resp.delete_cookie(COOKIE, path="/")


def _decode(token: str) -> int | None:
    try:
        data = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
        return int(data["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def current_user_optional(
    db: Session = Depends(get_db),
    pgr_session: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
) -> User | None:
    token = pgr_session
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:]
    if not token:
        return None
    uid = _decode(token)
    if uid is None:
        return None
    user = db.get(User, uid)
    if user is None or not user.is_active:
        return None
    return user


def current_user(user: User | None = Depends(current_user_optional)) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
    return user


def require_role(role: str):
    def dep(user: User = Depends(current_user)) -> User:
        if ROLE_RANK.get(user.role, 0) < ROLE_RANK[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't have permission to do that.")
        return user

    return dep


require_admin = require_role("admin")
require_reviewer = require_role("reviewer")
