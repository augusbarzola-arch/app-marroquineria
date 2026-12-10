-- MIGRACIÓN: AGREGAR CAMPO GENERO (hombre, mujer, unisex) A TABLA PRODUCTO
\encoding UTF8
SET client_encoding = 'UTF8';

BEGIN;

ALTER TABLE producto ADD COLUMN IF NOT EXISTS genero VARCHAR(20);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_producto_genero') THEN
        ALTER TABLE producto
            ADD CONSTRAINT chk_producto_genero
            CHECK (genero IS NULL OR genero IN ('hombre', 'mujer', 'unisex'));
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_producto_genero ON producto (genero);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'GRANT SELECT (genero) ON public.producto TO anon';
    END IF;
END $$;

COMMIT;
