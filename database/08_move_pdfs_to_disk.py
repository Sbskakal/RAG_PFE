"""Move stored PDFs from document_files to ./pdf and fold file metadata into documents.

Run from the project root:
    python database/08_move_pdfs_to_disk.py

After this migration:
  - documents.file_path   -> pdf/<sha256>.pdf
  - documents.file_name   -> original uploaded name
  - documents.file_size   -> byte size
  - documents.sha256      -> content hash (UNIQUE)
  - documents.uploaded_at -> upload time
  - document_files is dropped

The script is idempotent enough to re-run: if document_files is already gone it
only ensures the columns/constraints exist.
"""

import hashlib
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

BASE_DIR = Path(__file__).resolve().parent.parent
PDF_DIR = Path(os.getenv("PDF_DIR", str(BASE_DIR / "pdf"))).resolve()
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:123@127.0.0.1:5432/rag_db",
)


def main() -> None:
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    moved = 0

    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        for statement in (
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS file_path TEXT",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS file_name TEXT",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS file_size BIGINT",
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS sha256 TEXT",
            (
                "ALTER TABLE documents ADD COLUMN IF NOT EXISTS uploaded_at "
                "TIMESTAMPTZ NOT NULL DEFAULT now()"
            ),
        ):
            conn.execute(statement)

        has_document_files = conn.execute(
            "SELECT to_regclass('public.document_files') IS NOT NULL AS present"
        ).fetchone()["present"]

        if has_document_files:
            rows = conn.execute(
                """
                SELECT document_id, file_name, size_bytes, sha256, data, uploaded_at
                FROM document_files
                """
            ).fetchall()

            for row in rows:
                data = bytes(row["data"])
                digest = row["sha256"] or hashlib.sha256(data).hexdigest()
                stored_name = f"{digest}.pdf"
                target = PDF_DIR / stored_name

                if not target.exists() or target.stat().st_size != len(data):
                    temp = target.with_name(f"{target.name}.tmp")
                    temp.write_bytes(data)
                    temp.replace(target)

                conn.execute(
                    """
                    UPDATE documents
                    SET file_path = %s,
                        file_name = %s,
                        file_size = %s,
                        sha256 = %s,
                        uploaded_at = %s
                    WHERE id = %s
                    """,
                    (
                        f"pdf/{stored_name}",
                        row["file_name"],
                        len(data),
                        digest,
                        row["uploaded_at"],
                        row["document_id"],
                    ),
                )
                moved += 1

            conn.execute("DROP TABLE document_files")

        conn.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'documents_sha256_key'
                ) THEN
                    ALTER TABLE documents
                        ADD CONSTRAINT documents_sha256_key UNIQUE (sha256);
                END IF;

                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = 'documents_file_size_check'
                ) THEN
                    ALTER TABLE documents
                        ADD CONSTRAINT documents_file_size_check
                        CHECK (file_size IS NULL OR (file_size >= 0 AND file_size <= 52428800));
                END IF;
            END $$;
            """
        )
        conn.commit()

    print(f"PDF directory: {PDF_DIR}")
    print(f"Moved {moved} PDF(s) from document_files.")
    if has_document_files:
        print("document_files table dropped.")


if __name__ == "__main__":
    main()
