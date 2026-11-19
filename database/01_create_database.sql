-- Creates the application database if it does not already exist.
-- Run against the default "postgres" database:
--   docker exec -i my-postgres psql -U postgres -v ON_ERROR_STOP=1 < database/01_create_database.sql

SELECT 'CREATE DATABASE rag_db'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'rag_db')\gexec
