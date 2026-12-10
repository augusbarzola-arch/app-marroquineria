"""Migración 002: Agrega columna `genero` ('hombre', 'mujer', 'unisex') a la tabla `producto`.

Uso:  python migrations/002_add_producto_genero.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import get_db_cursor, init_db_pool, close_db_pool  # noqa: E402

MIGRATION_SQL = """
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
"""


def main() -> None:
    init_db_pool()
    try:
        with get_db_cursor(commit=True) as cur:
            cur.execute(MIGRATION_SQL)
        print("OK: migración de columna 'genero' aplicada correctamente.")

        with get_db_cursor() as cur:
            cur.execute(
                """
                SELECT column_name, data_type, character_maximum_length
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'producto' AND column_name = 'genero'
                """
            )
            col = cur.fetchone()
            if not col:
                raise RuntimeError("La columna 'genero' no aparece en producto tras la migración.")
            print(f"Columna verificada: {dict(col)}")

            cur.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') AS has_anon")
            has_anon = cur.fetchone()["has_anon"]
            if has_anon:
                cur.execute(
                    "SELECT has_column_privilege('anon', 'public.producto', 'genero', 'SELECT') AS ok"
                )
                anon_ok = cur.fetchone()["ok"]
                print(f"Permiso SELECT de anon sobre producto.genero: {anon_ok}")
    finally:
        close_db_pool()


if __name__ == "__main__":
    main()
