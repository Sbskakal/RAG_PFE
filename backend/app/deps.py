"""Shared FastAPI dependencies: database, JWT and role checks."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import psycopg
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from psycopg.rows import dict_row

from .config import Settings, settings

bearer_scheme = HTTPBearer(auto_error=False)
JWT_ALGORITHM = "HS256"


def get_db():
    """Yield a PostgreSQL connection; commit on success, rollback on error."""
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        yield conn


def create_access_token(user_id: int, cfg: Settings = settings) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=cfg.access_token_expire_minutes),
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, cfg: Settings = settings) -> int:
    try:
        payload = jwt.decode(token, cfg.jwt_secret_key, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except (JWTError, KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    conn=Depends(get_db),
) -> dict:
    """Decode the bearer token and reload the user from the database."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = decode_access_token(credentials.credentials)
    row = conn.execute(
        "SELECT id, name, role, email, created_at FROM users WHERE id = %s",
        (user_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return row


async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """Allow the request only when the current user's role is admin."""
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return user
