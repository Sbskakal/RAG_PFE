"""Authentication endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from ..deps import create_access_token, get_current_user, get_db
from ..schemas import LoginRequest, LoginResponse, UserPublic

router = APIRouter(tags=["auth"])


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, conn=Depends(get_db)):
    """Authenticate with email + password and return a bearer token.

    The password is verified inside PostgreSQL with pgcrypto's ``crypt()``.
    """
    row = conn.execute(
        """
        SELECT id, name, role, email, created_at
        FROM users
        WHERE lower(email) = lower(%s)
          AND password = crypt(%s, password)
        """,
        (payload.email.strip(), payload.password),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return {
        "access_token": create_access_token(row["id"]),
        "token_type": "bearer",
        "user": row,
    }


@router.get("/me", response_model=UserPublic)
async def me(user: dict = Depends(get_current_user)):
    """Return the profile of the authenticated user."""
    return user
