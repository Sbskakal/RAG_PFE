"""Admin user management endpoints."""

from __future__ import annotations

from typing import Optional

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..deps import get_db, require_admin
from ..schemas import UserCreate, UserPublic, UserUpdate
from ..services.documents import clean_required

router = APIRouter(tags=["admin-users"])

USER_SELECT = "SELECT id, name, role, email, created_at FROM users"


@router.get("/admin/users", response_model=list[UserPublic])
async def admin_list_users(
    search: Optional[str] = Query(default=None, description="Filter by name or email"),
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """List and search users (admin only)."""
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        rows = conn.execute(
            USER_SELECT
            + " WHERE name ILIKE %s OR email ILIKE %s ORDER BY id",
            (pattern, pattern),
        ).fetchall()
    else:
        rows = conn.execute(USER_SELECT + " ORDER BY id").fetchall()
    return rows


@router.post("/admin/users", status_code=status.HTTP_201_CREATED, response_model=UserPublic)
async def admin_create_user(
    payload: UserCreate,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Create a user (admin only). The password is hashed by pgcrypto."""
    name = clean_required(payload.name, "Le nom")
    email = clean_required(payload.email, "L'email").lower()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="L'email est invalide.")
    if not payload.password:
        raise HTTPException(status_code=422, detail="Le mot de passe est obligatoire.")

    try:
        row = conn.execute(
            """
            INSERT INTO users (name, email, password, role)
            VALUES (%s, %s, crypt(%s, gen_salt('bf', 10)), %s)
            RETURNING id, name, role, email, created_at
            """,
            (name, email, payload.password, payload.role),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="Cet email est déjà utilisé.")
    return row


@router.get("/admin/users/{user_id}", response_model=UserPublic)
async def admin_get_user(
    user_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Return one user by id (admin only)."""
    row = conn.execute(
        USER_SELECT + " WHERE id = %s", (user_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    return row


@router.patch("/admin/users/{user_id}", response_model=UserPublic)
async def admin_update_user(
    user_id: int,
    payload: UserUpdate,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Update only the fields supplied in the request body (admin only)."""
    fields = payload.model_dump(exclude_unset=True)
    updates: list[str] = []
    values: list = []

    if "name" in fields:
        updates.append("name = %s")
        values.append(clean_required(fields["name"], "Le nom"))

    if "email" in fields:
        email = clean_required(fields["email"], "L'email").lower()
        if "@" not in email:
            raise HTTPException(status_code=422, detail="L'email est invalide.")
        updates.append("email = %s")
        values.append(email)

    if fields.get("password"):
        updates.append("password = crypt(%s, gen_salt('bf', 10))")
        values.append(fields["password"])

    if fields.get("role") is not None:
        if fields["role"] != "admin":
            target = conn.execute(
                "SELECT role FROM users WHERE id = %s", (user_id,)
            ).fetchone()
            if target is None:
                raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
            if target["role"] == "admin":
                admins = conn.execute(
                    "SELECT count(*) AS total FROM users WHERE role = 'admin'"
                ).fetchone()["total"]
                if admins <= 1:
                    raise HTTPException(
                        status_code=409,
                        detail="Impossible de retirer le dernier administrateur.",
                    )
        updates.append("role = %s")
        values.append(fields["role"])

    if not updates:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour.")

    values.append(user_id)
    try:
        row = conn.execute(
            f"UPDATE users SET {', '.join(updates)} WHERE id = %s "
            "RETURNING id, name, role, email, created_at",
            tuple(values),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="Cet email est déjà utilisé.")

    if row is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    return row


@router.delete("/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_user(
    user_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Delete a user (admin only), cascading their histories and messages."""
    if user_id == admin["id"]:
        raise HTTPException(
            status_code=400,
            detail="Vous ne pouvez pas supprimer votre propre compte.",
        )

    target = conn.execute(
        "SELECT role FROM users WHERE id = %s", (user_id,)
    ).fetchone()
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if target["role"] == "admin":
        admins = conn.execute(
            "SELECT count(*) AS total FROM users WHERE role = 'admin'"
        ).fetchone()["total"]
        if admins <= 1:
            raise HTTPException(
                status_code=409,
                detail="Impossible de supprimer le dernier administrateur.",
            )

    conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
    return None
