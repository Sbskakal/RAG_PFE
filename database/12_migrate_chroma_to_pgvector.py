"""One-off migration: copy chunks from the old Chroma store into pgvector.

Run from the project root after applying ``database/11_pgvector.sql``:

    python database/12_migrate_chroma_to_pgvector.py

The script is idempotent (``ON CONFLICT (id) DO UPDATE``) and skips chunks
whose ``document_id`` no longer exists in PostgreSQL. It needs ``chromadb``
installed, which is why it is kept as a standalone maintenance script rather
than a backend runtime dependency.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import chromadb
import psycopg
from psycopg.rows import dict_row

DEFAULT_CHROMA_DIR = "backend/data/chroma"
DEFAULT_DATABASE_URL = "postgresql://postgres:123@127.0.0.1:5432/rag_db"


def _vector_literal(vector) -> str:
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


def migrate(chroma_dir: Path, database_url: str, batch_size: int = 200) -> None:
    if not chroma_dir.exists():
        print(f"Chroma directory not found: {chroma_dir} — nothing to migrate.")
        return

    client = chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=chromadb.Settings(anonymized_telemetry=False),
    )
    names = {collection.name for collection in client.list_collections()}
    if "chunks" not in names:
        print("No 'chunks' collection in Chroma — nothing to migrate.")
        return

    collection = client.get_collection("chunks")
    total = collection.count()
    print(f"Found {total} chunks in {chroma_dir}")

    insert_sql = """
        INSERT INTO chunks
            (id, document_id, page, content, sha256, embedding)
        VALUES (%s, %s, %s, %s, %s, %s::vector)
        ON CONFLICT (id) DO UPDATE SET
            document_id = EXCLUDED.document_id,
            page        = EXCLUDED.page,
            content     = EXCLUDED.content,
            sha256      = EXCLUDED.sha256,
            embedding   = EXCLUDED.embedding
    """

    migrated = 0
    skipped = 0
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        known_documents = {
            row["id"] for row in conn.execute("SELECT id FROM documents")
        }
        offset = 0
        while offset < total:
            batch = collection.get(
                limit=batch_size,
                offset=offset,
                include=["embeddings", "documents", "metadatas"],
            )
            ids = batch["ids"]
            if not ids:
                break

            rows = []
            for index, chunk_id in enumerate(ids):
                metadata = batch["metadatas"][index] or {}
                try:
                    document_id = int(metadata.get("document_id"))
                except (TypeError, ValueError):
                    skipped += 1
                    continue
                if document_id not in known_documents:
                    skipped += 1
                    continue

                rows.append(
                    (
                        chunk_id,
                        document_id,
                        int(metadata.get("page") or 0),
                        (batch["documents"][index] or ""),
                        metadata.get("sha256") or "",
                        _vector_literal(batch["embeddings"][index]),
                    )
                )

            if rows:
                conn.cursor().executemany(insert_sql, rows)
                migrated += len(rows)

            offset += len(ids)
            print(f"  processed {min(offset, total)}/{total}")

    print(f"Done: {migrated} chunks migrated, {skipped} skipped.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--chroma-dir",
        default=os.getenv("CHROMA_DIR", DEFAULT_CHROMA_DIR),
        help=f"old Chroma persistent directory (default: {DEFAULT_CHROMA_DIR})",
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL),
    )
    parser.add_argument("--batch-size", type=int, default=200)
    args = parser.parse_args()

    migrate(Path(args.chroma_dir), args.database_url, args.batch_size)


if __name__ == "__main__":
    main()
