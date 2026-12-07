"""Conversation histories and their messages.

Every row is scoped to the authenticated user: a history id that belongs to
someone else is reported as ``404`` so ids cannot be probed.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..deps import get_current_user, get_db
from ..schemas import (
    HistoryCreate,
    HistoryOut,
    HistoryUpdate,
    MessageOut,
    MessageUpdate,
)

router = APIRouter(tags=["history"])

HISTORY_SELECT = "SELECT id, titre, creation_date, user_id FROM history"

MESSAGE_SELECT = """
SELECT m.id, m.id_history, m.date_creation, m.message, m.sender, m.meta_data,
       c.id AS citation_id, c.document_id, c.document1, c.filiere, c.encadrant,
       c.page
FROM messages m
LEFT JOIN citation c ON c.id = m.meta_data
"""


def serialize_message(row: dict) -> dict:
    """Turn a joined messages/citation row into the public message shape."""
    citation = None
    if row.get("citation_id") is not None:
        citation = {
            "id": row["citation_id"],
            "document_id": row.get("document_id"),
            "document1": row.get("document1") or "",
            "filiere": row.get("filiere"),
            "encadrant": row.get("encadrant"),
            "page": row.get("page"),
        }
    return {
        "id": row["id"],
        "id_history": row["id_history"],
        "date_creation": row["date_creation"],
        "message": row["message"],
        "sender": row["sender"],
        "meta_data": row.get("meta_data"),
        "citation": citation,
    }


def get_owned_history(conn, history_id: int, user_id: int) -> Optional[dict]:
    return conn.execute(
        HISTORY_SELECT + " WHERE id = %s AND user_id = %s",
        (history_id, user_id),
    ).fetchone()


def get_owned_message(conn, message_id: int, user_id: int) -> Optional[dict]:
    return conn.execute(
        """
        SELECT m.id, m.id_history, m.sender, m.date_creation
        FROM messages m
        JOIN history h ON h.id = m.id_history
        WHERE m.id = %s AND h.user_id = %s
        """,
        (message_id, user_id),
    ).fetchone()


def _citation_ids(conn, history_id: int, comparator: str, message_id: int) -> list[int]:
    rows = conn.execute(
        f"""
        SELECT DISTINCT meta_data FROM messages
        WHERE id_history = %s AND id {comparator} %s AND meta_data IS NOT NULL
        """,
        (history_id, message_id),
    ).fetchall()
    return [row["meta_data"] for row in rows]


def _drop_orphan_citations(conn, citation_ids: list[int]) -> None:
    """Remove citations no message points to anymore."""
    if not citation_ids:
        return
    conn.execute(
        """
        DELETE FROM citation c
        WHERE c.id = ANY(%s)
          AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.meta_data = c.id)
        """,
        (citation_ids,),
    )


@router.get("/history", response_model=list[HistoryOut])
async def list_histories(
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """List the current user's conversations, newest first."""
    return conn.execute(
        HISTORY_SELECT
        + " WHERE user_id = %s ORDER BY creation_date DESC, id DESC",
        (user["id"],),
    ).fetchall()


@router.post(
    "/history",
    status_code=status.HTTP_201_CREATED,
    response_model=HistoryOut,
)
async def create_history(
    payload: Optional[HistoryCreate] = None,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Create an empty conversation. ``/chat`` also creates one on demand."""
    titre = ((payload.titre if payload else None) or "").strip() or "Nouvelle discussion"
    return conn.execute(
        """
        INSERT INTO history (titre, user_id)
        VALUES (%s, %s)
        RETURNING id, titre, creation_date, user_id
        """,
        (titre, user["id"]),
    ).fetchone()


@router.patch("/history/{history_id}", response_model=HistoryOut)
async def rename_history(
    history_id: int,
    payload: HistoryUpdate,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Rename one of the current user's conversations."""
    titre = payload.titre.strip()
    if not titre:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Le titre est obligatoire.",
        )

    row = conn.execute(
        """
        UPDATE history
        SET titre = %s
        WHERE id = %s AND user_id = %s
        RETURNING id, titre, creation_date, user_id
        """,
        (titre, history_id, user["id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Discussion introuvable.")
    return row


@router.delete("/history/{history_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_history(
    history_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Delete a conversation and, by cascade, all its messages."""
    citation_ids = conn.execute(
        """
        SELECT DISTINCT meta_data FROM messages
        WHERE id_history = %s AND meta_data IS NOT NULL
        """,
        (history_id,),
    ).fetchall()
    deleted = conn.execute(
        "DELETE FROM history WHERE id = %s AND user_id = %s RETURNING id",
        (history_id, user["id"]),
    ).fetchone()
    if deleted is None:
        raise HTTPException(status_code=404, detail="Discussion introuvable.")
    _drop_orphan_citations(conn, [row["meta_data"] for row in citation_ids])
    return None


@router.get(
    "/history/{history_id}/messages",
    response_model=list[MessageOut],
)
async def list_messages(
    history_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Return the messages of a conversation in chronological order."""
    if get_owned_history(conn, history_id, user["id"]) is None:
        raise HTTPException(status_code=404, detail="Discussion introuvable.")
    rows = conn.execute(
        MESSAGE_SELECT
        + " WHERE m.id_history = %s ORDER BY m.date_creation, m.id",
        (history_id,),
    ).fetchall()
    return [serialize_message(row) for row in rows]


def _messages_of(conn, history_id: int) -> list[dict]:
    rows = conn.execute(
        MESSAGE_SELECT
        + " WHERE m.id_history = %s ORDER BY m.date_creation, m.id",
        (history_id,),
    ).fetchall()
    return [serialize_message(row) for row in rows]


@router.get("/messages", response_model=list[MessageOut])
async def list_messages_by_query(
    history_id: int = Query(..., description="Conversation id"),
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Alias used by clients that address messages with ``?history_id=``."""
    if get_owned_history(conn, history_id, user["id"]) is None:
        raise HTTPException(status_code=404, detail="Discussion introuvable.")
    return _messages_of(conn, history_id)


@router.patch("/messages/{message_id}", response_model=list[MessageOut])
async def update_message(
    message_id: int,
    payload: MessageUpdate,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Edit a human message and drop every message that followed it.

    Keeping the human -> ai -> human alternation means the answer to the old
    question is no longer valid, so it is removed with the rest of the branch.
    """
    target = get_owned_message(conn, message_id, user["id"])
    if target is None:
        raise HTTPException(status_code=404, detail="Message introuvable.")
    if target["sender"] != "human":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Seuls les messages de l'utilisateur peuvent être modifiés.",
        )

    text = payload.message.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Le message est vide.",
        )

    conn.execute("UPDATE messages SET message = %s WHERE id = %s", (text, message_id))
    citation_ids = _citation_ids(conn, target["id_history"], ">", message_id)
    conn.execute(
        "DELETE FROM messages WHERE id_history = %s AND id > %s",
        (target["id_history"], message_id),
    )
    _drop_orphan_citations(conn, citation_ids)
    return _messages_of(conn, target["id_history"])


@router.delete("/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_message(
    message_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Delete a message and every message that follows it in the conversation."""
    target = get_owned_message(conn, message_id, user["id"])
    if target is None:
        raise HTTPException(status_code=404, detail="Message introuvable.")

    citation_ids = _citation_ids(conn, target["id_history"], ">=", message_id)
    conn.execute(
        "DELETE FROM messages WHERE id_history = %s AND id >= %s",
        (target["id_history"], message_id),
    )
    _drop_orphan_citations(conn, citation_ids)
    return None
