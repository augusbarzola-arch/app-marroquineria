-- MIGRACIÓN: ALMACENAMIENTO PERMANENTE DE FOTOS Y COMPROBANTES EN POSTGRESQL / SUPABASE
\encoding UTF8
SET client_encoding = 'UTF8';

BEGIN;

CREATE TABLE IF NOT EXISTS media_archivo (
    id_media VARCHAR(40) PRIMARY KEY,
    tipo VARCHAR(20) NOT NULL CHECK (tipo IN ('producto', 'comprobante')),
    content_type VARCHAR(60) NOT NULL,
    nombre_archivo VARCHAR(120) NOT NULL,
    datos BYTEA NOT NULL,
    tamano_bytes INT NOT NULL,
    fecha_creacion TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_media_archivo_tipo ON media_archivo (tipo);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
       AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        ALTER TABLE public.media_archivo ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.media_archivo FROM anon;
        GRANT SELECT, INSERT, UPDATE, DELETE ON public.media_archivo TO authenticated;
        DROP POLICY IF EXISTS rls_authenticated_all ON public.media_archivo;
        CREATE POLICY rls_authenticated_all ON public.media_archivo
            FOR ALL TO authenticated USING (true) WITH CHECK (true);
    END IF;
END $$;

COMMIT;
