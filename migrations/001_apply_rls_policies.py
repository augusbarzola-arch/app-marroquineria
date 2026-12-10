"""Migración 001: RLS + seguridad a nivel de columna en el schema `public` (driver pg8000).

- RLS habilitado en TODAS las tablas de public.
- anon: sin INSERT/UPDATE/DELETE/TRUNCATE en ninguna tabla.
- anon: SELECT solo sobre producto (y tablas "precio%"), filas activas si existe
  columna de estado, y SOLO columnas públicas (precio_costo queda oculto).
- authenticated: lectura/escritura completa.
- El rol dueño/admin de DATABASE_URL no se ve afectado.

Uso:  python migrations/001_apply_rls_policies.py
Requiere DATABASE_URL (variable de entorno; si no está, se busca en .env).
"""
import os
import ssl
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pg8000.dbapi

ROOT = Path(__file__).resolve().parent.parent

MIGRATION_SQL = r"""
DO $$
DECLARE
    t           text;
    pol         text;
    cols        text;
    allowed     text;
    active_col  text;
    cond        text;
    -- Allowlist de columnas visibles para anon en producto
    public_cols text[] := ARRAY[
        'id_producto','sku','nombre_producto','descripcion','precio_lista',
        'id_categoria','id_material','genero','imagen','imagen_url','foto','foto_url',
        'activo','is_active','publicado','visible'
    ];
    -- Columnas que anon nunca debe ver
    forbidden   text[] := ARRAY['precio_costo'];
    -- Posibles columnas de estado "activo" (se usa la primera que exista)
    active_opts text[] := ARRAY['activo','is_active','publicado','visible'];
BEGIN
    -- 0. Verificar roles
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        RAISE EXCEPTION 'Faltan los roles anon y/o authenticated en la base';
    END IF;

    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename LOOP
        -- 1. Habilitar RLS
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);

        -- 2. Idempotencia: borrar políticas previas de esta migración
        FOR pol IN
            SELECT policyname FROM pg_policies
            WHERE schemaname = 'public' AND tablename = t AND policyname LIKE 'rls\_%'
        LOOP
            EXECUTE format('DROP POLICY %I ON public.%I', pol, t);
        END LOOP;

        -- 3. anon: bloqueo total de escritura
        EXECUTE format('REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.%I FROM anon', t);

        -- 4. authenticated: acceso completo
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO authenticated', t);
        EXECUTE format(
            'CREATE POLICY rls_authenticated_all ON public.%I FOR ALL TO authenticated '
            'USING (true) WITH CHECK (true)', t);

        -- 5. anon: revocar TODO SELECT (tabla y columnas)
        SELECT string_agg(quote_ident(column_name), ', ' ORDER BY column_name)
          INTO cols
          FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = t;

        EXECUTE format('REVOKE SELECT ON public.%I FROM anon', t);
        IF cols IS NOT NULL THEN
            EXECUTE format('REVOKE SELECT (%s) ON public.%I FROM anon', cols, t);
        END IF;

        -- 6. Lectura pública: productos activos y precios (solo columnas públicas)
        IF t = 'producto' OR t LIKE 'precio%' THEN
            SELECT a.c INTO active_col
              FROM unnest(active_opts) WITH ORDINALITY AS a(c, o)
             WHERE EXISTS (
                   SELECT 1 FROM information_schema.columns ic
                    WHERE ic.table_schema = 'public' AND ic.table_name = t
                      AND ic.column_name = a.c)
             ORDER BY a.o
             LIMIT 1;

            cond := CASE WHEN active_col IS NULL THEN 'true'
                         ELSE format('%I = true', active_col) END;

            SELECT string_agg(quote_ident(column_name), ', ' ORDER BY column_name)
              INTO allowed
              FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = t
               AND column_name <> ALL (forbidden)
               AND (t <> 'producto' OR column_name = ANY (public_cols));

            IF allowed IS NULL THEN
                RAISE EXCEPTION 'Sin columnas públicas para la tabla %', t;
            END IF;

            EXECUTE format('GRANT SELECT (%s) ON public.%I TO anon', allowed, t);
            EXECUTE format(
                'CREATE POLICY rls_public_read ON public.%I FOR SELECT TO anon, authenticated USING (%s)',
                t, cond);
        END IF;
    END LOOP;

    -- 7. Verificación (si falla, se revierte TODO)
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema = 'public'
           AND column_name = ANY (forbidden)
           AND has_column_privilege('anon', format('public.%I', table_name), column_name, 'SELECT')
    ) THEN
        RAISE EXCEPTION 'anon todavía puede leer columnas prohibidas (precio_costo)';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_tables
         WHERE schemaname = 'public'
           AND (   has_table_privilege('anon', format('public.%I', tablename), 'INSERT')
                OR has_table_privilege('anon', format('public.%I', tablename), 'UPDATE')
                OR has_table_privilege('anon', format('public.%I', tablename), 'DELETE'))
    ) THEN
        RAISE EXCEPTION 'anon todavía tiene permisos de escritura en alguna tabla';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity
    ) THEN
        RAISE EXCEPTION 'RLS no quedó habilitado en todas las tablas';
    END IF;
END $$;
"""

REPORT_TABLES_SQL = """
SELECT c.relname, c.relrowsecurity,
       (SELECT count(*) FROM pg_policies p
         WHERE p.schemaname = 'public' AND p.tablename = c.relname)
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'public' AND c.relkind = 'r'
 ORDER BY c.relname
"""

REPORT_COLUMNS_SQL = """
SELECT column_name,
       has_column_privilege('anon', 'public.producto', column_name, 'SELECT')
  FROM information_schema.columns
 WHERE table_schema = 'public' AND table_name = 'producto'
 ORDER BY ordinal_position
"""


def load_database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    env_file = ROOT / ".env"
    if not url and env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.strip() == "DATABASE_URL":
                url = value.strip().strip('"').strip("'")
    if not url:
        sys.exit("ERROR: DATABASE_URL no está definida (ni en el entorno ni en .env).")
    return url


def connect(url: str) -> pg8000.dbapi.Connection:
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql"):
        sys.exit(f"ERROR: esquema de DATABASE_URL no soportado: {parts.scheme}")
    host = parts.hostname or "localhost"
    sslmode = parse_qs(parts.query).get("sslmode", [""])[0]
    local = host in ("localhost", "127.0.0.1", "::1")
    ssl_ctx = None
    if sslmode != "disable" and not local:
        ssl_ctx = ssl.create_default_context()
    return pg8000.dbapi.connect(
        user=unquote(parts.username or "postgres"),
        password=unquote(parts.password or ""),
        host=host,
        port=parts.port or 5432,
        database=unquote(parts.path.lstrip("/") or "postgres"),
        ssl_context=ssl_ctx,
        timeout=30,
    )


def main() -> None:
    url = load_database_url()
    conn = connect(url)
    print(f"Conectado a {urlsplit(url).hostname}")
    try:
        cur = conn.cursor()
        cur.execute(MIGRATION_SQL)
        conn.commit()
        print("OK: transacción confirmada (COMMIT).")

        cur.execute(REPORT_TABLES_SQL)
        rows = cur.fetchall()
        print(f"RLS habilitado en {sum(1 for r in rows if r[1])}/{len(rows)} tablas:")
        for name, rls, n in rows:
            print(f"  - {name}: RLS={'sí' if rls else 'NO'}, políticas={n}")

        cur.execute(REPORT_COLUMNS_SQL)
        cols = cur.fetchall()
        print("[anon] producto -> visibles:", [c for c, ok in cols if ok])
        print("[anon] producto -> ocultas: ", [c for c, ok in cols if not ok])
        print("[anon] precio_costo visible:", any(c == "precio_costo" and ok for c, ok in cols))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
