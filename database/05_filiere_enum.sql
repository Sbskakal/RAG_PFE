-- Convert documents.filiere and citation.filiere to a PostgreSQL enum.
-- Run against rag_db:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/05_filiere_enum.sql
--
-- Existing free-text values are mapped to the closest enum label so the
-- migration can run without losing rows.

DO $$
BEGIN
    CREATE TYPE filiere_enum AS ENUM (
        'IATD',
        'GED',
        'CIVIL',
        'GEE',
        'GIP',
        'GI-ILSI',
        'GME',
        'GMP',
        'GMS',
        'GM-CISM'
    );
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

DO $$
DECLARE
    current_type TEXT;
BEGIN
    SELECT udt_name INTO current_type
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'documents'
      AND column_name = 'filiere';

    IF current_type <> 'filiere_enum' THEN
        ALTER TABLE documents
            ALTER COLUMN filiere TYPE filiere_enum
            USING (
                CASE filiere
                    WHEN 'Informatique' THEN 'GI-ILSI'
                    WHEN 'Intelligence Artificielle' THEN 'IATD'
                    WHEN 'Génie Industriel' THEN 'GIP'
                    WHEN 'Genie Industriel' THEN 'GIP'
                    WHEN 'Réseaux et Sécurité' THEN 'GEE'
                    WHEN 'Reseaux et Securite' THEN 'GEE'
                    ELSE 'GI-ILSI'
                END
            )::filiere_enum;
    END IF;
END $$;

DO $$
DECLARE
    current_type TEXT;
BEGIN
    SELECT udt_name INTO current_type
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'citation'
      AND column_name = 'filiere';

    IF current_type <> 'filiere_enum' THEN
        ALTER TABLE citation
            ALTER COLUMN filiere TYPE filiere_enum
            USING (
                CASE filiere
                    WHEN 'Informatique' THEN 'GI-ILSI'
                    WHEN 'Intelligence Artificielle' THEN 'IATD'
                    WHEN 'Génie Industriel' THEN 'GIP'
                    WHEN 'Genie Industriel' THEN 'GIP'
                    WHEN 'Réseaux et Sécurité' THEN 'GEE'
                    WHEN 'Reseaux et Securite' THEN 'GEE'
                    WHEN NULL THEN NULL
                    ELSE 'GI-ILSI'
                END
            )::filiere_enum;
    END IF;
END $$;
